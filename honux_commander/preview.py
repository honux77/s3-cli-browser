"""Quick-view pane: shows the image (or file info) under the active panel's cursor.

Images are drawn with textual-image, which picks the best method the terminal supports:
the kitty graphics protocol (kitty, Ghostty), Sixel, or coloured half-cells elsewhere.
Importing it probes the terminal, which only works before Textual takes over stdin,
so this module must be imported before the app starts (app.py does that).
"""

from __future__ import annotations

import io
import logging
import os

from rich.text import Text
from textual import work
from textual.containers import Center, Middle, Vertical
from textual.widgets import Label, Static
from textual.worker import get_current_worker

# A terminal that never answers the probe makes textual-image log a warning with a traceback
# to stderr; it then just falls back to half-cell drawing, so keep the screen clean.
logging.getLogger("textual_image").addHandler(logging.NullHandler())
logging.getLogger("textual_image").propagate = False

from textual_image.widget import Image  # noqa: E402 - probes the terminal on import

from .backends import Backend, Entry

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".ico", ".tga"}
S3_MAX_BYTES = 20 * 1024 * 1024  # don't download anything bigger just to preview it
MAX_PIXELS = 2048  # downscale huge photos before sending them to the terminal
DEBOUNCE = 0.1  # seconds; holding an arrow key shouldn't decode every image on the way


def is_image(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in IMAGE_EXTS


def load_image(data: bytes):
    """Decode image bytes into (PIL image small enough to send to the terminal, original size)."""
    from PIL import Image as PILImage

    img = PILImage.open(io.BytesIO(data))
    img.load()
    size = img.size
    if img.width > MAX_PIXELS or img.height > MAX_PIXELS:
        img.thumbnail((MAX_PIXELS, MAX_PIXELS))
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA")
    return img, size


class PreviewPane(Vertical):
    DEFAULT_CSS = """
    PreviewPane { border: round $panel-lighten-2; width: 1fr; }
    PreviewPane > .path { width: 1fr; background: $panel; padding: 0 1; text-style: bold; }
    PreviewPane > Middle { height: 1fr; }
    PreviewPane Center { width: 1fr; }
    PreviewPane Image { width: auto; height: auto; }
    PreviewPane #preview-msg { width: auto; color: $text-muted; text-align: center; }
    PreviewPane > .info { width: 1fr; color: $text-muted; padding: 0 1; }
    """

    def __init__(self, *, id: str) -> None:
        super().__init__(id=id)
        self.shown: tuple[str, str] | None = None  # (backend kind, path) on screen or loading
        self._timer = None
        self._info = ""

    def compose(self):
        yield Label("", classes="path")
        with Middle():
            with Center():
                yield Image(None, id="preview-img")
            with Center():
                yield Static("", id="preview-msg")
        yield Label("", classes="info")

    @property
    def image(self) -> Image:
        return self.query_one("#preview-img", Image)

    def _message(self, text: str) -> None:
        self.query_one("#preview-msg", Static).update(Text(text))

    def clear(self) -> None:
        """Forget the current file and release the image (deletes it from the terminal)."""
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        self.shown = None
        self.workers.cancel_group(self, "preview")
        self.image.image = None
        self.image.display = False
        self._message("")
        self.query_one(".path", Label).update("")
        self.query_one(".info", Label).update("")

    def show(self, backend: Backend, entry: Entry | None, info: str = "") -> None:
        key = None if entry is None or not entry.path else (backend.kind, entry.path)
        if key is not None and key == self.shown:
            return
        self.clear()
        self.shown = key
        tag = "S3" if backend.kind == "s3" else "LOCAL"
        title = Text.assemble((f"PREVIEW·{tag} ", "bold"), entry.display if key else "")
        self.query_one(".path", Label).update(title)
        self._info = info
        self.query_one(".info", Label).update(Text(info))
        if key is None:
            return
        if entry.is_dir:
            self._message(f"{entry.name}/\n\nfolder")
        elif not is_image(entry.name):
            self._message(f"{entry.name}\n\nno preview")
        elif backend.kind == "s3" and (entry.size or 0) > S3_MAX_BYTES:
            self._message(f"{entry.name}\n\ntoo large to preview from S3 (> {S3_MAX_BYTES // 2**20} MB)")
        else:
            self._message("loading…")
            self._timer = self.set_timer(DEBOUNCE, lambda: self._load(backend, entry.path, key))

    @work(thread=True, exclusive=True, group="preview")
    def _load(self, backend: Backend, path: str, key: tuple[str, str]) -> None:
        try:
            img, size = load_image(backend.read_bytes(path))
        except Exception as exc:  # noqa: BLE001 - corrupt file, S3 error, unsupported format …
            if not get_current_worker().is_cancelled:
                self.app.call_from_thread(self._failed, key, exc)
            return
        if not get_current_worker().is_cancelled:
            self.app.call_from_thread(self._loaded, key, img, size)

    def _loaded(self, key: tuple[str, str], img, size: tuple[int, int]) -> None:
        if key != self.shown:
            return
        self._message("")
        self.image.image = img
        self.image.display = True
        w, h = size
        self.query_one(".info", Label).update(Text(f"{w}×{h}  {self._info}".rstrip()))

    def _failed(self, key: tuple[str, str], exc: Exception) -> None:
        if key == self.shown:
            self._message(f"cannot preview: {exc}")
