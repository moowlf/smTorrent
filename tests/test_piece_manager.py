import threading
import unittest
from types import SimpleNamespace

from torrent.piece_manager import PieceManager


class TestPieceManager(unittest.TestCase):

    def _make_manager(self, num_pieces=3, piece_length=32768, total_length=None):
        if total_length is None:
            total_length = num_pieces * piece_length
        meta = SimpleNamespace(
            pieces=lambda: [bytes([i]) * 20 for i in range(num_pieces)],
            piece_length=lambda: piece_length,
            total_length=lambda: total_length,
        )
        return PieceManager(meta)

    def test_splits_pieces_and_remainder_blocks(self):
        # 2 pieces: piece 0 = 32768 bytes (2x 16384), piece 1 = 20000 bytes (16384 + 3616)
        pm = self._make_manager(num_pieces=2, piece_length=32768, total_length=52768)
        self.assertEqual(pm.total_pieces(), 2)
        self.assertEqual(pm.yet_to_download(), 2)

        p0 = pm.get_next_piece(["1", "1"])
        p1 = pm.get_next_piece(["1", "1"])
        self.assertEqual([b.block_size for b in p0.blocks], [16384, 16384])
        self.assertEqual([b.block_size for b in p1.blocks], [16384, 3616])
        self.assertEqual(p1.offset, 32768)
        self.assertEqual(p1.blocks[1].start_position, 32768 + 16384)

    def test_respects_peer_bitfield_and_put_back(self):
        pm = self._make_manager(num_pieces=3)

        # Peer only has piece 2
        piece = pm.get_next_piece(["0", "0", "1"])
        self.assertIsNotNone(piece)
        self.assertEqual(piece.piece_id, 2)

        # No more pieces this peer has
        self.assertIsNone(pm.get_next_piece(["0", "0", "1"]))
        # Not complete while piece 2 is in progress
        self.assertFalse(pm.download_complete())

        # Put piece 2 back and fetch it again
        pm.put_back(piece)
        piece_again = pm.get_next_piece(["0", "0", "1"])
        self.assertEqual(piece_again.piece_id, 2)

        pm.mark_piece_as_downloaded(2)
        self.assertTrue(pm.have_piece(2))
        self.assertFalse(pm.have_piece(0))
        self.assertEqual(pm.yet_to_download(), 2)

    def test_completion_requires_all_pieces_marked_downloaded(self):
        pm = self._make_manager(num_pieces=2)
        p0 = pm.get_next_piece(["1", "1"])
        p1 = pm.get_next_piece(["1", "1"])
        # Queue is empty, but both are in-progress -> not complete yet
        self.assertFalse(pm.download_complete())

        pm.mark_piece_as_downloaded(p0.piece_id)
        self.assertFalse(pm.download_complete())

        pm.mark_piece_as_downloaded(p1.piece_id)
        self.assertTrue(pm.download_complete())
        self.assertEqual(pm.yet_to_download(), 0)

    def test_concurrent_piece_checkout_has_no_duplicates(self):
        pm = self._make_manager(num_pieces=20, piece_length=16384)
        bitfield = ["1"] * 20
        claimed = []
        lock = threading.Lock()

        def worker():
            while True:
                p = pm.get_next_piece(bitfield)
                if p is None:
                    return
                with lock:
                    claimed.append(p.piece_id)
                pm.mark_piece_as_downloaded(p.piece_id)

        threads = [threading.Thread(target=worker) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(sorted(claimed), list(range(20)))
        self.assertTrue(pm.download_complete())

    def test_mark_existing_pieces_resumes_only_valid_pieces(self):
        from hashlib import sha1
        import tempfile
        from parser.torrent_information import FileInformation
        from torrent.file_manager import FileManager

        p0_data = b"A" * 16384
        p1_data = b"B" * 16384
        meta = SimpleNamespace(
            pieces=lambda: [sha1(p0_data).digest(), sha1(p1_data).digest()],
            piece_length=lambda: 16384,
            total_length=lambda: 32768,
            files=lambda: [FileInformation(32768, "resume.bin")],
        )
        with tempfile.TemporaryDirectory() as tmp:
            fm = FileManager(meta, base_dir=tmp)
            fm.write(0, p0_data)  # piece 0 valid, piece 1 still zeros

            pm = PieceManager(meta)
            resumed = pm.mark_existing_pieces(fm)
            self.assertEqual(resumed, 1)
            self.assertTrue(pm.have_piece(0))
            self.assertFalse(pm.have_piece(1))
            self.assertEqual(pm.yet_to_download(), 1)
            next_piece = pm.get_next_piece(["1", "1"])
            self.assertEqual(next_piece.piece_id, 1)


if __name__ == "__main__":
    unittest.main()
