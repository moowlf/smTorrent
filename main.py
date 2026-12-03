import sys
import signal
import logging
import argparse

from parser.torrent_information import TorrentInformation
from torrent.session import Session
from torrent.torrent import Torrent
from torrent.torrent_exception import TorrentException
from ui.tui import TorrentTUI

# Configure logging
LOG_FILE = "smtorrent.log"
logging.basicConfig(
    filename=LOG_FILE,
    level=logging.INFO,
    format="[%(asctime)s][%(levelname)s] - %(message)s",
)


def main():
    # Parsing the command line arguments
    parser = argparse.ArgumentParser(prog="smTorrent", description="BitTorrent client")
    parser.add_argument("-t", "--torrent_file", help="Path to the torrent file")
    parser.add_argument("-o", "--output", default=".", help="Directory to save downloaded files (default: current directory)")
    parser.add_argument("-p", "--parse", help="Parse the torrent file", action='store_true', default=False)
    args = parser.parse_args()

    if not args.torrent_file:
        print("Please provide the path to the torrent file")
        sys.exit(1)

    # Parse the torrent file
    data = TorrentInformation(args.torrent_file)

    if args.parse:
        data.print()
        sys.exit(0)

    current_session = Session()

    # Register the signal handler
    signal.signal(signal.SIGINT, lambda signum, frame: current_session.terminate())

    try:
        current_session.add_torrent(Torrent(data, output_dir=args.output))
    except (TorrentException, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    current_session.download()
    TorrentTUI(current_session).run()
    current_session.wait_to_close()


if __name__ == "__main__":
    main()
