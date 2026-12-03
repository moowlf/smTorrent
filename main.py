import os
import sys
import time
import signal
import logging
import argparse

from parser.torrent_information import TorrentInformation
from torrent.session import Session
from torrent.torrent import Torrent
from torrent.torrent_exception import TorrentException

# Configure logging
LOG_FILE = "smtorrent.log"
logging.basicConfig(
    filename=LOG_FILE,
    level=logging.INFO,
    format="[%(asctime)s][%(levelname)s] - %(message)s",
)

# Output the torrent information
def output_torrent_information_to_console(current_session):

    os.system("clear" if os.name == "posix" else "cls")

    # ==== Torrents =====
    cols = (120 - len(" Torrents ")) // 2
    history = "*" * cols + " Torrents " + "*" * cols
    history += "\n\n"

    # print torrents
    for torrent in current_session.torrents():
        history += str(torrent) + "\n"
    history += "\n"

    print(history)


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

    while not current_session.is_terminated() and not current_session.is_complete():
        output_torrent_information_to_console(current_session)
        time.sleep(1)

    output_torrent_information_to_console(current_session)
    current_session.wait_to_close()


if __name__ == "__main__":
    main()
