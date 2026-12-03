import socket
import unittest

from torrent.network import Network


class _FakeSocket:
    def __init__(self, recv_chunks=None, max_send=None):
        self._recv_chunks = list(recv_chunks or [])
        self._max_send = max_send
        self.sent = bytearray()

    def recv(self, _bufsize):
        if not self._recv_chunks:
            return b""
        return self._recv_chunks.pop(0)

    def send(self, data):
        n = len(data) if self._max_send is None else min(len(data), self._max_send)
        self.sent += data[:n]
        return n


class TestNetwork(unittest.TestCase):

    def test_get_socket_ipv4_ipv6_and_invalid(self):
        s4 = Network.get_socket("127.0.0.1", timeout=3.5)
        try:
            self.assertEqual(s4.family, socket.AF_INET)
            self.assertEqual(s4.gettimeout(), 3.5)
        finally:
            s4.close()

        s6 = Network.get_socket("::1", timeout=2.0)
        try:
            self.assertEqual(s6.family, socket.AF_INET6)
            self.assertEqual(s6.gettimeout(), 2.0)
        finally:
            s6.close()

        with self.assertRaises(ValueError):
            Network.get_socket("not-an-ip")

    def test_send_data_handles_partial_sends(self):
        sock = _FakeSocket(max_send=3)
        net = Network()
        net.send_data(sock, b"abcdefghij")
        self.assertEqual(bytes(sock.sent), b"abcdefghij")
        self.assertEqual(net.uploaded(), 10)

    def test_receive_data_chunked_and_back_to_back(self):
        msg1 = (5).to_bytes(4, "big") + b"\x04\x00\x00\x00\x07"
        msg2 = (1).to_bytes(4, "big") + b"\x01"
        # Split across header/body boundary and bundle tail with next message
        sock = _FakeSocket([msg1[:2], msg1[2:5], msg1[5:] + msg2])
        net = Network()

        self.assertEqual(net.receive_data(sock), msg1)
        self.assertEqual(net.receive_data(sock), msg2)
        self.assertEqual(net.downloaded(), len(msg1) + len(msg2))

    def test_receive_data_keepalive(self):
        sock = _FakeSocket([b"\x00\x00\x00\x00"])
        net = Network()
        self.assertEqual(net.receive_data(sock), b"\x00\x00\x00\x00")

    def test_receive_data_raises_on_eof(self):
        sock = _FakeSocket([b"\x00\x00\x00\x05\x04"])  # truncated before 9 bytes
        net = Network()
        with self.assertRaises(ConnectionError):
            net.receive_data(sock)

    def test_receive_data_with_length(self):
        sock = _FakeSocket([b"hel", b"lo world"])
        net = Network()
        self.assertEqual(net.receive_data_with_length(sock, 5), b"hello")
        self.assertEqual(net.receive_data_with_length(sock, 6), b" world")

    def test_receive_data_with_length_raises_on_eof(self):
        sock = _FakeSocket([b"abc"])
        net = Network()
        with self.assertRaises(ConnectionError):
            net.receive_data_with_length(sock, 10)


if __name__ == "__main__":
    unittest.main()
