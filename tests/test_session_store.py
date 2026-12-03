import os
import socket
import tempfile
import threading
import time
import unittest
from hashlib import sha1

from bencode import encode_dictionary
from parser.torrent_information import TorrentInformation
from torrent.session import Session
from torrent.session_store import SessionStore, TorrentStateEntry
from torrent.torrent import Torrent
from ui.tui import TorrentTUI


class TestSessionStore(unittest.TestCase):

    def _create_torrent_file(self, directory: str, name: str, data: bytes) -> str:
        path = os.path.join(directory, f"{name}.torrent")
        info = {
            "name": f"{name}.bin".encode(),
            "piece length": 16384,
            "length": len(data),
            "pieces": sha1(data).digest(),
        }
        with open(path, "wb") as f:
            f.write(encode_dictionary({"announce": b"http://127.0.0.1:1/announce", "info": info}))
        return path

    def test_store_save_and_load_roundtrip_without_temp_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = os.path.join(tmp, "nested", "session.json")
            store = SessionStore(state_path)
            self.assertEqual(store.load(), [])

            entries = [
                TorrentStateEntry(
                    info_hash="aa" * 20,
                    torrent_path="/tmp/a.torrent",
                    output_dir="/tmp/out",
                    downloaded_bytes=12345,
                    uploaded_bytes=678,
                )
            ]
            store.save(entries)
            self.assertEqual(store.load(), entries)

            # Verify atomic replace left no temporary files behind
            files_in_dir = os.listdir(os.path.dirname(state_path))
            self.assertEqual(files_in_dir, ["session.json"])

    def test_store_recovers_from_corrupted_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = os.path.join(tmp, "session.json")
            with open(state_path, "w", encoding="utf-8") as f:
                f.write("{not valid json")

            store = SessionStore(state_path)
            self.assertEqual(store.load(), [])

    def test_session_save_restore_deduplicate_and_remove(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = os.path.join(tmp, "session.json")
            out_dir = os.path.join(tmp, "downloads")
            t1_path = self._create_torrent_file(tmp, "first", b"A" * 16384)
            t2_path = self._create_torrent_file(tmp, "second", b"B" * 16384)

            session = Session(state_file=state_path)
            t1 = Torrent(TorrentInformation(t1_path), output_dir=out_dir, downloaded_bytes=4096)
            t2 = Torrent(TorrentInformation(t2_path), output_dir=out_dir)

            self.assertTrue(session.add_torrent(t1))
            # Re-adding the same torrent info_hash is ignored
            self.assertFalse(session.add_torrent(Torrent(TorrentInformation(t1_path), output_dir=out_dir)))
            self.assertTrue(session.add_torrent(t2))
            self.assertEqual(len(session.torrents()), 2)

            # Remove second torrent file on disk to verify missing files are skipped on restore
            os.remove(t2_path)

            restored = Session(state_file=state_path)
            loaded_count = restored.load_state()
            self.assertEqual(loaded_count, 1)
            self.assertEqual(len(restored.torrents()), 1)
            self.assertEqual(restored.torrents()[0].stats(include_pieces=False).downloaded_bytes, 4096)

            # Removing torrent via TUI 'd' key updates both session and persisted state
            tui = TorrentTUI(restored, use_unicode=False)
            tui.handle_key(ord("d"))
            self.assertEqual(len(restored.torrents()), 0)
            self.assertEqual(SessionStore(state_path).load(), [])

    def test_terminate_closes_active_peer_sockets_quickly(self):
        with tempfile.TemporaryDirectory() as tmp:
            t_path = self._create_torrent_file(tmp, "hang", b"C" * 16384)
            torrent = Torrent(TorrentInformation(t_path), output_dir=tmp)

            # Start a silent TCP server that accepts a connection and never replies
            server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            port = server.getsockname()[1]

            accepted = []

            def accept_silent():
                try:
                    conn, _ = server.accept()
                    accepted.append(conn)
                except OSError:
                    pass

            accept_thread = threading.Thread(target=accept_silent, daemon=True)
            accept_thread.start()

            worker = threading.Thread(
                target=torrent._download_piece,
                args=("-smtorren-0000000000", "127.0.0.1", port),
                daemon=True,
            )
            worker.start()

            # Wait briefly for the worker to connect and block on handshake recv
            deadline = time.monotonic() + 2.0
            while not accepted and time.monotonic() < deadline:
                time.sleep(0.02)

            start = time.monotonic()
            torrent.terminate()
            worker.join(timeout=2.0)
            elapsed = time.monotonic() - start

            for c in accepted:
                c.close()
            server.close()

            self.assertFalse(worker.is_alive())
            self.assertLess(elapsed, 2.0)


if __name__ == "__main__":
    unittest.main()
