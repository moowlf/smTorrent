import os
import tempfile
import unittest
from hashlib import sha1

from bencode import encode_dictionary
from parser.parser_exception import ParserException
from parser.torrent_information import TorrentInformation


class TestTorrentInformation(unittest.TestCase):

    def _write_torrent(self, data: dict) -> str:
        fd, path = tempfile.mkstemp(suffix=".torrent")
        with os.fdopen(fd, "wb") as f:
            f.write(encode_dictionary(data))
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        return path

    def test_single_file_torrent(self):
        piece_hashes = b"A" * 20 + b"B" * 20
        info = {
            "name": b"hello.txt",
            "piece length": 16384,
            "length": 20000,
            "pieces": piece_hashes,
        }
        torrent_dict = {
            "announce": b"http://tracker.example.com/announce",
            "created by": b"smTorrent-test",
            "comment": b"unit test",
            "creation date": 1700000000,
            "info": info,
        }
        path = self._write_torrent(torrent_dict)
        ti = TorrentInformation(path)

        self.assertTrue(ti.is_single_file())
        self.assertFalse(ti.is_multi_file())
        self.assertEqual(ti.name(), "hello.txt")
        self.assertEqual(ti.file_length(), 20000)
        self.assertEqual(ti.total_length(), 20000)
        self.assertEqual(ti.piece_length(), 16384)
        self.assertEqual(ti.announce_urls(), ["http://tracker.example.com/announce"])
        self.assertEqual(ti.author(), "smTorrent-test")
        self.assertEqual(ti.comment(), "unit test")
        self.assertEqual(ti.creation_date(), 1700000000)
        self.assertEqual(len(ti.pieces()), 2)
        self.assertEqual(ti.piece(0), b"A" * 20)
        self.assertEqual(ti.piece(1), b"B" * 20)
        self.assertEqual(ti.info_hash(), sha1(encode_dictionary(info)).digest())
        self.assertEqual(len(ti.files()), 1)
        self.assertEqual(ti.files()[0].path, "hello.txt")
        self.assertEqual(ti.files()[0].length, 20000)

    def test_multi_file_torrent_and_announce_list(self):
        piece_hashes = b"X" * 20
        info = {
            "name": b"bundle",
            "piece length": 16384,
            "pieces": piece_hashes,
            "files": [
                {"length": 100, "path": [b"dir", b"a.txt"]},
                {"length": 250, "path": [b"dir", b"sub", b"b.bin"]},
            ],
        }
        torrent_dict = {
            "announce": b"http://primary.example.com/announce",
            "announce-list": [
                [b"http://backup1.example.com/announce"],
                [b"udp://backup2.example.com:6969"],
            ],
            "info": info,
        }
        path = self._write_torrent(torrent_dict)
        ti = TorrentInformation(path)

        self.assertFalse(ti.is_single_file())
        self.assertTrue(ti.is_multi_file())
        self.assertEqual(ti.total_length(), 350)
        with self.assertRaises(ParserException):
            ti.file_length()

        self.assertEqual(
            ti.announce_urls(),
            [
                "http://primary.example.com/announce",
                "http://backup1.example.com/announce",
                "udp://backup2.example.com:6969",
            ],
        )
        self.assertEqual([f.path for f in ti.files()], ["dir/a.txt", "dir/sub/b.bin"])
        self.assertEqual([f.length for f in ti.files()], [100, 250])
        self.assertEqual(ti.info_hash(), sha1(encode_dictionary(info)).digest())

    def test_info_hash_uses_raw_info_slice_for_non_canonical_torrent(self):
        # Unsorted keys inside 'info' would produce a different hash if re-encoded
        raw_info = b"d4:name4:demo12:piece lengthi16384e6:lengthi10e6:pieces20:" + (b"Z" * 20) + b"e"
        raw_torrent = b"d8:announce10:http://a/b4:info" + raw_info + b"e"

        fd, path = tempfile.mkstemp(suffix=".torrent")
        with os.fdopen(fd, "wb") as f:
            f.write(raw_torrent)
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))

        ti = TorrentInformation(path)
        self.assertEqual(ti.info_hash(), sha1(raw_info).digest())


if __name__ == "__main__":
    unittest.main()
