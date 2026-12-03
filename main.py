
import sys
from bencode import bencode
from torrent.torrent_information import TorrentInformation
from torrent.session import Session
from torrent.torrent import Torrent


def main():
    # Torrent file
    if len(sys.argv) != 2:
        print("Usage: python3 main.py <path_to_torrent_file>")
        sys.exit(1)

    filepath = sys.argv[1]
    current_session = Session()

    with open(filepath, 'rb') as f:
        d = bencode.decode_dictionary(f.read())[0]

        current_session.add_torrent(Torrent(TorrentInformation(d)))
        current_session.download()


if __name__ == "__main__":
    main()
