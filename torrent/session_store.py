from dataclasses import asdict, dataclass
import json
import logging
import os
import tempfile
from typing import List


DEFAULT_STATE_FILE = os.path.join(os.path.expanduser("~"), ".smtorrent", "session.json")
STATE_VERSION = 1


@dataclass
class TorrentStateEntry:
    info_hash: str
    torrent_path: str
    output_dir: str
    downloaded_bytes: int = 0
    uploaded_bytes: int = 0


class SessionStore:
    """
    Persists and restores session torrent entries in a versioned JSON file
    using atomic file replacement to avoid corruption on interrupted shutdowns.
    """

    def __init__(self, state_file: str = DEFAULT_STATE_FILE) -> None:
        self._state_file = os.path.abspath(os.path.expanduser(state_file))

    @property
    def state_file(self) -> str:
        return self._state_file

    def load(self) -> List[TorrentStateEntry]:
        if not os.path.exists(self._state_file):
            return []

        try:
            with open(self._state_file, "r", encoding="utf-8") as f:
                payload = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            logging.log(logging.WARNING, f"Failed to load session state from '{self._state_file}': {e}")
            return []

        if not isinstance(payload, dict) or not isinstance(payload.get("torrents"), list):
            logging.log(logging.WARNING, f"Invalid session state format in '{self._state_file}'")
            return []

        entries = []
        for raw in payload["torrents"]:
            if not isinstance(raw, dict):
                continue
            info_hash = raw.get("info_hash")
            torrent_path = raw.get("torrent_path")
            output_dir = raw.get("output_dir")
            if not all(isinstance(v, str) and v for v in (info_hash, torrent_path, output_dir)):
                continue
            entries.append(
                TorrentStateEntry(
                    info_hash=info_hash,
                    torrent_path=torrent_path,
                    output_dir=output_dir,
                    downloaded_bytes=max(0, int(raw.get("downloaded_bytes", 0))),
                    uploaded_bytes=max(0, int(raw.get("uploaded_bytes", 0))),
                )
            )
        return entries

    def save(self, entries: List[TorrentStateEntry]) -> None:
        parent_dir = os.path.dirname(self._state_file)
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)

        payload = {
            "version": STATE_VERSION,
            "torrents": [asdict(entry) for entry in entries],
        }

        # Write to a temp file in the target directory and swap atomically
        tmp_path = None
        try:
            fd, tmp_path = tempfile.mkstemp(prefix=".session-", suffix=".tmp", dir=parent_dir)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, self._state_file)
        except OSError as e:
            logging.log(logging.ERROR, f"Failed to save session state to '{self._state_file}': {e}")
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
