"""Persistent folder bookmarks (local paths and s3:// locations)."""

from __future__ import annotations

import json
import os
from pathlib import Path


def config_dir() -> Path:
    """``$HC_CONFIG_DIR`` > ``$XDG_CONFIG_HOME/honux-commander`` > ``~/.config/honux-commander``."""
    if env := os.environ.get("HC_CONFIG_DIR"):
        return Path(env).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return Path(base) / "honux-commander"


class Bookmarks:
    """Ordered list of locations (``/abs/path`` or ``s3://bucket/prefix/``), saved as JSON."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or config_dir() / "bookmarks.json"
        self.items: list[str] = []
        self.load_error: str | None = None
        self.load()

    def load(self) -> None:
        self.items = []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            self.load_error = f"Cannot read bookmarks {self.path}: {exc}"
            return
        raw = data.get("bookmarks", []) if isinstance(data, dict) else []
        seen: set[str] = set()
        for loc in raw:
            if isinstance(loc, str) and loc and loc not in seen:
                seen.add(loc)
                self.items.append(loc)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"bookmarks": self.items}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)

    def __contains__(self, loc: str) -> bool:
        return loc in self.items

    def __iter__(self):
        return iter(self.items)

    def __len__(self) -> int:
        return len(self.items)

    def add(self, loc: str) -> bool:
        """Append ``loc``; returns False if it was already bookmarked."""
        if loc in self.items:
            return False
        self.items.append(loc)
        self.save()
        return True

    def remove(self, loc: str) -> bool:
        if loc not in self.items:
            return False
        self.items.remove(loc)
        self.save()
        return True
