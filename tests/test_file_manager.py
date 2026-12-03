import os
import tempfile
import threading
import unittest
from types import SimpleNamespace

from parser.torrent_information import FileInformation
from torrent.file_manager import FileManager


class TestFileManager(unittest.TestCase):

    def test_single_file_allocation_and_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = SimpleNamespace(files=lambda: [FileInformation(10, "single.bin")])
            fm = FileManager(meta, base_dir=tmp)
            fm.write(3, b"HELLO")

            with open(os.path.join(tmp, "single.bin"), "rb") as f:
                self.assertEqual(f.read(), b"\x00\x00\x00HELLO\x00\x00")

    def test_multi_file_cross_boundary_write_and_empty_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = SimpleNamespace(files=lambda: [
                FileInformation(4, "dir/a.bin"),
                FileInformation(0, "dir/empty.bin"),
                FileInformation(6, "dir/sub/b.bin"),
                FileInformation(4, "c.bin"),
            ])
            fm = FileManager(meta, base_dir=tmp)
            # Spans a.bin (last 2 bytes), skips empty.bin, fills all of b.bin (6 bytes), and first 2 bytes of c.bin
            fm.write(2, b"0123456789")

            with open(os.path.join(tmp, "dir/a.bin"), "rb") as f:
                self.assertEqual(f.read(), b"\x00\x0001")
            with open(os.path.join(tmp, "dir/empty.bin"), "rb") as f:
                self.assertEqual(f.read(), b"")
            with open(os.path.join(tmp, "dir/sub/b.bin"), "rb") as f:
                self.assertEqual(f.read(), b"234567")
            with open(os.path.join(tmp, "c.bin"), "rb") as f:
                self.assertEqual(f.read(), b"89\x00\x00")

    def test_rejects_path_traversal_and_absolute_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            for bad_path in ("../escape.bin", "a/../../escape.bin", "/etc/passwd"):
                meta = SimpleNamespace(files=lambda p=bad_path: [FileInformation(4, p)])
                with self.assertRaises(ValueError):
                    FileManager(meta, base_dir=tmp)

    def test_concurrent_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = SimpleNamespace(files=lambda: [FileInformation(40, "concurrent.bin")])
            fm = FileManager(meta, base_dir=tmp)

            def writer(chunk_id):
                fm.write(chunk_id * 4, bytes([65 + chunk_id]) * 4)

            threads = [threading.Thread(target=writer, args=(i,)) for i in range(10)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            expected = b"".join(bytes([65 + i]) * 4 for i in range(10))
            with open(os.path.join(tmp, "concurrent.bin"), "rb") as f:
                self.assertEqual(f.read(), expected)

    def test_read_across_files_and_preserve_existing_on_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = os.path.join(tmp, "downloads")
            meta = SimpleNamespace(files=lambda: [
                FileInformation(4, "a.bin"),
                FileInformation(6, "b.bin"),
            ])
            fm = FileManager(meta, base_dir=out_dir)
            self.assertFalse(fm.has_existing_files)
            fm.write(2, b"ABCDEF")
            self.assertEqual(fm.read(2, 6), b"ABCDEF")

            # Re-initializing FileManager must preserve existing data
            fm2 = FileManager(meta, base_dir=out_dir)
            self.assertTrue(fm2.has_existing_files)
            self.assertEqual(fm2.read(0, 10), b"\x00\x00ABCDEF\x00\x00")

    def test_invalid_output_dir_raises_torrent_exception(self):
        from torrent.torrent_exception import TorrentException

        with tempfile.TemporaryDirectory() as tmp:
            blocking_file = os.path.join(tmp, "not_a_dir")
            with open(blocking_file, "wb") as f:
                f.write(b"x")

            meta = SimpleNamespace(files=lambda: [FileInformation(4, "a.bin")])
            with self.assertRaises(TorrentException):
                FileManager(meta, base_dir=blocking_file)


if __name__ == "__main__":
    unittest.main()
