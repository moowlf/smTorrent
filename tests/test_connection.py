import unittest

from torrent import connection


class TestConnection(unittest.TestCase):

    def test_build_simple_messages(self):
        self.assertEqual(connection.build_choke(), b"\x00\x00\x00\x01\x00")
        self.assertEqual(connection.build_unchoke(), b"\x00\x00\x00\x01\x01")
        self.assertEqual(connection.build_interested(), b"\x00\x00\x00\x01\x02")
        self.assertEqual(connection.build_not_interested(), b"\x00\x00\x00\x01\x03")

    def test_build_request_piece(self):
        msg = connection.build_request_piece(3, 16384, 8192)
        self.assertEqual(len(msg), 17)
        length, msg_id, payload = connection.parse_peer_message(bytes(msg))
        self.assertEqual(length, 13)
        self.assertEqual(msg_id, 6)
        self.assertEqual(int.from_bytes(payload[0:4], "big"), 3)
        self.assertEqual(int.from_bytes(payload[4:8], "big"), 16384)
        self.assertEqual(int.from_bytes(payload[8:12], "big"), 8192)

    def test_build_handshake(self):
        info_hash = b"\x11" * 20
        peer_id = "-smtorren-0123456789"
        hs = connection.build_handshake(info_hash, peer_id)
        self.assertEqual(len(hs), 68)
        self.assertEqual(hs[0], 19)
        self.assertEqual(hs[1:20], b"BitTorrent protocol")
        self.assertEqual(hs[20:28], b"\x00" * 8)
        self.assertEqual(hs[28:48], info_hash)
        self.assertEqual(hs[48:68], peer_id.encode())

    def test_parse_peer_message_keepalive(self):
        self.assertEqual(connection.parse_peer_message(b"\x00\x00\x00\x00"), (0, None, b""))

    def test_parse_piece(self):
        payload = (5).to_bytes(4, "big") + (32768).to_bytes(4, "big") + b"hello"
        self.assertEqual(connection.parse_piece(payload), (5, 32768, b"hello"))

    def test_parse_have(self):
        self.assertEqual(connection.parse_have((42).to_bytes(4, "big")), 42)

    def test_parse_compact_peers(self):
        raw = bytes([127, 0, 0, 1, 0x1A, 0xE1, 192, 168, 1, 10, 0x1F, 0x90])
        self.assertEqual(
            connection.parse_compact_peers(raw),
            ["127.0.0.1:6881", "192.168.1.10:8080"],
        )

    def test_parse_compact_peers_ignores_trailing_bytes(self):
        raw = bytes([10, 0, 0, 2, 0x00, 0x50, 0xFF, 0xFF])
        self.assertEqual(connection.parse_compact_peers(raw), ["10.0.0.2:80"])

    def test_build_peer_request(self):
        info_hash = b"\x22" * 20
        params = connection.build_peer_request(info_hash, "-smtorren-0000000000", left=5000)
        self.assertEqual(params["info_hash"], info_hash)
        self.assertEqual(params["left"], 5000)
        self.assertEqual(params["compact"], 1)
        self.assertEqual(params["event"], "started")

        params_no_event = connection.build_peer_request(info_hash, "-smtorren-0000000000", left=0, event=None)
        self.assertNotIn("event", params_no_event)

    def test_validate_handshake_success(self):
        info_hash = b"\xAA" * 20
        peer_id = "-mockpeer-0123456789"
        hs = bytes(connection.build_handshake(info_hash, peer_id))
        self.assertEqual(connection.validate_handshake(hs, info_hash), peer_id.encode())

    def test_validate_handshake_rejects_invalid_inputs(self):
        info_hash = b"\xAA" * 20
        valid_hs = bytes(connection.build_handshake(info_hash, "-mockpeer-0123456789"))

        # Wrong length
        with self.assertRaises(ValueError):
            connection.validate_handshake(valid_hs[:-1], info_hash)

        # Wrong protocol string
        bad_proto = b"\x13NotBitTorrentProto!" + valid_hs[20:]
        with self.assertRaises(ValueError):
            connection.validate_handshake(bad_proto, info_hash)

        # Mismatched info_hash
        with self.assertRaises(ValueError):
            connection.validate_handshake(valid_hs, b"\xBB" * 20)


if __name__ == "__main__":
    unittest.main()
