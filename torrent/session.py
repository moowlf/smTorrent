import logging
import os
import threading
from random import randint

from parser.torrent_information import TorrentInformation
from torrent.session_store import SessionStore
from torrent.torrent import Torrent


class Session:

    def __init__(self, state_file: str = None):

        # Register the signal handler state
        self._should_terminate = False
        self._lock = threading.Lock()
        self._store = SessionStore(state_file) if state_file is not None else None

        # List of torrents currently being downloaded / seeded
        self._torrent_files = []

        # Threads responsible for downloading the pieces
        self._downloading_threads = []

        # Prepare the peer ID for this session
        self._peerID = "-smtorren-" + "".join([str(randint(0, 9)) for _ in range(10)])
        logging.log(logging.INFO, f"Own Peer ID: {self._peerID}")

    def add_torrent(self, torrent_file) -> bool:
        with self._lock:
            new_hash = torrent_file.info_hash_hex()
            if any(t.info_hash_hex() == new_hash for t in self._torrent_files):
                logging.log(logging.INFO, f"Torrent {new_hash} already in session, skipping duplicate")
                return False
            self._torrent_files.append(torrent_file)

        self.save_state()
        return True

    def remove_torrent(self, index: int) -> bool:
        with self._lock:
            if index < 0 or index >= len(self._torrent_files):
                return False
            torrent = self._torrent_files.pop(index)

        torrent.terminate()
        self.save_state()
        return True

    def load_state(self) -> int:
        if self._store is None:
            return 0

        loaded = 0
        for entry in self._store.load():
            if not os.path.exists(entry.torrent_path):
                logging.log(logging.WARNING, f"Saved torrent file missing, skipping: {entry.torrent_path}")
                continue
            try:
                info = TorrentInformation(entry.torrent_path)
                torrent = Torrent(
                    info,
                    output_dir=entry.output_dir,
                    downloaded_bytes=entry.downloaded_bytes,
                    uploaded_bytes=entry.uploaded_bytes,
                )
                with self._lock:
                    if any(t.info_hash_hex() == torrent.info_hash_hex() for t in self._torrent_files):
                        continue
                    self._torrent_files.append(torrent)
                    loaded += 1
            except Exception as e:
                logging.log(logging.WARNING, f"Failed to restore torrent '{entry.torrent_path}': {e}")

        return loaded

    def save_state(self) -> None:
        if self._store is None:
            return
        with self._lock:
            entries = [t.to_state_entry() for t in self._torrent_files]
        self._store.save(entries)

    def download(self):
        with self._lock:
            torrents = list(self._torrent_files)

        for torrent in torrents:
            thread = threading.Thread(target=torrent.download, args=(self._peerID,))
            self._downloading_threads.append(thread)
            thread.start()

    def wait_to_close(self):
        for thread in self._downloading_threads:
            thread.join()
        self.save_state()

    def torrents(self):
        with self._lock:
            return list(self._torrent_files)

    def terminate(self):
        self._should_terminate = True
        logging.log(logging.INFO, "Terminating session...")
        with self._lock:
            torrents = list(self._torrent_files)
        for torrent in torrents:
            torrent.terminate()
        self.save_state()

    def is_terminated(self):
        return self._should_terminate

    def is_complete(self):
        with self._lock:
            torrents = list(self._torrent_files)
        return bool(torrents) and all(t.is_complete() for t in torrents)

