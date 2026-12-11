from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, OptionList
from textual.widgets.option_list import Option

DIALOG_CSS = """
InputDialog, ConfirmDialog { align: center middle; }
.dialog {
    width: 70; height: auto; padding: 1 2;
    border: thick $accent; background: $surface;
}
.dialog .title { text-style: bold; margin-bottom: 1; }
.dialog .buttons { height: auto; margin-top: 1; align-horizontal: right; }
.dialog Button { margin-left: 1; }
"""


class InputDialog(ModalScreen[str | None]):
    DEFAULT_CSS = DIALOG_CSS
    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, title: str, placeholder: str = "", value: str = "",
                 select: tuple[int, int] | None = None) -> None:
        super().__init__(classes="dialog-screen")
        self._title = title
        self._placeholder = placeholder
        self._value = value
        self._select = select  # (start, end) of value to pre-select

    def on_mount(self) -> None:
        if self._select is not None:
            from textual.widgets.input import Selection

            inp = self.query_one(Input)
            inp.focus()
            inp.selection = Selection(*self._select)

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(self._title, classes="title")
            yield Input(value=self._value, placeholder=self._placeholder)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip() or None)

    def action_cancel(self) -> None:
        self.dismiss(None)


PATH_PREFIXES = ("/", "~", ".", "s3://")


class GoDialog(ModalScreen[str | None]):
    """Path input plus a filterable bookmark list.

    Typing filters bookmarks; ↑/↓ pick one; Enter goes to the highlighted row.
    When the typed text looks like a path, a "Go to <text>" row is offered first.
    Ctrl+R removes the highlighted bookmark.
    """

    DEFAULT_CSS = DIALOG_CSS + """
    GoDialog { align: center middle; }
    GoDialog OptionList { height: auto; max-height: 16; margin-top: 1; }
    GoDialog .hint { color: $text-muted; margin-top: 1; }
    """
    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("up", "move(-1)", show=False, priority=True),
        Binding("down", "move(1)", show=False, priority=True),
        Binding("ctrl+r", "remove", "Remove bookmark", priority=True),
    ]

    def __init__(self, bookmarks, display, current: str = "") -> None:
        super().__init__(classes="dialog-screen")
        self._bookmarks = bookmarks  # Bookmarks
        self._display = display  # loc -> label
        self._current = current
        self._rows: list[str] = []  # location per option row

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label("Go to — type a path, or pick a bookmark", classes="title")
            yield Input(placeholder=f"filter bookmarks, or path (now: {self._current})")
            yield OptionList()
            yield Label("↑↓ select · Enter go · Ctrl+R remove bookmark · Esc cancel", classes="hint")

    def on_mount(self) -> None:
        self._rebuild("")
        self.query_one(Input).focus()

    def _rebuild(self, text: str) -> None:
        text = text.strip()
        needle = text.lower()
        rows: list[str] = []
        options: list[Option] = []
        if text.startswith(PATH_PREFIXES):
            rows.append(text)
            options.append(Option(Text.assemble(("→ ", "bold"), f"Go to {text}")))
        for loc in self._bookmarks:
            label = self._display(loc)
            if needle and needle not in label.lower() and needle not in loc.lower():
                continue
            rows.append(loc)
            options.append(Option(Text.assemble(("★ ", "yellow"), label)))
        if not self._bookmarks:
            options.append(Option(Text("(no bookmarks yet — press b on a folder)", style="dim"), disabled=True))
        elif len(rows) == 0:
            options.append(Option(Text("(no matching bookmark)", style="dim"), disabled=True))
        self._rows = rows
        ol = self.query_one(OptionList)
        ol.clear_options()
        ol.add_options(options)
        ol.highlighted = 0 if rows else None

    def on_input_changed(self, event: Input.Changed) -> None:
        self._rebuild(event.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        idx = self.query_one(OptionList).highlighted
        if idx is not None and idx < len(self._rows):
            self.dismiss(self._rows[idx])
        else:
            self.dismiss(event.value.strip() or None)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_index < len(self._rows):
            self.dismiss(self._rows[event.option_index])

    def action_move(self, delta: int) -> None:
        ol = self.query_one(OptionList)
        if not self._rows:
            return
        cur = ol.highlighted if ol.highlighted is not None else -delta
        ol.highlighted = max(0, min(len(self._rows) - 1, cur + delta))

    def action_remove(self) -> None:
        idx = self.query_one(OptionList).highlighted
        if idx is None or idx >= len(self._rows) or self._rows[idx] not in self._bookmarks:
            return
        loc = self._rows[idx]
        self._bookmarks.remove(loc)
        self.notify(f"Removed bookmark {self._display(loc)}", markup=False)
        self._rebuild(self.query_one(Input).value)
        ol = self.query_one(OptionList)
        if self._rows:
            ol.highlighted = min(idx, len(self._rows) - 1)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ConfirmDialog(ModalScreen[bool]):
    DEFAULT_CSS = DIALOG_CSS
    BINDINGS = [("escape", "no", "No"), ("y", "yes", "Yes"), ("n", "no", "No")]

    def __init__(self, title: str, body: str = "") -> None:
        super().__init__(classes="dialog-screen")
        self._title = title
        self._body = body

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(self._title, classes="title")
            if self._body:
                yield Label(self._body)
            with Horizontal(classes="buttons"):
                yield Button("Yes (y)", variant="primary", id="yes")
                yield Button("No (n)", id="no")

    def on_mount(self) -> None:
        self.query_one("#yes", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)
