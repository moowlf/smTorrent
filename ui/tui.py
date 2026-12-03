import sys
import time

from torrent.piece_manager import PieceState

try:
    import curses
except ImportError:
    curses = None


# Color pair identifiers used across the curses TUI
COLOR_DOWNLOADED = 1
COLOR_DOWNLOADING = 2
COLOR_UNSTARTED = 3
COLOR_HEADER = 4
COLOR_SELECTED = 5

# Safe curses attribute and key constants so this module can be imported on Windows without curses
A_BOLD = curses.A_BOLD if curses is not None else 1
A_BLINK = curses.A_BLINK if curses is not None else 2
A_DIM = curses.A_DIM if curses is not None else 4
KEY_UP = curses.KEY_UP if curses is not None else 259
KEY_DOWN = curses.KEY_DOWN if curses is not None else 258
KEY_ENTER = curses.KEY_ENTER if curses is not None else 343
KEY_BACKSPACE = curses.KEY_BACKSPACE if curses is not None else 263
CURSES_ERROR = curses.error if curses is not None else OSError


def supports_utf8() -> bool:
    encoding = getattr(sys.stdout, "encoding", None) or ""
    return "utf" in encoding.lower()


def format_bytes(num_bytes: float) -> str:
    value = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.2f} {unit}"
        value /= 1024.0
    return f"{value:.2f} TB"


def format_speed(bytes_per_sec: float) -> str:
    return f"{format_bytes(bytes_per_sec)}/s"


def render_progress_bar(percentage: float, width: int, use_unicode: bool = True) -> str:
    clamped = max(0.0, min(100.0, percentage))
    bar_width = max(4, width)
    filled = int(round((clamped / 100.0) * bar_width))
    fill_char = "█" if use_unicode else "#"
    empty_char = "░" if use_unicode else "-"
    return "[" + (fill_char * filled) + (empty_char * (bar_width - filled)) + "]"


def build_list_row(stats, width: int, selected: bool = False, use_unicode: bool = True) -> str:
    # Build a responsive single-line summary that keeps name, percentage, and speed visible on narrow terminals
    prefix = "> " if selected else "  "
    pct_str = f"{stats.percentage:6.2f}%"
    speed_str = f"{format_speed(stats.avg_speed):>12}"
    status_str = f"{stats.status:<11}"
    ellipsis = "…" if use_unicode else "..."

    if width >= 75:
        bar_width = max(10, min(28, width // 4))
        bar_str = render_progress_bar(stats.percentage, bar_width, use_unicode=use_unicode)
        right_side = f" {bar_str} {pct_str}  {speed_str}  {status_str}"
    elif width >= 50:
        right_side = f" {pct_str}  {speed_str}  {status_str}"
    else:
        right_side = f" {pct_str} {format_speed(stats.avg_speed)}"

    name_space = max(4, width - len(prefix) - len(right_side) - 1)
    name = stats.name
    if len(name) > name_space:
        cut = max(1, name_space - len(ellipsis))
        name = (name[:cut] + ellipsis)[:name_space]

    row = f"{prefix}{name:<{name_space}}{right_side}"
    return row[: max(0, width - 1)]


class TorrentTUI:
    """
    Full-screen curses TUI with a torrent list view and a selectable torrent detail view
    showing metadata and a color-coded piece map. Falls back to plain text on Windows
    without curses or when stdout is not a TTY.
    """

    def __init__(self, session, refresh_ms: int = 250, use_unicode: bool = None) -> None:
        self._session = session
        self._refresh_ms = refresh_ms
        self._use_unicode = supports_utf8() if use_unicode is None else use_unicode
        self._view = "list"
        self._selected_index = 0
        self._piece_scroll = 0
        self._has_colors = False

    @property
    def _piece_circle(self) -> str:
        return "●" if self._use_unicode else "o"

    @property
    def _divider_char(self) -> str:
        return "─" if self._use_unicode else "-"

    def run(self) -> None:
        # Fall back to plain output when curses is unavailable or stdout is not an interactive terminal
        if curses is None or not sys.stdout.isatty():
            self._run_plain_fallback()
            return

        curses.wrapper(self._curses_main)

    def _run_plain_fallback(self) -> None:
        while not self._session.is_terminated() and not self._session.is_complete():
            self._print_plain_snapshot()
            time.sleep(1)

        # Print one final snapshot so completed or stopped state is visible
        self._print_plain_snapshot()

    def _print_plain_snapshot(self) -> None:
        for torrent in self._session.torrents():
            print(build_list_row(torrent.stats(include_pieces=False), 100, selected=False, use_unicode=self._use_unicode))

    def _init_colors(self) -> None:
        if curses is None:
            self._has_colors = False
            return
        self._has_colors = curses.has_colors()
        if not self._has_colors:
            return
        curses.start_color()
        try:
            curses.use_default_colors()
            bg = -1
        except CURSES_ERROR:
            bg = curses.COLOR_BLACK

        curses.init_pair(COLOR_DOWNLOADED, curses.COLOR_GREEN, bg)
        curses.init_pair(COLOR_DOWNLOADING, curses.COLOR_YELLOW, bg)
        curses.init_pair(COLOR_UNSTARTED, curses.COLOR_WHITE, bg)
        curses.init_pair(COLOR_HEADER, curses.COLOR_CYAN, bg)
        curses.init_pair(COLOR_SELECTED, curses.COLOR_BLACK, curses.COLOR_CYAN)

    def _color_attr(self, pair_id: int, extra: int = 0) -> int:
        if self._has_colors and curses is not None:
            return curses.color_pair(pair_id) | extra
        return extra

    @staticmethod
    def _safe_addstr(stdscr, y: int, x: int, text: str, attr: int = 0) -> None:
        max_y, max_x = stdscr.getmaxyx()
        if y < 0 or y >= max_y or x < 0 or x >= max_x:
            return
        clipped = text[: max(0, max_x - x - 1)]
        if not clipped:
            return
        try:
            stdscr.addstr(y, x, clipped, attr)
        except (CURSES_ERROR, UnicodeEncodeError):
            pass

    def _curses_main(self, stdscr) -> None:
        if hasattr(curses, "set_escdelay"):
            curses.set_escdelay(25)
        try:
            curses.curs_set(0)
        except CURSES_ERROR:
            pass

        stdscr.nodelay(False)
        stdscr.timeout(self._refresh_ms)
        self._init_colors()

        while not self._session.is_terminated():
            self.render(stdscr)
            key = stdscr.getch()
            if key != -1:
                self.handle_key(key)

    def handle_key(self, key: int) -> None:
        torrents = self._session.torrents()

        if key in (ord("q"), ord("Q")):
            self._session.terminate()
            return

        if self._view == "list":
            if key in (KEY_UP, ord("k")) and torrents:
                self._selected_index = max(0, self._selected_index - 1)
            elif key in (KEY_DOWN, ord("j")) and torrents:
                self._selected_index = min(len(torrents) - 1, self._selected_index + 1)
            elif key in (KEY_ENTER, 10, 13) and torrents:
                self._view = "detail"
                self._piece_scroll = 0
            elif key in (ord("d"), ord("D")) and torrents and hasattr(self._session, "remove_torrent"):
                self._session.remove_torrent(self._selected_index)
                remaining = len(self._session.torrents())
                self._selected_index = min(self._selected_index, max(0, remaining - 1))
        else:
            if key in (27, KEY_BACKSPACE, 127, 8, ord("b"), ord("B")):
                self._view = "list"
                self._piece_scroll = 0
            elif key in (KEY_UP, ord("k")):
                self._piece_scroll = max(0, self._piece_scroll - 1)
            elif key in (KEY_DOWN, ord("j")):
                self._piece_scroll += 1

    def render(self, stdscr) -> None:
        stdscr.erase()
        if self._view == "detail":
            self._render_detail_view(stdscr)
        else:
            self._render_list_view(stdscr)
        stdscr.refresh()

    def _render_list_view(self, stdscr) -> None:
        max_y, max_x = stdscr.getmaxyx()
        torrents = self._session.torrents()
        if torrents:
            self._selected_index = min(self._selected_index, len(torrents) - 1)

        header = " smTorrent "
        self._safe_addstr(
            stdscr,
            0,
            0,
            header.center(max(1, max_x - 1), self._divider_char),
            self._color_attr(COLOR_HEADER, A_BOLD),
        )

        if not torrents:
            self._safe_addstr(stdscr, 2, 2, "No torrents in session.")
        else:
            for idx, torrent in enumerate(torrents):
                row_y = 2 + idx
                if row_y >= max_y - 2:
                    break
                selected = idx == self._selected_index
                row_text = build_list_row(
                    torrent.stats(include_pieces=False),
                    max_x,
                    selected=selected,
                    use_unicode=self._use_unicode,
                )
                attr = self._color_attr(COLOR_SELECTED, A_BOLD) if selected else 0
                self._safe_addstr(stdscr, row_y, 0, row_text, attr)

        footer = (
            " ↑/↓ Select  •  Enter Details  •  d Remove  •  q Quit "
            if self._use_unicode
            else " Up/Down Select | Enter Details | d Remove | q Quit "
        )
        self._safe_addstr(stdscr, max_y - 1, 0, footer, self._color_attr(COLOR_HEADER))

    def _render_detail_view(self, stdscr) -> None:
        max_y, max_x = stdscr.getmaxyx()
        torrents = self._session.torrents()
        if not torrents:
            self._view = "list"
            self._render_list_view(stdscr)
            return

        self._selected_index = min(self._selected_index, len(torrents) - 1)
        stats = torrents[self._selected_index].stats(include_pieces=True)

        # Header
        title = f" {stats.name} "
        self._safe_addstr(
            stdscr,
            0,
            0,
            title.center(max(1, max_x - 1), self._divider_char),
            self._color_attr(COLOR_HEADER, A_BOLD),
        )

        # Torrent metadata and transfer summary
        bar_width = max(10, min(40, max_x - 28))
        bar = render_progress_bar(stats.percentage, bar_width, use_unicode=self._use_unicode)
        self._safe_addstr(stdscr, 2, 2, f"Progress:   {bar} {stats.percentage:6.2f}% ({stats.status})")
        self._safe_addstr(stdscr, 3, 2, f"Avg Speed:  {format_speed(stats.avg_speed)}    Peers: {stats.active_peers}")
        self._safe_addstr(
            stdscr,
            4,
            2,
            f"Size:       {format_bytes(stats.total_length)}    Downloaded: {format_bytes(stats.downloaded_bytes)}    Uploaded: {format_bytes(stats.uploaded_bytes)}",
        )
        self._safe_addstr(
            stdscr,
            5,
            2,
            f"Pieces:     {stats.completed_pieces}/{stats.total_pieces} ({format_bytes(stats.piece_length)} each)    Files: {len(stats.files)}",
        )

        # Piece map legend
        legend_y = 7
        circle = self._piece_circle
        self._safe_addstr(stdscr, legend_y, 2, "Pieces: ", A_BOLD)
        col = 10
        self._safe_addstr(stdscr, legend_y, col, circle, self._color_attr(COLOR_DOWNLOADED, A_BOLD))
        self._safe_addstr(stdscr, legend_y, col + 2, "Downloaded   ")
        col += 15
        self._safe_addstr(stdscr, legend_y, col, circle, self._color_attr(COLOR_DOWNLOADING, A_BLINK | A_BOLD))
        self._safe_addstr(stdscr, legend_y, col + 2, "Downloading   ")
        col += 16
        self._safe_addstr(stdscr, legend_y, col, circle, self._color_attr(COLOR_UNSTARTED, A_DIM))
        self._safe_addstr(stdscr, legend_y, col + 2, "Unstarted")

        # Scrollable grid of piece circles (two columns per circle for breathing room)
        grid_top = 9
        grid_height = max(0, max_y - grid_top - 2)
        cols_per_row = max(1, (max_x - 4) // 2)
        total_rows = (len(stats.piece_states) + cols_per_row - 1) // cols_per_row if stats.piece_states else 0
        max_scroll = max(0, total_rows - grid_height)
        self._piece_scroll = min(self._piece_scroll, max_scroll)

        for visible_row in range(grid_height):
            row_idx = self._piece_scroll + visible_row
            if row_idx >= total_rows:
                break
            start = row_idx * cols_per_row
            end = min(len(stats.piece_states), start + cols_per_row)
            y = grid_top + visible_row
            for offset, state in enumerate(stats.piece_states[start:end]):
                x = 2 + offset * 2
                if state is PieceState.COMPLETED:
                    attr = self._color_attr(COLOR_DOWNLOADED, A_BOLD)
                elif state is PieceState.DOWNLOADING:
                    attr = self._color_attr(COLOR_DOWNLOADING, A_BLINK | A_BOLD)
                else:
                    attr = self._color_attr(COLOR_UNSTARTED, A_DIM)
                self._safe_addstr(stdscr, y, x, circle, attr)

        footer = (
            " ↑/↓ Scroll Pieces  •  Esc/b Back  •  q Quit "
            if self._use_unicode
            else " Up/Down Scroll | Esc/b Back | q Quit "
        )
        self._safe_addstr(stdscr, max_y - 1, 0, footer, self._color_attr(COLOR_HEADER))
