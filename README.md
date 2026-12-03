# SMTorrent

SMTorrent (Small Torrent) is a simple BitTorrent client implemented in Python. It is designed to work with TCP torrent files and operates without any external dependencies.

## Features

- Peer-to-peer file sharing using the BitTorrent protocol
- Single-file and multi-file torrent support
- Handles piece requests, block assembly, and SHA-1 verification
- Resumes partially downloaded files automatically
- Minimalistic design focused on simplicity and readability
- No external dependencies required

## Getting Started

### Prerequisites

- Python 3.x

### Running

Clone the repository to your local machine:

```bash
git clone git@github.com:moowlf/smTorrent.git
cd smTorrent
python3 main.py -t <torrent_file> [-o <output_dir>]
```

Session state is saved automatically to `~/.smtorrent/session.json` (overridable with `--state-file`). To resume previously added torrents without passing `-t`:

```bash
python3 main.py
```

To inspect a torrent file's metadata without downloading:

```bash
python3 main.py -t <torrent_file> -p
```

### Running Tests

```bash
python3 -m unittest discover -v
```

# License
MIT