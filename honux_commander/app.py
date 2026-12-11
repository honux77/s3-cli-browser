"""Two-panel (commander-style) TUI for browsing local files and S3."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from datetime import datetime

from rich.text import Text
from textual import on, work
from textual.worker import get_current_worker
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import DataTable, Footer, Label, ProgressBar, Static

from .backends import Backend, Entry, LocalBackend, S3Backend, safe_cwd
from .bookmarks import Bookmarks
from .dialogs import ConfirmDialog, GoDialog, InputDialog
from .preview import PreviewPane
from .session import Session, existing_dir, load_session, save_session
from .transfer import copy_entries, move_entries

SEARCH_LIMIT = 5000
LOADING_BAR_DELAY = 0.15  # seconds; fast local listings finish before the bar would flicker


def human_size(n: int | None) -> str:
    if n is None:
        return "<DIR>"
    size = float(n)
    for unit in ("B", "K", "M", "G", "T"):
        if size < 1024 or unit == "T":
            return f"{int(size)}{unit}" if unit == "B" else f"{size:.1f}{unit}"
        size /= 1024
    return str(n)


def fmt_time(t: datetime | None) -> str:
    if t is None:
        return ""
    if t.tzinfo is not None:
        t = t.astimezone()
    return t.strftime("%Y-%m-%d %H:%M")


def parse_location(loc: str) -> tuple[str, str]:
    """'s3://bucket/prefix' -> ('s3', 'bucket/prefix/'); anything else -> ('local', abspath)."""
    if loc.startswith("s3://"):
        path = loc[5:].lstrip("/")
        if path and not path.endswith("/"):
            path += "/"
        return "s3", path
    return "local", os.path.abspath(os.path.expanduser(loc))


def open_with_system(path: str) -> None:
    """Open a local file or folder with the OS default app (Finder for folders on macOS)."""
    if sys.platform == "darwin":
        cmd = ["open", path]
    elif sys.platform.startswith("win"):
        os.startfile(path)  # type: ignore[attr-defined]
        return
    else:
        cmd = ["xdg-open", path]
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def location_of(backend: Backend, path: str) -> str:
    """Canonical location string for a backend path (inverse of parse_location)."""
    return "s3://" + path if backend.kind == "s3" else path


def display_location(loc: str) -> str:
    if loc.startswith("s3://"):
        return loc
    home = os.path.expanduser("~")
    return "~" + loc[len(home):] if loc == home or loc.startswith(home + os.sep) else loc


UP = Entry(name="..", path="", is_dir=True)


class FilePanel(Vertical):
    DEFAULT_CSS = """
    FilePanel { border: round $panel-lighten-2; width: 1fr; }
    FilePanel.active { border: round $accent; }
    FilePanel > .path { width: 1fr; background: $panel; padding: 0 1; text-style: bold; }
    FilePanel.active > .path { background: $accent 40%; }
    FilePanel > DataTable { height: 1fr; }
    FilePanel > .info { width: 1fr; color: $text-muted; padding: 0 1; }
    FilePanel > ProgressBar { display: none; height: 1; width: 1fr; padding: 0 1; }
    FilePanel > ProgressBar Bar { width: 1fr; }
    FilePanel.loading > ProgressBar { display: block; }
    FilePanel.loading > .info { display: none; }
    """

    def __init__(self, backend: Backend, path: str, *, id: str) -> None:
        super().__init__(id=id)
        self.backend = backend
        self.path = path
        self.entries: list[Entry] = []
        self.marked: set[str] = set()
        self.search: tuple[str, str] | None = None  # (pattern, base path)
        self.last_paths: dict[str, str] = {backend.kind: path}
        self.loading_since: float | None = None
        self._loading_timer = None

    def compose(self) -> ComposeResult:
        yield Label("", classes="path")
        table = DataTable(cursor_type="row", zebra_stripes=False)
        table.add_column("Name", key="name", width=40)
        table.add_column("Size", key="size", width=9)
        table.add_column("Modified", key="mtime", width=16)
        yield table
        yield Label("", classes="info")
        yield ProgressBar(total=None, show_eta=False, show_percentage=False)

    def on_mount(self) -> None:
        self.reload()

    def on_resize(self) -> None:
        # stretch the Name column so the table never scrolls horizontally
        table = self.table
        fixed = sum(c.width + 2 * table.cell_padding for k, c in table.columns.items() if k.value != "name")
        width = self.content_size.width - fixed - 2 * table.cell_padding - 2  # 2 = scrollbar
        col = table.columns[next(k for k in table.columns if k.value == "name")]
        col.width = max(12, width)
        col.auto_width = False
        table._require_update_dimensions = True
        table.refresh(layout=True)

    @property
    def table(self) -> DataTable:
        return self.query_one(DataTable)

    @property
    def location(self) -> str:
        """Directory that operations targeting this panel should use."""
        return self.search[1] if self.search else self.path

    # ------------------------------------------------------------ loading

    def set_loading(self, on: bool) -> None:
        """Show an animated bar in place of the info line while a listing/search is running."""
        if self._loading_timer is not None:
            self._loading_timer.stop()
            self._loading_timer = None
        if on:
            self.loading_since = time.monotonic()
            self._loading_timer = self.set_timer(LOADING_BAR_DELAY, lambda: self.add_class("loading"))
        else:
            self.loading_since = None
            self.remove_class("loading")

    def reload(self, focus_name: str | None = None) -> None:
        if focus_name is None and self.entries and self.table.row_count:
            cur = self.current()
            focus_name = cur.path if cur else None
        if self.search:
            self.run_search(*self.search)
        else:
            self.load(self.path, focus_name)

    def load(self, path: str, focus_path: str | None = None) -> None:
        self.search = None
        self._set_path_label(self.backend.display(path) + "  (loading…)")
        self.set_loading(True)
        self._load_worker(path, focus_path)

    @work(thread=True, exclusive=True, group="load")
    def _load_worker(self, path: str, focus_path: str | None) -> None:
        try:
            entries = self.backend.list(path)
        except Exception as exc:  # noqa: BLE001
            if not get_current_worker().is_cancelled:
                self.app.call_from_thread(self._load_failed, path, exc)
            return
        entries.sort(key=lambda e: (not e.is_dir, e.name.lower()))
        if not get_current_worker().is_cancelled:
            self.app.call_from_thread(self._show, path, entries, focus_path)

    def _load_failed(self, path: str, exc: Exception) -> None:
        self.set_loading(False)
        self.relabel()
        self.app.show_error(f"Cannot open {self.backend.display(path)}: {exc}")

    def _show(self, path: str, entries: list[Entry], focus_path: str | None) -> None:
        self.set_loading(False)
        if path != self.path:
            self.marked.clear()
        self.path = path
        self.last_paths[self.backend.kind] = path
        up = [UP] if self.backend.parent(path) is not None else []
        self._fill(up + entries, focus_path)
        self.relabel()

    def run_search(self, pattern: str, base: str) -> None:
        self.search = (pattern, base)
        self._set_path_label(f"search '{pattern}' in {self.backend.display(base)}  (searching…)")
        self.set_loading(True)
        self._search_worker(pattern, base)

    @work(thread=True, exclusive=True, group="load")
    def _search_worker(self, pattern: str, base: str) -> None:
        results: list[Entry] = []
        try:
            for e in self.backend.search(base, pattern):
                results.append(e)
                if len(results) >= SEARCH_LIMIT:
                    break
        except Exception as exc:  # noqa: BLE001
            if not get_current_worker().is_cancelled:
                self.app.call_from_thread(self._search_failed, exc)
            return
        results.sort(key=lambda e: (not e.is_dir, e.display.lower()))
        if not get_current_worker().is_cancelled:
            self.app.call_from_thread(self._show_search, pattern, base, results)

    def _search_failed(self, exc: Exception) -> None:
        self.set_loading(False)
        self.search = None
        self.relabel()
        self.app.show_error(f"Search failed: {exc}")

    def _show_search(self, pattern: str, base: str, results: list[Entry]) -> None:
        self.set_loading(False)
        self.marked.clear()
        self._fill([UP] + results, None)
        self.relabel()

    # ------------------------------------------------------------ rendering

    def _fill(self, entries: list[Entry], focus_path: str | None) -> None:
        self.entries = entries
        table = self.table
        table.clear()
        focus_row = 0
        for i, e in enumerate(entries):
            table.add_row(*self._row(e), key=str(i))
            if focus_path and e.path == focus_path:
                focus_row = i
        if entries:
            table.move_cursor(row=focus_row)
        self._update_info()

    def _row(self, e: Entry) -> tuple:
        marked = e.path in self.marked
        if e is UP:
            name = Text("..", style="bold")
        elif e.is_dir:
            name = Text(("* " if marked else "") + e.display + "/", style="bold #5fafff")
        else:
            name = Text(("* " if marked else "") + e.display)
        if marked:
            name.stylize("bold yellow")
        size = "" if e is UP else human_size(None if e.is_dir else e.size)
        if e.is_bucket:
            size = "<BKT>"
        return name, Text(size, justify="right"), fmt_time(e.mtime)

    def _refresh_row(self, i: int) -> None:
        name, size, mtime = self._row(self.entries[i])
        key = str(i)
        self.table.update_cell(key, "name", name)
        self.table.update_cell(key, "size", size)
        self.table.update_cell(key, "mtime", mtime)

    def _set_path_label(self, text: str, starred: bool = False) -> None:
        tag = "S3" if self.backend.kind == "s3" else "LOCAL"
        label = Text(f" {tag} ", style="bold reverse")
        if starred:
            label.append(" ★", style="bold yellow")
        label.append(" " + text)
        self.query_one(".path", Label).update(label)

    def relabel(self) -> None:
        """Redraw the path label from the current state (path, search, bookmark star)."""
        if self.search:
            pattern, base = self.search
            n = len(self.entries) - 1
            more = "+" if n >= SEARCH_LIMIT else ""
            self._set_path_label(
                f"search '{pattern}' in {self.backend.display(base)}  — {n}{more} found (Esc to exit)"
            )
            return
        bookmarks = getattr(self.app, "bookmarks", None)
        starred = bookmarks is not None and location_of(self.backend, self.path) in bookmarks
        self._set_path_label(self.backend.display(self.path), starred)

    # ------------------------------------------------------------ swapping

    _STATE = ("backend", "path", "entries", "marked", "search", "last_paths")

    def take_state(self) -> dict:
        self.workers.cancel_group(self, "load")  # late results would land in the wrong panel
        state = {k: getattr(self, k) for k in self._STATE}
        cur = self.current()
        state["focus"] = cur.path if cur else None
        state["row"] = self.table.cursor_row
        return state

    def put_state(self, state: dict) -> None:
        self.set_loading(False)  # take_state cancelled any running load
        for k in self._STATE:
            setattr(self, k, state[k])
        self._fill(self.entries, state["focus"])
        if state["focus"] in (None, "") and 0 <= state["row"] < len(self.entries):
            self.table.move_cursor(row=state["row"])  # e.g. cursor was on ".."
        self.relabel()

    def _update_info(self) -> None:
        files = [e for e in self.entries if e is not UP]
        n_dirs = sum(e.is_dir for e in files)
        total = sum(e.size or 0 for e in files if not e.is_dir)
        info = f"{n_dirs} dirs, {len(files) - n_dirs} files, {human_size(total)}"
        if self.marked:
            msize = sum(e.size or 0 for e in files if e.path in self.marked and not e.is_dir)
            info += f"   |   marked: {len(self.marked)} ({human_size(msize)})"
        self.query_one(".info", Label).update(Text(info))

    # ------------------------------------------------------------ selection

    def current(self) -> Entry | None:
        row = self.table.cursor_row
        if 0 <= row < len(self.entries):
            return self.entries[row]
        return None

    def selection(self) -> list[Entry]:
        if self.marked:
            return [e for e in self.entries if e.path in self.marked]
        cur = self.current()
        return [cur] if cur and cur is not UP else []

    def toggle_mark(self) -> None:
        row = self.table.cursor_row
        if not (0 <= row < len(self.entries)):
            return
        e = self.entries[row]
        if e is not UP and not e.is_bucket:
            self.marked.symmetric_difference_update({e.path})
            self._refresh_row(row)
            self._update_info()
        if row + 1 < len(self.entries):
            self.table.move_cursor(row=row + 1)

    def mark_all(self) -> None:
        paths = {e.path for e in self.entries if e is not UP and not e.is_bucket}
        self.marked = set() if paths <= self.marked else paths
        for i in range(len(self.entries)):
            self._refresh_row(i)
        self._update_info()

    # ------------------------------------------------------------ navigation

    def open_current(self) -> None:
        e = self.current()
        if e is None:
            return
        if e is UP:
            self.go_up()
        elif self.search:
            # jump to the folder (or the folder containing the file)
            if e.is_dir:
                self.load(e.path)
            else:
                self.load(self.backend.parent(e.path) or self.backend.root(), e.path)
        elif e.is_dir:
            self.load(e.path)
        elif self.backend.kind == "local":
            self.app.open_external(e.path)
        else:
            self.app.notify("로컬 파일만 실행할 수 있습니다.", timeout=3)

    def go_up(self) -> None:
        if self.search:
            self.load(self.search[1])
            return
        parent = self.backend.parent(self.path)
        if parent is not None:
            self.load(parent, focus_path=self.path)

    def set_backend(self, backend: Backend, path: str | None = None) -> None:
        self.last_paths[self.backend.kind] = self.path
        self.backend = backend
        self.marked.clear()
        self.entries = []
        self.load(path if path is not None else self.last_paths.get(backend.kind, backend.root()))


class StatusBar(Static):
    DEFAULT_CSS = """
    StatusBar { height: 1; padding: 0 1; background: $boost; }
    StatusBar.error { background: $error 40%; }
    """


class CommanderApp(App):
    TITLE = "Honux Commander"
    CSS = """
    #panels { height: 1fr; }
    #preview { display: none; }
    #panels.previewing > #preview { display: block; }
    """

    BINDINGS = [
        Binding("tab", "switch_panel", "Switch", priority=True),
        Binding("backspace", "go_up", "Up", show=False),
        Binding("space,insert", "mark", "Mark", show=False),
        Binding("ctrl+a", "mark_all", "Mark all", show=False),
        Binding("f5,c", "copy", "Copy"),
        Binding("f6,m", "move", "Move"),
        Binding("f7,n", "mkdir", "Mkdir"),
        Binding("shift+f6,e", "rename", "Rename"),
        Binding("f8,d,delete", "delete", "Delete"),
        Binding("/,ctrl+f", "search", "Search"),
        Binding("f2,s", "toggle_source", "Local⇄S3"),
        Binding("g", "goto", "Go"),
        Binding("o", "open_folder", "Finder"),
        Binding("f3,p", "toggle_preview", "Preview"),
        Binding("b", "bookmark", "Bookmark"),
        Binding("ctrl+u", "swap_panels", "Swap", show=False),
        Binding("ctrl+r,r", "refresh", "Refresh"),
        Binding("escape", "escape", "Exit search", show=False),
        Binding("f10,q", "quit_app", "Quit"),
    ]

    def __init__(self, left: str | None = None, right: str | None = None, profile: str | None = None,
                 region: str | None = None, endpoint_url: str | None = None,
                 restore: bool = True) -> None:
        """``left`` given: open it in both panels (or ``left``/``right``).
        No ``left``: restore the panels from the last exit (if ``restore``), else the cwd."""
        super().__init__()
        self.local = LocalBackend()
        self._s3: S3Backend | None = None
        self._s3_args = dict(profile=profile, region=region, endpoint_url=endpoint_url)
        self._cwd_note: str | None = None
        try:
            os.getcwd()
        except OSError:  # started from a directory that has since been deleted
            fallback = safe_cwd()
            os.chdir(fallback)
            self._cwd_note = f"Current directory no longer exists — opened {self.local.display(fallback)}"
        self._initial_active = "left"
        self.session_saving = True
        session = load_session() if left is None and restore else None
        if session is not None:
            self._initial = (self._restorable(session.left), self._restorable(session.right))
            self._initial_active = session.active
        else:
            left = self._local_arg(left or ".")
            self._initial = (left, left if right is None else self._local_arg(right))
        self.bookmarks = Bookmarks()
        self.busy = False
        self._last_progress = 0.0
        self.preview_on = False

    @staticmethod
    def _local_arg(loc: str) -> str:
        """A local file argument opens the folder that contains it."""
        if loc.startswith("s3://"):
            return loc
        path = os.path.abspath(os.path.expanduser(loc))
        return os.path.dirname(path) if os.path.isfile(path) else path

    @staticmethod
    def _restorable(loc: str) -> str:
        """A saved local folder that has since disappeared falls back to its nearest ancestor."""
        if loc.startswith("s3://"):
            return loc
        return existing_dir(loc) or safe_cwd()

    def save_session(self) -> None:
        panels = {p.id: p for p in self.query(FilePanel)}
        if set(panels) != {"left", "right"}:
            return
        locs = {k: location_of(p.backend, p.location) for k, p in panels.items()}
        try:
            active = getattr(self, "_active", None)
            save_session(Session(locs["left"], locs["right"], active.id if active else "left"))
        except OSError:
            pass  # never block quitting on an unwritable config dir

    def exit(self, *args, **kwargs) -> None:
        if self.session_saving:
            self.session_saving = False  # once
            self.save_session()
        super().exit(*args, **kwargs)

    # ------------------------------------------------------------ backends

    @property
    def s3(self) -> S3Backend:
        if self._s3 is None:
            self._s3 = S3Backend(**self._s3_args)
        return self._s3

    def backend_for(self, kind: str) -> Backend:
        return self.s3 if kind == "s3" else self.local

    def _make_panel(self, loc: str, id: str) -> FilePanel:
        kind, path = parse_location(loc)
        try:
            backend = self.backend_for(kind)
        except Exception as exc:  # noqa: BLE001 - e.g. unknown profile
            self._startup_error = f"S3 unavailable: {exc}"
            backend, path = self.local, safe_cwd()
        return FilePanel(backend, path, id=id)

    # ------------------------------------------------------------ layout

    def compose(self) -> ComposeResult:
        self._startup_error = None
        with Horizontal(id="panels"):
            yield self._make_panel(self._initial[0], "left")
            yield self._make_panel(self._initial[1], "right")
            yield PreviewPane(id="preview")
        yield StatusBar("Tab: switch panel · Enter: open · Backspace: up · Space: mark", id="status")
        yield Footer()

    def on_mount(self) -> None:
        self.set_active(self.query_one(f"#{self._initial_active}", FilePanel))
        if self._startup_error:
            self.show_error(self._startup_error)
        elif self.bookmarks.load_error:
            self.show_error(self.bookmarks.load_error)
        elif self._cwd_note:
            self.show_status(self._cwd_note)

    @property
    def active(self) -> FilePanel:
        return self._active

    @property
    def other(self) -> FilePanel:
        return self.query_one("#right" if self._active.id == "left" else "#left", FilePanel)

    def set_active(self, panel: FilePanel) -> None:
        self._active = panel
        for p in self.query(FilePanel):
            p.set_class(p is panel, "active")
        self._layout_preview()
        panel.table.focus()

    # ------------------------------------------------------------ preview

    @property
    def preview(self) -> PreviewPane:
        return self.query_one("#preview", PreviewPane)

    def _layout_preview(self) -> None:
        """With preview on, the pane takes the place of the inactive panel."""
        active = self._active
        for p in self.query(FilePanel):
            p.display = p is active or not self.preview_on
        if not self.preview_on:
            return
        panels = self.query_one("#panels")
        if active.id == "left":
            panels.move_child(self.preview, after=active)
        else:
            panels.move_child(self.preview, before=active)
        self.update_preview()

    def update_preview(self) -> None:
        if not self.preview_on:
            return
        panel = self.active
        e = panel.current()
        if e is None or e is UP:
            self.preview.show(panel.backend, None)
            return
        info = "" if e.is_dir else f"{human_size(e.size)}  {fmt_time(e.mtime)}".strip()
        self.preview.show(panel.backend, e, info)

    def action_toggle_preview(self) -> None:
        self.preview_on = not self.preview_on
        self.query_one("#panels").set_class(self.preview_on, "previewing")
        if not self.preview_on:
            self.preview.clear()
        self._layout_preview()
        self.active.table.focus()

    @on(DataTable.RowHighlighted)
    def _row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if self.preview_on and event.data_table.parent is getattr(self, "_active", None):
            self.update_preview()

    @on(DataTable.RowSelected)
    def _row_selected(self, event: DataTable.RowSelected) -> None:
        panel = event.data_table.parent
        if isinstance(panel, FilePanel):
            panel.open_current()

    def on_descendant_focus(self, event) -> None:
        widget = event.widget
        if isinstance(widget, DataTable) and isinstance(widget.parent, FilePanel):
            if widget.parent is not getattr(self, "_active", None):
                self.set_active(widget.parent)

    # ------------------------------------------------------------ status

    def show_status(self, msg: str) -> None:
        bar = self.query_one("#status", StatusBar)
        bar.remove_class("error")
        bar.update(Text(msg))

    def show_error(self, msg: str) -> None:
        bar = self.query_one("#status", StatusBar)
        bar.add_class("error")
        bar.update(Text(msg))
        self.notify(msg, severity="error", timeout=6, markup=False)

    # ------------------------------------------------------------ actions

    def check_action(self, action: str, parameters: tuple) -> bool | None:
        # while a dialog is open, the panel shortcuts (c, d, q, …) must not fire
        if len(self.screen_stack) > 1 and action not in ("quit", "command_palette"):
            return False
        return True

    def action_quit_app(self) -> None:
        self.exit()

    def open_external(self, path: str) -> None:
        try:
            open_with_system(path)
        except OSError as exc:
            self.show_error(f"Open failed: {exc}")
        else:
            self.show_status(f"Opened {path}")

    def action_open_folder(self) -> None:
        panel = self.active
        if panel.backend.kind != "local":
            self.show_error("Open folder works only for local panels")
            return
        self.open_external(panel.location)

    def action_switch_panel(self) -> None:
        self.set_active(self.other)

    def action_go_up(self) -> None:
        self.active.go_up()

    def action_mark(self) -> None:
        self.active.toggle_mark()

    def action_mark_all(self) -> None:
        self.active.mark_all()

    def action_refresh(self) -> None:
        self.active.reload()
        self.other.reload()

    def action_escape(self) -> None:
        if self.active.search:
            self.active.load(self.active.search[1])
        elif self.active.marked:
            self.active.marked.clear()
            self.active.reload()

    def action_toggle_source(self) -> None:
        panel = self.active
        target = "local" if panel.backend.kind == "s3" else "s3"
        try:
            panel.set_backend(self.backend_for(target))
        except Exception as exc:  # noqa: BLE001
            self.show_error(f"S3 unavailable: {exc}")

    def go_to(self, loc: str, panel: FilePanel | None = None) -> None:
        panel = panel or self.active
        kind, path = parse_location(loc)
        try:
            backend = self.backend_for(kind)
        except Exception as exc:  # noqa: BLE001
            self.show_error(f"S3 unavailable: {exc}")
            return
        if backend is panel.backend:
            panel.load(path)
        else:
            panel.set_backend(backend, path)

    def action_goto(self) -> None:
        panel = self.active

        def done(value: str | None) -> None:
            if value:
                self.go_to(value, panel)

        current = panel.backend.display(panel.location)
        self.push_screen(GoDialog(self.bookmarks, display_location, current), done)

    def action_bookmark(self) -> None:
        """Toggle bookmarks for the marked folders, the folder under the cursor, or the current folder."""
        panel = self.active
        if panel.marked:
            paths = [e.path for e in panel.entries if e.path in panel.marked and e.is_dir]
            if not paths:
                self.show_error("Only folders can be bookmarked")
                return
        else:
            cur = panel.current()
            paths = [cur.path if cur is not None and cur is not UP and cur.is_dir else panel.location]
        locs = [location_of(panel.backend, p) for p in paths]
        try:
            if all(loc in self.bookmarks for loc in locs):
                for loc in locs:
                    self.bookmarks.remove(loc)
                verb = "Removed bookmark"
            else:
                for loc in locs:
                    self.bookmarks.add(loc)
                verb = "Bookmarked"
        except OSError as exc:
            self.show_error(f"Cannot save bookmarks: {exc}")
            return
        what = display_location(locs[0]) if len(locs) == 1 else f"{len(locs)} folders"
        self.show_status(f"{verb} {what}  (g to open bookmarks)")
        for p in self.query(FilePanel):
            p.relabel()

    def action_swap_panels(self) -> None:
        left, right = self.query_one("#left", FilePanel), self.query_one("#right", FilePanel)
        was_left = self.active is left
        ls, rs = left.take_state(), right.take_state()
        left.put_state(rs)
        right.put_state(ls)
        # focus follows the content that was active
        self.set_active(right if was_left else left)

    def action_mkdir(self) -> None:
        panel = self.active
        base = panel.location
        at_root = panel.backend.kind == "s3" and base == ""
        title = "New bucket name" if at_root else f"New folder in {panel.backend.display(base)}"

        def done(name: str | None) -> None:
            if not name:
                return
            if "/" in name.strip("/") and at_root:
                self.show_error("Invalid bucket name")
                return
            self._run_mkdir(panel, base, name)

        self.push_screen(InputDialog(title, placeholder="name"), done)

    @work(thread=True, group="op")
    def _run_mkdir(self, panel: FilePanel, base: str, name: str) -> None:
        try:
            new = panel.backend.mkdir(base, name)
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(self.show_error, f"mkdir failed: {exc}")
            return
        self.call_from_thread(self.show_status, f"Created {panel.backend.display(new)}")
        self.call_from_thread(panel.load, base, new)

    def action_rename(self) -> None:
        panel = self.active
        entries = panel.selection()
        if not entries:
            return
        if len(entries) > 1:
            self.show_error("Rename works on one item at a time — unmark the others (Esc)")
            return
        entry = entries[0]
        if entry.is_bucket:
            self.show_error("Renaming buckets is not supported")
            return
        # pre-select the stem so typing replaces the name but keeps the extension
        stem = len(entry.name)
        if not entry.is_dir:
            dot = entry.name.rfind(".")
            if dot > 0:
                stem = dot

        def done(name: str | None) -> None:
            if name and name != entry.name:
                self._run_rename(panel, entry, name)

        self.push_screen(
            InputDialog(f"Rename {entry.display}", placeholder="new name", value=entry.name,
                        select=(0, stem)),
            done,
        )

    @work(thread=True, group="op")
    def _run_rename(self, panel: FilePanel, entry: Entry, name: str) -> None:
        if not self._begin():
            return
        try:
            if panel.backend.kind == "s3" and entry.is_dir:
                self.call_from_thread(self.show_status, f"Renaming {entry.display} …")
            new = panel.backend.rename(entry, name)
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(self.show_error, f"Rename failed: {exc}")
            self.busy = False
            return
        self.busy = False
        self.call_from_thread(self.show_status, f"Renamed {entry.name} → {name}")
        panel.marked.discard(entry.path)
        for p in self.query(FilePanel):
            if p is panel and not p.search:
                self.call_from_thread(p.load, p.path, new)
            else:
                self.call_from_thread(p.reload)

    def action_delete(self) -> None:
        panel = self.active
        entries = panel.selection()
        if not entries:
            return
        if any(e.is_bucket for e in entries):
            self.show_error("Deleting buckets is not supported")
            return
        names = ", ".join(e.display for e in entries[:5]) + (" …" if len(entries) > 5 else "")
        has_dir = any(e.is_dir for e in entries)
        body = names + ("\n\nFolders are deleted recursively!" if has_dir else "")

        def done(ok: bool | None) -> None:
            if ok:
                self._run_delete(panel, entries)

        self.push_screen(ConfirmDialog(f"Delete {len(entries)} item(s)?", body), done)

    @work(thread=True, group="op")
    def _run_delete(self, panel: FilePanel, entries: list[Entry]) -> None:
        if not self._begin():
            return
        try:
            for i, e in enumerate(entries, 1):
                self.call_from_thread(self.show_status, f"Deleting {i}/{len(entries)}: {e.display}")
                panel.backend.delete(e)
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(self.show_error, f"Delete failed: {exc}")
        else:
            self.call_from_thread(self.show_status, f"Deleted {len(entries)} item(s)")
        finally:
            self._end(panel)

    def action_copy(self) -> None:
        self._transfer(move=False)

    def action_move(self) -> None:
        self._transfer(move=True)

    def _transfer(self, move: bool) -> None:
        src, dst = self.active, self.other
        entries = src.selection()
        if not entries:
            return
        verb = "Move" if move else "Copy"
        if src.backend.kind == "local" and dst.backend.kind == "s3":
            verb += " (upload)"
        elif src.backend.kind == "s3" and dst.backend.kind == "local":
            verb += " (download)"
        names = ", ".join(e.display for e in entries[:5]) + (" …" if len(entries) > 5 else "")
        body = f"{names}\n\n→ {dst.backend.display(dst.location)}"

        def done(ok: bool | None) -> None:
            if ok:
                self._run_transfer(src, entries, dst, move)

        self.push_screen(ConfirmDialog(f"{verb} {len(entries)} item(s)?", body), done)

    @work(thread=True, group="op")
    def _run_transfer(self, src: FilePanel, entries: list[Entry], dst: FilePanel, move: bool) -> None:
        if not self._begin():
            return
        verb = "Moving" if move else "Copying"
        start = time.monotonic()

        def progress(done: int, total: int, label: str) -> None:
            now = time.monotonic()
            if now - self._last_progress < 0.1 and done < total:
                return
            self._last_progress = now
            pct = min(100, done * 100 // total)
            bar = "█" * (pct // 5) + "░" * (20 - pct // 5)
            self.call_from_thread(
                self.show_status, f"{verb} {bar} {pct:3d}% {human_size(done)}/{human_size(total)}  {label}"
            )

        try:
            fn = move_entries if move else copy_entries
            n = fn(src.backend, entries, dst.backend, dst.location, progress)
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(self.show_error, f"{verb} failed: {exc}")
        else:
            secs = time.monotonic() - start
            self.call_from_thread(self.show_status, f"{'Moved' if move else 'Copied'} {n} file(s) in {secs:.1f}s")
        finally:
            src.marked.clear()
            self._end(src, dst)

    def _begin(self) -> bool:
        if self.busy:
            self.call_from_thread(self.show_error, "Another operation is running")
            return False
        self.busy = True
        return True

    def _end(self, *_panels: FilePanel) -> None:
        self.busy = False
        # both panels may show the affected location, so refresh both
        for p in self.query(FilePanel):
            self.call_from_thread(p.reload)

    def action_search(self) -> None:
        panel = self.active

        def done(pattern: str | None) -> None:
            if pattern:
                panel.run_search(pattern, panel.location)

        where = panel.backend.display(panel.location)
        self.push_screen(
            InputDialog(f"Search recursively in {where}", placeholder="substring or glob (*.log)"), done
        )
