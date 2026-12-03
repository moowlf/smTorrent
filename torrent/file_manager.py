import os
import threading

from torrent.torrent_exception import TorrentException


class FileManager:

    def __init__(self, metadata, base_dir=".") -> None:
        self._lock = threading.Lock()
        try:
            os.makedirs(base_dir, exist_ok=True)
        except OSError as e:
            raise TorrentException(f"Failed to create output directory '{base_dir}': {e}") from e

        self._base_dir = os.path.realpath(base_dir)
        self._files = metadata.files()
        self._resolved_paths = []
        self.has_existing_files = False

        # Create or open existing files without truncating downloaded data
        for file in self._files:
            full_path = self._safe_path(file.path)
            self._resolved_paths.append(full_path)
            self._prepare_file(full_path, file.length)

    def _prepare_file(self, full_path: str, expected_length: int) -> None:
        try:
            parent_dir = os.path.dirname(full_path)
            if parent_dir:
                os.makedirs(parent_dir, exist_ok=True)

            exists = os.path.exists(full_path)
            current_size = os.path.getsize(full_path) if exists else 0
            if current_size > 0:
                self.has_existing_files = True

            mode = "r+b" if exists else "wb"
            with open(full_path, mode) as f:
                if current_size < expected_length:
                    f.seek(expected_length - 1)
                    f.write(b"\0")
                elif current_size > expected_length:
                    f.truncate(expected_length)
        except OSError as e:
            raise TorrentException(f"Failed to prepare file '{full_path}': {e}") from e

    def _safe_path(self, relative_path: str) -> str:
        if os.path.isabs(relative_path):
            raise ValueError(f"Absolute path not allowed in torrent: {relative_path}")
        full_path = os.path.realpath(os.path.join(self._base_dir, relative_path))
        if os.path.commonpath([self._base_dir, full_path]) != self._base_dir:
            raise ValueError(f"Path traversal detected in torrent: {relative_path}")
        return full_path

    def read(self, index: int, length: int) -> bytes:
        with self._lock:
            result = bytearray()
            remaining = length
            current_offset = 0

            for file, full_path in zip(self._files, self._resolved_paths):
                if remaining <= 0:
                    break

                file_end = current_offset + file.length
                if file_end > index:
                    file_offset = max(0, index - current_offset)
                    readable = min(remaining, file.length - file_offset)
                    with open(full_path, "rb") as f:
                        f.seek(file_offset)
                        result += f.read(readable)
                    remaining -= readable
                    index += readable

                current_offset = file_end

            return bytes(result)

    def write(self, index: int, data: bytes):
        with self._lock:
            remaining = memoryview(data)
            current_offset = 0

            for file, full_path in zip(self._files, self._resolved_paths):
                if len(remaining) == 0:
                    return

                file_end = current_offset + file.length
                if file_end > index:
                    file_offset = max(0, index - current_offset)
                    writable = min(len(remaining), file.length - file_offset)
                    with open(full_path, "r+b") as f:
                        f.seek(file_offset)
                        f.write(remaining[:writable])
                    remaining = remaining[writable:]
                    index += writable

                current_offset = file_end