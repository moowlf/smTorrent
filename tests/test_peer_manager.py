import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

from bencode import encode_dictionary
from torrent.peer_manager import PeerManager


class TestPeerManager(unittest.TestCase):

    def _start_tracker(self, response_dict: dict):
        payload = encode_dictionary(response_dict)

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        return f"http://127.0.0.1:{port}/announce"

    def _wait_for_peers(self, pm: PeerManager, expected_count: int, timeout: float = 2.0):
        peers = []
        deadline = time.time() + timeout
        while len(peers) < expected_count and time.time() < deadline:
            p = pm.get_peer()
            if p is not None:
                peers.append(p)
            else:
                time.sleep(0.05)
        return peers

    def test_compact_peer_response_and_deduplication(self):
        compact_peers = bytes([
            127, 0, 0, 1, 0x1A, 0xE1,  # 127.0.0.1:6881
            127, 0, 0, 1, 0x1A, 0xE1,  # duplicate
            10, 0, 0, 5, 0x1F, 0x90,   # 10.0.0.5:8080
        ])
        url = self._start_tracker({"interval": 60, "peers": compact_peers})

        meta = SimpleNamespace(
            announce_urls=lambda: [url, "udp://unsupported.example.com:6969"],
            info_hash=lambda: b"\x33" * 20,
            total_length=lambda: 1024,
        )
        pm = PeerManager(meta)
        pm.start("-smtorren-1234567890")
        try:
            peers = self._wait_for_peers(pm, 2)
        finally:
            pm.terminate()
            pm.wait_to_close()

        self.assertEqual(sorted(peers), ["10.0.0.5:8080", "127.0.0.1:6881"])
        self.assertIsNone(pm.get_peer())

    def test_dict_peer_response(self):
        url = self._start_tracker({
            "interval": 60,
            "peers": [
                {"ip": b"192.168.0.2", "port": 51413},
            ],
        })
        meta = SimpleNamespace(
            announce_urls=lambda: [url],
            info_hash=lambda: b"\x44" * 20,
            total_length=lambda: 2048,
        )
        pm = PeerManager(meta)
        pm.start("-smtorren-1234567890")
        try:
            peers = self._wait_for_peers(pm, 1)
        finally:
            pm.terminate()
            pm.wait_to_close()

        self.assertEqual(peers, ["192.168.0.2:51413"])

    def test_tracker_failure_reason_terminates_cleanly(self):
        url = self._start_tracker({"failure reason": b"torrent not registered"})
        meta = SimpleNamespace(
            announce_urls=lambda: [url],
            info_hash=lambda: b"\x55" * 20,
            total_length=lambda: 1024,
        )
        pm = PeerManager(meta)
        pm.start("-smtorren-1234567890")
        pm.wait_to_close()
        self.assertIsNone(pm.get_peer())


if __name__ == "__main__":
    unittest.main()
