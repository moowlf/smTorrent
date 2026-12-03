from enum import Enum
from hashlib import sha1
import threading
from collections import deque
from dataclasses import dataclass
from typing import List

from parser.torrent_information import TorrentInformation


class PieceState(Enum):
    UNSTARTED = 0
    DOWNLOADING = 1
    COMPLETED = 2


@dataclass
class BlockPiece:
    piece_id: int
    block_id: int
    block_size: int
    data: bytes
    start_position: int


@dataclass
class Piece:
    piece_id: int
    offset: int
    hash: bytes
    blocks: List[BlockPiece]


class PieceManager:

    def __init__(self, torrent_information: TorrentInformation) -> None:
        self._lock = threading.Lock()
        self._pieces = []
        self._in_progress = set()
        self._completed = set()

        # Create pieces from hashes
        for i, piece_hash in enumerate(torrent_information.pieces()):
            self._pieces.append(
                Piece(
                    piece_id=i,
                    hash=piece_hash,
                    blocks=[],
                    offset=i * torrent_information.piece_length(),
                )
            )

        # Split pieces into blocks
        self._split_pieces_into_blocks(torrent_information)

        # Pending pieces queue
        self._pending = deque(self._pieces)

    def have_piece(self, piece_id: int) -> bool:
        with self._lock:
            return piece_id in self._completed

    def _split_pieces_into_blocks(self, torrent_information: TorrentInformation):
        """
        Takes all pieces from the file and divides them into blocks of size up to 16KB.
        """
        total_file_left = torrent_information.total_length()
        current_position = 0

        for piece_id, piece in enumerate(self._pieces):
            piece_size = min(torrent_information.piece_length(), total_file_left)
            total_file_left -= piece_size

            # Split into blocks
            blocks_size = 0
            block_id = 0

            while blocks_size < piece_size:
                current_block_size = min(2 ** 14, piece_size - blocks_size)
                piece.blocks.append(
                    BlockPiece(
                        piece_id=piece_id,
                        start_position=current_position,
                        block_id=block_id,
                        block_size=current_block_size,
                        data=b"",
                    )
                )
                blocks_size += current_block_size
                block_id += 1
                current_position += current_block_size

    def mark_existing_pieces(self, file_manager) -> int:
        resumed = 0
        with self._lock:
            remaining = deque()
            for piece in self._pending:
                piece_size = sum(block.block_size for block in piece.blocks)
                data = file_manager.read(piece.offset, piece_size)
                if len(data) == piece_size and sha1(data).digest() == piece.hash:
                    self._completed.add(piece.piece_id)
                    resumed += 1
                else:
                    remaining.append(piece)
            self._pending = remaining
        return resumed

    def get_next_piece(self, bitfield):
        with self._lock:
            for _ in range(len(self._pending)):
                piece = self._pending.popleft()
                if piece.piece_id < len(bitfield) and bitfield[piece.piece_id] == "1":
                    self._in_progress.add(piece.piece_id)
                    return piece
                self._pending.append(piece)
            return None

    def mark_piece_as_downloaded(self, piece_id: int):
        with self._lock:
            self._in_progress.discard(piece_id)
            self._completed.add(piece_id)

    def put_back(self, piece: Piece):
        with self._lock:
            if piece.piece_id in self._in_progress:
                self._in_progress.remove(piece.piece_id)
                self._pending.append(piece)

    def download_complete(self) -> bool:
        with self._lock:
            return len(self._completed) == len(self._pieces)

    def yet_to_download(self) -> int:
        with self._lock:
            return len(self._pieces) - len(self._completed)

    def total_pieces(self) -> int:
        return len(self._pieces)

    def piece_states(self) -> List[PieceState]:
        # Return a snapshot of every piece's state in index order
        with self._lock:
            states = []
            for piece in self._pieces:
                if piece.piece_id in self._completed:
                    states.append(PieceState.COMPLETED)
                elif piece.piece_id in self._in_progress:
                    states.append(PieceState.DOWNLOADING)
                else:
                    states.append(PieceState.UNSTARTED)
            return states