from collections import deque
from dataclasses import dataclass
import logging
import os
import socket
import threading
import time
from typing import List

from torrent.peer_manager import PeerManager
from torrent.file_manager import FileManager
from torrent.piece_manager import PieceManager, PieceState
from torrent.session_store import TorrentStateEntry

from hashlib import sha1
from torrent import connection
from torrent.network import Network


@dataclass
class TorrentStats:
    name: str
    status: str
    percentage: float
    avg_speed: float
    downloaded_bytes: int
    uploaded_bytes: int
    total_length: int
    piece_length: int
    completed_pieces: int
    total_pieces: int
    active_peers: int
    files: list
    trackers: List[str]
    piece_states: List[PieceState]


class Torrent:
    def __init__(
        self,
        file_data,
        max_peers: int = 20,
        output_dir: str = ".",
        pipeline_size: int = 5,
        downloaded_bytes: int = 0,
        uploaded_bytes: int = 0,
    ):
        self._metadata = file_data
        self._max_peers = max_peers
        self._output_dir = os.path.abspath(output_dir)
        self._pipeline_size = max(1, pipeline_size)

        # Should end the download
        self._should_end = False

        # Aggregate transfer counters, timing, and active peer count across worker threads
        self._stats_lock = threading.Lock()
        self._downloaded_bytes = max(0, downloaded_bytes)
        self._uploaded_bytes = max(0, uploaded_bytes)
        self._active_peers = 0
        self._start_time = None
        self._end_time = None

        # Track open peer sockets so terminate() can unblock active reads immediately
        self._sockets_lock = threading.Lock()
        self._active_sockets = set()

        # Prepare all pieces to be downloaded for this torrent
        self._pieces = PieceManager(self._metadata)

        # Prepare the FileManager
        self._file_manager = FileManager(self._metadata, base_dir=output_dir)

        # Resume any already-downloaded valid pieces
        if self._file_manager.has_existing_files:
            resumed = self._pieces.mark_existing_pieces(self._file_manager)
            logging.log(logging.INFO, f"Resumed {resumed}/{self._pieces.total_pieces()} existing pieces")

        # Prepare tracker manager
        self._peer_manager = PeerManager(self._metadata)

    def info_hash_hex(self) -> str:
        return self._metadata.info_hash().hex()

    def to_state_entry(self) -> TorrentStateEntry:
        with self._stats_lock:
            downloaded = self._downloaded_bytes
            uploaded = self._uploaded_bytes
        return TorrentStateEntry(
            info_hash=self.info_hash_hex(),
            torrent_path=self._metadata.filepath(),
            output_dir=self._output_dir,
            downloaded_bytes=downloaded,
            uploaded_bytes=uploaded,
        )

    def is_complete(self) -> bool:
        return self._pieces.download_complete()

    def download(self, own_peer_id: str):
        with self._stats_lock:
            self._start_time = time.monotonic()
            self._end_time = None

        # Start thread responsible for communicating with tracker
        self._peer_manager.start(own_peer_id)

        # Start threads responsible for downloading the pieces
        self._download(own_peer_id)

        # Record completion/stop timestamp and shut down tracker threads
        with self._stats_lock:
            self._end_time = time.monotonic()

        self._peer_manager.terminate()
        self._peer_manager.wait_to_close()

    def _download(self, own_peer_id):
        threads = []

        while not self._pieces.download_complete() and not self._should_end:
            threads = [t for t in threads if t.is_alive()]

            if len(threads) >= self._max_peers:
                time.sleep(0.2)
                continue

            # Try to retrieve a peer ip
            peer = self._peer_manager.get_peer()
            if peer is None:
                time.sleep(0.5)
                continue

            peer_ip, peer_port = peer.rsplit(":", 1)

            # Start worker thread for this peer
            worker = threading.Thread(
                target=self._download_piece,
                args=(own_peer_id, peer_ip, int(peer_port)),
                name=peer_ip,
            )
            threads.append(worker)
            worker.start()

        for thread in threads:
            thread.join()

    def _record_stats(self, network: Network, prev_down: int, prev_up: int):
        new_down = network.downloaded()
        new_up = network.uploaded()
        with self._stats_lock:
            self._downloaded_bytes += new_down - prev_down
            self._uploaded_bytes += new_up - prev_up
        return new_down, new_up

    @staticmethod
    def _apply_peer_state_message(msg_id, payload, current_state, bitfield):
        # Update choking state or peer piece availability from non-piece protocol messages
        if msg_id == 0:
            return "choked"
        if msg_id == 1:
            return "unchoked"
        if msg_id == 4:
            piece_idx = connection.parse_have(payload)
            if piece_idx < len(bitfield):
                bitfield[piece_idx] = "1"
        elif msg_id == 5:
            bits = "".join(f"{byte:08b}" for byte in payload)
            for idx, bit in enumerate(bits[: len(bitfield)]):
                bitfield[idx] = bit
        return current_state

    def _download_piece(self, own_peer_id, peer_ip, peer_port):
        piece_to_download = None
        conn = None
        connected = False
        network = Network()
        prev_down, prev_up = 0, 0

        try:
            # Open TCP connection to the peer and register socket for fast shutdown
            conn = Network.get_socket(peer_ip)
            with self._sockets_lock:
                if self._should_end:
                    return
                self._active_sockets.add(conn)
            conn.connect((peer_ip, peer_port))
            with self._stats_lock:
                self._active_peers += 1
                connected = True
            logging.log(logging.INFO, f"Connected to {peer_ip}:{peer_port}")

            # Exchange and validate BitTorrent handshake
            handshake = connection.build_handshake(self._metadata.info_hash(), own_peer_id)
            network.send_data(conn, handshake)
            peer_handshake = network.receive_data_with_length(conn, len(handshake))
            connection.validate_handshake(peer_handshake, self._metadata.info_hash())
            prev_down, prev_up = self._record_stats(network, prev_down, prev_up)
            logging.log(logging.INFO, f"Handshake validated with {peer_ip}:{peer_port}")

            # Signal interest so the peer can unchoke us
            interested = connection.build_interested()
            network.send_data(conn, interested)
            prev_down, prev_up = self._record_stats(network, prev_down, prev_up)

            # Track peer piece availability and choke state across messages
            bitfield = ["0"] * self._pieces.total_pieces()
            current_state = "choked"

            # Keep requesting pieces this peer has until none remain or download stops
            while not self._should_end and not self._pieces.download_complete():
                piece_to_download = self._pieces.get_next_piece(bitfield)

                # If the peer has not advertised a needed piece yet, read incoming messages
                # so peers sending unchoke or have messages without an initial bitfield still work
                if piece_to_download is None:
                    received_data = network.receive_data(conn)
                    prev_down, prev_up = self._record_stats(network, prev_down, prev_up)
                    length, msg_id, payload = connection.parse_peer_message(received_data)
                    if length > 0:
                        current_state = self._apply_peer_state_message(
                            msg_id, payload, current_state, bitfield
                        )
                    continue

                current_piece, current_state = self._download_piece_blocks(
                    network, conn, piece_to_download, current_state, bitfield
                )
                prev_down, prev_up = self._record_stats(network, prev_down, prev_up)

                if current_piece is None:
                    self._pieces.put_back(piece_to_download)
                    piece_to_download = None
                    break

                # Verify assembled piece against its expected SHA-1 hash before persisting
                if sha1(current_piece).hexdigest() == piece_to_download.hash.hex():
                    logging.log(logging.INFO, f"Piece {piece_to_download.piece_id} is valid. Writing it to disk")
                    self._file_manager.write(piece_to_download.offset, current_piece)
                    self._pieces.mark_piece_as_downloaded(piece_to_download.piece_id)
                else:
                    logging.log(logging.ERROR, f"Piece {piece_to_download.piece_id} is invalid. Putting it back")
                    self._pieces.put_back(piece_to_download)

                piece_to_download = None

        except Exception as e:
            if piece_to_download is not None:
                logging.log(logging.ERROR, f"Error downloading piece {piece_to_download.piece_id} from {peer_ip}. {e}")
                self._pieces.put_back(piece_to_download)
            else:
                logging.log(logging.ERROR, f"Error downloading piece from {peer_ip}. {e}")
        finally:
            self._record_stats(network, prev_down, prev_up)
            if connected:
                with self._stats_lock:
                    self._active_peers = max(0, self._active_peers - 1)
            if conn is not None:
                with self._sockets_lock:
                    self._active_sockets.discard(conn)
                try:
                    conn.close()
                except OSError:
                    pass

    def _download_piece_blocks(self, network: Network, conn, piece, current_state, bitfield):
        # Queue all blocks for the piece and pipeline requests up to self._pipeline_size
        pending_blocks = deque(piece.blocks)
        in_flight = {}
        received_blocks = {}

        while not self._should_end and len(received_blocks) < len(piece.blocks):
            # Fill the request pipeline whenever the peer has unchoked us
            while current_state != "choked" and pending_blocks and len(in_flight) < self._pipeline_size:
                block = pending_blocks.popleft()
                piece_offset = block.block_id * 2**14
                piece_req = connection.build_request_piece(block.piece_id, piece_offset, block.block_size)
                network.send_data(conn, piece_req)
                in_flight[(block.piece_id, piece_offset)] = block

            received_data = network.receive_data(conn)
            length, msg_id, payload = connection.parse_peer_message(received_data)

            # Ignore keep-alive messages
            if length == 0:
                continue

            if msg_id == 0:
                # Peer choked us; re-queue in-flight blocks so they are requested again after unchoke
                current_state = "choked"
                for block in reversed(list(in_flight.values())):
                    pending_blocks.appendleft(block)
                in_flight.clear()

            elif msg_id in (1, 4, 5):
                current_state = self._apply_peer_state_message(
                    msg_id, payload, current_state, bitfield
                )

            elif msg_id == 7:
                idx, begin, data = connection.parse_piece(payload)
                key = (idx, begin)
                if key in in_flight:
                    in_flight.pop(key)
                    received_blocks[begin] = data

            else:
                logging.log(logging.DEBUG, f"Unhandled message id {msg_id} received")

        if len(received_blocks) < len(piece.blocks):
            return None, current_state

        # Reassemble blocks in offset order regardless of arrival order
        assembled = b"".join(received_blocks[block.block_id * 2**14] for block in piece.blocks)
        return assembled, current_state

    def terminate(self):
        self._should_end = True
        self._peer_manager.terminate()
        with self._sockets_lock:
            sockets = list(self._active_sockets)
            self._active_sockets.clear()
        for sock in sockets:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass

    def stats(self, include_pieces: bool = True) -> TorrentStats:
        # Capture a thread-safe snapshot of download progress, speed, and optionally piece states
        with self._stats_lock:
            downloaded = self._downloaded_bytes
            uploaded = self._uploaded_bytes
            active_peers = self._active_peers
            start_time = self._start_time
            end_time = self._end_time

        total = self._pieces.total_pieces()
        yet_to_download = self._pieces.yet_to_download()
        completed = total - yet_to_download
        percentage = 100.0 if total == 0 else (100.0 * completed / total)

        if start_time is None:
            avg_speed = 0.0
        else:
            elapsed = (end_time if end_time is not None else time.monotonic()) - start_time
            avg_speed = downloaded / elapsed if elapsed > 0 else 0.0

        if self._pieces.download_complete():
            status = "Complete"
        elif self._should_end:
            status = "Stopped"
        else:
            status = "Downloading"

        return TorrentStats(
            name=self._metadata.name(),
            status=status,
            percentage=percentage,
            avg_speed=avg_speed,
            downloaded_bytes=downloaded,
            uploaded_bytes=uploaded,
            total_length=self._metadata.total_length(),
            piece_length=self._metadata.piece_length(),
            completed_pieces=completed,
            total_pieces=total,
            active_peers=active_peers,
            files=self._metadata.files(),
            trackers=self._metadata.announce_urls(),
            piece_states=self._pieces.piece_states() if include_pieces else [],
        )

    def __str__(self):
        from math import trunc

        snapshot = self.stats(include_pieces=False)
        downloaded_megabytes = snapshot.downloaded_bytes / 1024 / 1024
        uploaded_megabytes = snapshot.uploaded_bytes / 1024 / 1024

        arr = "#" * trunc(snapshot.percentage)
        arr += "-" * (100 - trunc(snapshot.percentage))

        arr = f"[{arr}] {snapshot.percentage:.2f}% {downloaded_megabytes:.2f}MB {uploaded_megabytes:.2f}MB"
        return f"{snapshot.name} - {arr}"
