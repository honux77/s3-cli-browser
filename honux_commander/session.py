"""Remember where the panels were on exit, so the next start can pick up there."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from .bookmarks import config_dir


def session_file() -> Path:
    return config_dir() / "session.json"


@dataclass
class Session:
    left: str
    right: str
    active: str = "left"  # "left" | "right"


def load_session(path: Path | None = None) -> Session | None:
    """The saved session, or None if there is none or it is unreadable."""
    try:
        data = json.loads((path or session_file()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    left, right = data.get("left"), data.get("right")
    if not (isinstance(left, str) and left and isinstance(right, str) and right):
        return None
    active = data.get("active") if data.get("active") in ("left", "right") else "left"
    return Session(left, right, active)


def save_session(session: Session, path: Path | None = None) -> None:
    path = path or session_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    data = {"left": session.left, "right": session.right, "active": session.active}
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def existing_dir(path: str) -> str | None:
    """``path`` if it is a directory, else its nearest existing ancestor directory."""
    cand = path
    while cand:
        if os.path.isdir(cand):
            return cand
        parent = os.path.dirname(cand.rstrip(os.sep)) or os.sep
        if parent == cand:
            break
        cand = parent
    return None
