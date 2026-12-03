import sys
import signal
import logging
import argparse

from parser.torrent_information import TorrentInformation
from torrent.session import Session
from torrent.session_store import DEFAULT_STATE_FILE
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
    parser.add_argument("-t", "--torrent_file", help="Path to the torrent file (optional if resuming a saved session)")
    parser.add_argument("-o", "--output", default=".", help="Directory to save downloaded files (default: current directory)")
    parser.add_argument("--state-file", default=DEFAULT_STATE_FILE, help=f"Path to session state file (default: {DEFAULT_STATE_FILE})")
    parser.add_argument("-p", "--parse", help="Parse the torrent file", action='store_true', default=False)
    args = parser.parse_args()

    if args.parse:
        if not args.torrent_file:
            print("Please provide the path to the torrent file to parse")
            sys.exit(1)
        TorrentInformation(args.torrent_file).print()
        sys.exit(0)

    current_session = Session(state_file=args.state_file)
    current_session.load_state()

    # Register the signal handler
    signal.signal(signal.SIGINT, lambda signum, frame: current_session.terminate())

    if args.torrent_file:
        try:
            data = TorrentInformation(args.torrent_file)
            current_session.add_torrent(Torrent(data, output_dir=args.output))
        except (TorrentException, ValueError, OSError) as e:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)

    if not current_session.torrents():
        print("No saved session found. Please provide a torrent file with -t <path_to_torrent_file>")
        sys.exit(1)

    current_session.download()
    TorrentTUI(current_session).run()
    current_session.wait_to_close()


if __name__ == "__main__":
    main()
