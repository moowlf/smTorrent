import socket


def parse_peer_message(message: bytes):
    length = int.from_bytes(message[0:4], "big")
    if length == 0:
        return 0, None, b""
    msg_id = int.from_bytes(message[4:5], "big")
    payload = message[5:]

    return length, msg_id, payload


def parse_piece(message: bytes):

    index = message[0:4]
    begin = message[4:8]
    block = message[8:]

    return int.from_bytes(index, "big"), int.from_bytes(begin, "big"), block


def parse_have(payload: bytes) -> int:
    return int.from_bytes(payload[0:4], "big")


def parse_compact_peers(peers_bytes: bytes):
    peers = []
    for i in range(0, len(peers_bytes) - (len(peers_bytes) % 6), 6):
        ip = socket.inet_ntoa(peers_bytes[i:i + 4])
        port = int.from_bytes(peers_bytes[i + 4:i + 6], "big")
        peers.append(f"{ip}:{port}")
    return peers


def build_peer_request(
    info_hash: bytes,
    peer_id: str,
    left: int = 0,
    uploaded: int = 0,
    downloaded: int = 0,
    port: int = 6881,
    compact: int = 1,
    event: str = "started",
):
    params = {
        'info_hash': info_hash,
        'peer_id': peer_id,
        'port': port,
        'uploaded': uploaded,
        'downloaded': downloaded,
        'left': left,
        'compact': compact,
    }
    if event:
        params['event'] = event
    return params


def build_request_piece(current_piece_id, piece_offset, size):
    data = bytearray()
    data += (13).to_bytes(4, "big")
    data += (6).to_bytes(1, "big")
    data += current_piece_id.to_bytes(4, "big")
    data += piece_offset.to_bytes(4, "big")
    data += size.to_bytes(4, "big")
    return data


def build_handshake(info_hash: bytes, peer_id: str):
    data = bytearray()
    data += len(b"BitTorrent protocol").to_bytes(1, "big")
    data += b"BitTorrent protocol"
    data += bytearray(8)
    data += info_hash
    data += peer_id.encode()

    return data


def validate_handshake(data: bytes, expected_info_hash: bytes) -> bytes:
    """
    Validates a 68-byte BitTorrent handshake and returns the remote peer ID.
    Raises ValueError if the protocol header or info_hash does not match.
    """
    if len(data) != 68:
        raise ValueError(f"Invalid handshake length: expected 68, got {len(data)}")

    pstrlen = data[0]
    if pstrlen != 19 or data[1:20] != b"BitTorrent protocol":
        raise ValueError("Invalid BitTorrent protocol header in handshake")

    # Handshake layout: pstrlen (1) + pstr (19) + reserved (8) + info_hash (20) + peer_id (20)
    received_info_hash = data[28:48]
    if received_info_hash != expected_info_hash:
        raise ValueError("Handshake info_hash mismatch")

    return data[48:68]


def build_choke():
    return (1).to_bytes(4, "big") + (0).to_bytes(1, "big")


def build_unchoke():
    return (1).to_bytes(4, "big") + (1).to_bytes(1, "big")


def build_interested():
    return (1).to_bytes(4, "big") + (2).to_bytes(1, "big")


def build_not_interested():
    return (1).to_bytes(4, "big") + (3).to_bytes(1, "big")
