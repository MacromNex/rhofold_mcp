"""Path containment helpers compatible with Python 3.7."""

import re
import logging
import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SAFE_COMPONENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class NoFollowFileHandler(logging.FileHandler):
    """File handler that refuses to follow a symlink at open time."""

    def _open(self):
        flags = os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        if "a" in self.mode:
            flags |= os.O_APPEND
        else:
            flags |= os.O_TRUNC
        descriptor = os.open(self.baseFilename, flags, 0o600)
        return os.fdopen(
            descriptor,
            self.mode,
            encoding=self.encoding,
            errors=getattr(self, "errors", None),
        )


def open_text_no_follow(path: Path, mode: str = "w", encoding: str = "utf-8"):
    """Open a text file without following a symlink at the final component."""
    path = Path(path)
    flags = os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    if "a" in mode:
        flags |= os.O_APPEND
    else:
        flags |= os.O_TRUNC
    descriptor = os.open(str(path), flags, 0o600)
    return os.fdopen(descriptor, mode, encoding=encoding)


def validate_component(value: str, label: str = "name") -> str:
    """Return a safe single path component or raise ValueError."""
    if not isinstance(value, str) or not SAFE_COMPONENT.match(value):
        raise ValueError(f"unsafe sequence name for {label}: {value!r}")
    if value in {".", ".."}:
        raise ValueError(f"unsafe sequence name for {label}: {value!r}")
    return value


def is_within(path: Path, root: Path) -> bool:
    """Return True when the resolved path is within the resolved root."""
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False
