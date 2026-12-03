import os
import threading


class FileManager:

    def __init__(self, metadata, base_dir=".") -> None:
        self._lock = threading.Lock()
        self._base_dir = os.path.realpath(base_dir)
        self._files = metadata.files()
        self._resolved_paths = []

        # Create the files
        for file in self._files:
            full_path = self._safe_path(file.path)
            self._resolved_paths.append(full_path)

            parent_dir = os.path.dirname(full_path)
            if parent_dir:
                os.makedirs(parent_dir, exist_ok=True)

            with open(full_path, "wb") as f:
                if file.length > 0:
                    f.seek(file.length - 1)
                    f.write(b"\0")

    def _safe_path(self, relative_path: str) -> str:
        if os.path.isabs(relative_path):
            raise ValueError(f"Absolute path not allowed in torrent: {relative_path}")
        full_path = os.path.realpath(os.path.join(self._base_dir, relative_path))
        if os.path.commonpath([self._base_dir, full_path]) != self._base_dir:
            raise ValueError(f"Path traversal detected in torrent: {relative_path}")
        return full_path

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