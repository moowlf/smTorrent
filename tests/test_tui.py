import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from hashlib import sha1
from types import SimpleNamespace
from unittest.mock import patch

from bencode import encode_dictionary
from parser.torrent_information import TorrentInformation
from torrent.piece_manager import PieceManager, PieceState
from torrent.torrent import Torrent, TorrentStats
from ui import tui as tui_module
from ui.tui import (
    A_BLINK,
    A_BOLD,
    A_DIM,
    KEY_DOWN,
    KEY_UP,
    TorrentTUI,
    build_list_row,
    format_bytes,
    format_speed,
    render_progress_bar,
)


class _FakeStdscr:
    def __init__(self, height=24, width=100):
        self._height = height
        self._width = width
        self.calls = []
        self.refreshed = 0
        self.erased = 0

    def getmaxyx(self):
        return self._height, self._width

    def erase(self):
        self.erased += 1
        self.calls.clear()

    def refresh(self):
        self.refreshed += 1

    def addstr(self, y, x, text, attr=0):
        self.calls.append((y, x, text, attr))


class _FakeSession:
    def __init__(self, torrents, complete=False):
        self._torrents = torrents
        self.terminated = False
        self._complete = complete

    def torrents(self):
        return self._torrents

    def terminate(self):
        self.terminated = True

    def is_terminated(self):
        return self.terminated

    def is_complete(self):
        return self._complete


class TestTUI(unittest.TestCase):

    def _make_stats(self, name="ubuntu.iso", pct=50.0, speed=1536000.0, piece_states=None, include_pieces=True):
        states = (
            piece_states
            if piece_states is not None
            else [PieceState.COMPLETED, PieceState.DOWNLOADING, PieceState.UNSTARTED]
        )
        completed = states.count(PieceState.COMPLETED)
        return TorrentStats(
            name=name,
            status="Downloading",
            percentage=pct,
            avg_speed=speed,
            downloaded_bytes=1024 * 1024,
            uploaded_bytes=0,
            total_length=2 * 1024 * 1024,
            piece_length=16384,
            completed_pieces=completed,
            total_pieces=len(states),
            active_peers=3,
            files=[],
            trackers=["http://tracker.example.com/announce"],
            piece_states=states if include_pieces else [],
        )

    def test_format_helpers_unicode_and_ascii(self):
        self.assertEqual(format_bytes(512), "512 B")
        self.assertEqual(format_bytes(2048), "2.00 KB")
        self.assertEqual(format_bytes(5 * 1024 * 1024), "5.00 MB")
        self.assertEqual(format_speed(1024), "1.00 KB/s")
        self.assertEqual(render_progress_bar(50.0, 10, use_unicode=True), "[█████░░░░░]")
        self.assertEqual(render_progress_bar(50.0, 10, use_unicode=False), "[#####-----]")
        self.assertEqual(render_progress_bar(0.0, 6, use_unicode=False), "[------]")
        self.assertEqual(render_progress_bar(100.0, 6, use_unicode=False), "[######]")

    def test_build_list_row_responsive_widths(self):
        stats = self._make_stats(name="very-long-debian-release-image.iso", pct=42.5, speed=2 * 1024 * 1024)

        wide = build_list_row(stats, width=100, selected=True, use_unicode=True)
        self.assertTrue(wide.startswith("> "))
        self.assertIn("42.50%", wide)
        self.assertIn("2.00 MB/s", wide)
        self.assertLess(len(wide), 100)

        narrow = build_list_row(stats, width=40, selected=False, use_unicode=False)
        self.assertIn("42.50%", narrow)
        self.assertIn("2.00 MB/s", narrow)
        self.assertLess(len(narrow), 40)

    def test_piece_manager_piece_states_snapshot(self):
        meta = SimpleNamespace(
            pieces=lambda: [b"A" * 20, b"B" * 20, b"C" * 20],
            piece_length=lambda: 16384,
            total_length=lambda: 16384 * 3,
        )
        pm = PieceManager(meta)
        self.assertEqual(
            pm.piece_states(),
            [PieceState.UNSTARTED, PieceState.UNSTARTED, PieceState.UNSTARTED],
        )

        p0 = pm.get_next_piece(["1", "1", "1"])
        p1 = pm.get_next_piece(["1", "1", "1"])
        pm.mark_piece_as_downloaded(p0.piece_id)
        self.assertEqual(
            pm.piece_states(),
            [PieceState.COMPLETED, PieceState.DOWNLOADING, PieceState.UNSTARTED],
        )

        pm.put_back(p1)
        self.assertEqual(
            pm.piece_states(),
            [PieceState.COMPLETED, PieceState.UNSTARTED, PieceState.UNSTARTED],
        )

    def test_torrent_stats_statuses_and_include_pieces_flag(self):
        piece_data = b"A" * 16384
        info_dict = {
            "name": b"stats.bin",
            "piece length": 16384,
            "length": len(piece_data),
            "pieces": sha1(piece_data).digest(),
        }
        with tempfile.TemporaryDirectory() as tmp:
            torrent_path = os.path.join(tmp, "stats.torrent")
            with open(torrent_path, "wb") as f:
                f.write(encode_dictionary({"announce": b"http://127.0.0.1/a", "info": info_dict}))

            ti = TorrentInformation(torrent_path)
            torrent = Torrent(ti, output_dir=tmp)

            snap_no_pieces = torrent.stats(include_pieces=False)
            self.assertEqual(snap_no_pieces.status, "Downloading")
            self.assertEqual(snap_no_pieces.piece_states, [])
            self.assertEqual(snap_no_pieces.avg_speed, 0.0)

            snap_with_pieces = torrent.stats(include_pieces=True)
            self.assertEqual(snap_with_pieces.piece_states, [PieceState.UNSTARTED])

            torrent.terminate()
            self.assertEqual(torrent.stats(include_pieces=False).status, "Stopped")

            torrent._pieces.mark_piece_as_downloaded(0)
            done = torrent.stats(include_pieces=True)
            self.assertEqual(done.status, "Complete")
            self.assertEqual(done.percentage, 100.0)
            self.assertEqual(done.piece_states, [PieceState.COMPLETED])

    def test_tui_navigation_and_detail_piece_map_rendering(self):
        t0 = SimpleNamespace(stats=lambda include_pieces=True: self._make_stats(name="first.iso", include_pieces=include_pieces))
        t1 = SimpleNamespace(
            stats=lambda include_pieces=True: self._make_stats(
                name="second.iso",
                pct=33.33,
                piece_states=[PieceState.COMPLETED, PieceState.DOWNLOADING, PieceState.UNSTARTED],
                include_pieces=include_pieces,
            )
        )
        session = _FakeSession([t0, t1])
        tui = TorrentTUI(session, use_unicode=True)
        stdscr = _FakeStdscr(height=24, width=100)

        # Render list view and verify both torrents appear
        tui.render(stdscr)
        rendered_text = "\n".join(text for _, _, text, _ in stdscr.calls)
        self.assertIn("first.iso", rendered_text)
        self.assertIn("second.iso", rendered_text)

        # Move down to second torrent and open detail view
        tui.handle_key(KEY_DOWN)
        tui.handle_key(10)
        tui.render(stdscr)

        detail_text = "\n".join(text for _, _, text, _ in stdscr.calls)
        self.assertIn("second.iso", detail_text)
        self.assertIn("Avg Speed:", detail_text)

        # Verify piece circles on the piece grid row use expected attributes
        grid_circles = [(x, attr) for y, x, text, attr in stdscr.calls if y == 9 and text == "●"]
        self.assertEqual(len(grid_circles), 3)
        self.assertTrue(grid_circles[0][1] & A_BOLD)
        self.assertTrue(grid_circles[1][1] & A_BLINK)
        self.assertTrue(grid_circles[2][1] & A_DIM)

        # Return to list view and quit
        tui.handle_key(ord("b"))
        self.assertEqual(tui._view, "list")
        tui.handle_key(ord("q"))
        self.assertTrue(session.terminated)

    def test_tui_ascii_mode_and_piece_scrolling(self):
        states = (
            [PieceState.COMPLETED] * 20
            + [PieceState.DOWNLOADING] * 10
            + [PieceState.UNSTARTED] * 70
        )
        t0 = SimpleNamespace(stats=lambda include_pieces=True: self._make_stats(piece_states=states, include_pieces=include_pieces))
        session = _FakeSession([t0])
        tui = TorrentTUI(session, use_unicode=False)
        stdscr = _FakeStdscr(height=14, width=30)

        # Open detail view and scroll past the bottom to verify clamping
        tui.handle_key(10)
        for _ in range(50):
            tui.handle_key(KEY_DOWN)
        tui.render(stdscr)
        clamped_scroll = tui._piece_scroll
        self.assertGreater(clamped_scroll, 0)

        # ASCII circle glyph should be used instead of Unicode bullet
        grid_circles = [text for y, _, text, _ in stdscr.calls if y >= 9 and text == "o"]
        self.assertTrue(len(grid_circles) > 0)

        # Scrolling back up clamps at 0
        for _ in range(50):
            tui.handle_key(KEY_UP)
        tui.render(stdscr)
        self.assertEqual(tui._piece_scroll, 0)

    def test_tui_handles_empty_session_and_tiny_terminal(self):
        session = _FakeSession([])
        tui = TorrentTUI(session, use_unicode=True)

        for height, width in ((24, 80), (5, 15), (1, 5)):
            stdscr = _FakeStdscr(height=height, width=width)
            tui.render(stdscr)
            # Detail view on empty session safely falls back to list view
            tui._view = "detail"
            tui.render(stdscr)
            self.assertEqual(tui._view, "list")

    def test_plain_fallback_when_curses_unavailable(self):
        t0 = SimpleNamespace(stats=lambda include_pieces=True: self._make_stats(name="done.iso", pct=100.0, include_pieces=include_pieces))
        session = _FakeSession([t0], complete=True)
        tui = TorrentTUI(session, use_unicode=False)

        buf = io.StringIO()
        with patch.object(tui_module, "curses", None), redirect_stdout(buf):
            tui.run()

        output = buf.getvalue()
        self.assertIn("done.iso", output)
        self.assertIn("100.00%", output)


if __name__ == "__main__":
    unittest.main()
