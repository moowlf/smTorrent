import os
import socket
import tempfile
import threading
import unittest
from hashlib import sha1
from http.server import BaseHTTPRequestHandler, HTTPServer

from bencode import encode_dictionary
from parser.torrent_information import TorrentInformation
from torrent import connection
from torrent.torrent import Torrent


def _recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("EOF")
        buf += chunk
    return buf


class TestTorrentEndToEnd(unittest.TestCase):

    def test_multi_file_download_from_local_mock_peer(self):
        # Two files spanning 2 pieces (piece_length = 16384):
        # file1 = 10000 bytes, file2 = 12000 bytes -> total = 22000 bytes
        file1_data = bytes((i % 251) for i in range(10000))
        file2_data = bytes(((i * 7) % 251) for i in range(12000))
        full_data = file1_data + file2_data
        piece_length = 16384
        pieces_bytes = [
            full_data[0:piece_length],
            full_data[piece_length:],
        ]
        pieces_hashes = b"".join(sha1(p).digest() for p in pieces_bytes)

        # Start mock BitTorrent peer on 127.0.0.1:0
        peer_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        peer_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        peer_sock.bind(("127.0.0.1", 0))
        peer_sock.listen(1)
        peer_sock.settimeout(5.0)
        peer_port = peer_sock.getsockname()[1]

        info_dict = {
            "name": b"sample",
            "piece length": piece_length,
            "pieces": pieces_hashes,
            "files": [
                {"length": len(file1_data), "path": [b"out", b"file1.bin"]},
                {"length": len(file2_data), "path": [b"out", b"file2.bin"]},
            ],
        }
        expected_info_hash = sha1(encode_dictionary(info_dict)).digest()

        def serve_peer():
            try:
                conn, _ = peer_sock.accept()
                conn.settimeout(5.0)
                with conn:
                    # Receive and reply to handshake
                    hs = _recv_exact(conn, 68)
                    assert hs[28:48] == expected_info_hash
                    conn.sendall(connection.build_handshake(expected_info_hash, "-mockpeer-0000000000"))

                    # Receive interested message
                    interested = _recv_exact(conn, 5)
                    assert interested == connection.build_interested()

                    # Send bitfield (both pieces: 0b11000000) and unchoke
                    conn.sendall((2).to_bytes(4, "big") + b"\x05" + bytes([0b11000000]))
                    conn.sendall(connection.build_unchoke())

                    # Serve piece requests until client disconnects
                    while True:
                        header = _recv_exact(conn, 4)
                        msg_len = int.from_bytes(header, "big")
                        body = _recv_exact(conn, msg_len)
                        if body[0] == 6:  # request
                            idx = int.from_bytes(body[1:5], "big")
                            begin = int.from_bytes(body[5:9], "big")
                            req_len = int.from_bytes(body[9:13], "big")
                            block = pieces_bytes[idx][begin:begin + req_len]
                            payload = idx.to_bytes(4, "big") + begin.to_bytes(4, "big") + block
                            conn.sendall((1 + len(payload)).to_bytes(4, "big") + b"\x07" + payload)
            except (ConnectionError, OSError):
                pass
            finally:
                peer_sock.close()

        peer_thread = threading.Thread(target=serve_peer, daemon=True)
        peer_thread.start()

        # Start mock HTTP tracker returning our mock peer in compact format
        compact_peer = socket.inet_aton("127.0.0.1") + peer_port.to_bytes(2, "big")
        tracker_payload = encode_dictionary({"interval": 60, "peers": compact_peer})

        class TrackerHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(tracker_payload)

            def log_message(self, format, *args):
                pass

        tracker = HTTPServer(("127.0.0.1", 0), TrackerHandler)
        tracker_port = tracker.server_address[1]
        tracker_thread = threading.Thread(target=tracker.serve_forever, daemon=True)
        tracker_thread.start()
        self.addCleanup(tracker.shutdown)
        self.addCleanup(tracker.server_close)

        # Write .torrent file and run Torrent.download() into a temp directory
        with tempfile.TemporaryDirectory() as tmp:
            torrent_path = os.path.join(tmp, "test.torrent")
            with open(torrent_path, "wb") as f:
                f.write(encode_dictionary({
                    "announce": f"http://127.0.0.1:{tracker_port}/announce".encode(),
                    "info": info_dict,
                }))

            ti = TorrentInformation(torrent_path)
            torrent = Torrent(ti, output_dir=tmp)
            torrent.download("-smtorren-9999999999")

            self.assertTrue(torrent.is_complete())
            with open(os.path.join(tmp, "out", "file1.bin"), "rb") as f:
                self.assertEqual(f.read(), file1_data)
            with open(os.path.join(tmp, "out", "file2.bin"), "rb") as f:
                self.assertEqual(f.read(), file2_data)

        peer_thread.join(timeout=2.0)

    def test_pipelined_out_of_order_choke_and_have_only_peer(self):
        # Single piece spanning 4 blocks (64 KB) to exercise pipelining, out-of-order replies, and choke/unchoke
        piece_data = bytes(((i * 13) % 251) for i in range(65536))
        info_dict = {
            "name": b"pipelined.bin",
            "piece length": 65536,
            "length": len(piece_data),
            "pieces": sha1(piece_data).digest(),
        }
        expected_info_hash = sha1(encode_dictionary(info_dict)).digest()

        peer_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        peer_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        peer_sock.bind(("127.0.0.1", 0))
        peer_sock.listen(1)
        peer_sock.settimeout(5.0)
        peer_port = peer_sock.getsockname()[1]

        def serve_peer():
            try:
                conn, _ = peer_sock.accept()
                conn.settimeout(5.0)
                with conn:
                    hs = _recv_exact(conn, 68)
                    assert hs[28:48] == expected_info_hash
                    conn.sendall(connection.build_handshake(expected_info_hash, "-mockpeer-1111111111"))

                    interested = _recv_exact(conn, 5)
                    assert interested == connection.build_interested()

                    # Send unchoke and have without any bitfield message
                    conn.sendall(connection.build_unchoke())
                    conn.sendall((5).to_bytes(4, "big") + b"\x04" + (0).to_bytes(4, "big"))

                    # Read the first batch of pipelined requests
                    first_batch = []
                    for _ in range(4):
                        header = _recv_exact(conn, 4)
                        body = _recv_exact(conn, int.from_bytes(header, "big"))
                        assert body[0] == 6
                        idx = int.from_bytes(body[1:5], "big")
                        begin = int.from_bytes(body[5:9], "big")
                        req_len = int.from_bytes(body[9:13], "big")
                        first_batch.append((idx, begin, req_len))

                    # Deliver only the last block first (out of order), then choke and unchoke
                    idx, begin, req_len = first_batch[-1]
                    payload = idx.to_bytes(4, "big") + begin.to_bytes(4, "big") + piece_data[begin:begin + req_len]
                    conn.sendall((1 + len(payload)).to_bytes(4, "big") + b"\x07" + payload)
                    conn.sendall(connection.build_choke())
                    conn.sendall(connection.build_unchoke())

                    # Serve the re-requested remaining blocks in reverse order
                    remaining = []
                    for _ in range(3):
                        header = _recv_exact(conn, 4)
                        body = _recv_exact(conn, int.from_bytes(header, "big"))
                        assert body[0] == 6
                        idx = int.from_bytes(body[1:5], "big")
                        begin = int.from_bytes(body[5:9], "big")
                        req_len = int.from_bytes(body[9:13], "big")
                        remaining.append((idx, begin, req_len))

                    for idx, begin, req_len in reversed(remaining):
                        payload = idx.to_bytes(4, "big") + begin.to_bytes(4, "big") + piece_data[begin:begin + req_len]
                        conn.sendall((1 + len(payload)).to_bytes(4, "big") + b"\x07" + payload)
            except (ConnectionError, OSError):
                pass
            finally:
                peer_sock.close()

        peer_thread = threading.Thread(target=serve_peer, daemon=True)
        peer_thread.start()

        compact_peer = socket.inet_aton("127.0.0.1") + peer_port.to_bytes(2, "big")
        tracker_payload = encode_dictionary({"interval": 60, "peers": compact_peer})

        class TrackerHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(tracker_payload)

            def log_message(self, format, *args):
                pass

        tracker = HTTPServer(("127.0.0.1", 0), TrackerHandler)
        tracker_port = tracker.server_address[1]
        tracker_thread = threading.Thread(target=tracker.serve_forever, daemon=True)
        tracker_thread.start()
        self.addCleanup(tracker.shutdown)
        self.addCleanup(tracker.server_close)

        with tempfile.TemporaryDirectory() as tmp:
            torrent_path = os.path.join(tmp, "pipelined.torrent")
            with open(torrent_path, "wb") as f:
                f.write(encode_dictionary({
                    "announce": f"http://127.0.0.1:{tracker_port}/announce".encode(),
                    "info": info_dict,
                }))

            ti = TorrentInformation(torrent_path)
            torrent = Torrent(ti, output_dir=tmp, pipeline_size=4)
            torrent.download("-smtorren-9999999999")

            self.assertTrue(torrent.is_complete())
            with open(os.path.join(tmp, "pipelined.bin"), "rb") as f:
                self.assertEqual(f.read(), piece_data)

        peer_thread.join(timeout=2.0)

    def test_mismatched_handshake_info_hash_is_rejected(self):
        piece_data = b"X" * 16384
        info_dict = {
            "name": b"reject.bin",
            "piece length": 16384,
            "length": len(piece_data),
            "pieces": sha1(piece_data).digest(),
        }

        peer_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        peer_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        peer_sock.bind(("127.0.0.1", 0))
        peer_sock.listen(1)
        peer_sock.settimeout(5.0)
        peer_port = peer_sock.getsockname()[1]

        def serve_bad_peer():
            try:
                conn, _ = peer_sock.accept()
                conn.settimeout(5.0)
                with conn:
                    _recv_exact(conn, 68)
                    # Reply with a wrong info_hash
                    conn.sendall(connection.build_handshake(b"\x00" * 20, "-badpeer--0000000000"))
            except (ConnectionError, OSError):
                pass
            finally:
                peer_sock.close()

        peer_thread = threading.Thread(target=serve_bad_peer, daemon=True)
        peer_thread.start()

        with tempfile.TemporaryDirectory() as tmp:
            torrent_path = os.path.join(tmp, "reject.torrent")
            with open(torrent_path, "wb") as f:
                f.write(encode_dictionary({
                    "announce": b"http://127.0.0.1:1/announce",
                    "info": info_dict,
                }))

            ti = TorrentInformation(torrent_path)
            torrent = Torrent(ti, output_dir=tmp)
            # Directly invoke peer worker and verify it rejects the peer without completing
            torrent._download_piece("-smtorren-9999999999", "127.0.0.1", peer_port)
            self.assertFalse(torrent.is_complete())

        peer_thread.join(timeout=2.0)


if __name__ == "__main__":
    unittest.main()
