"""Path containment helpers compatible with Python 3.7."""

import re
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SAFE_COMPONENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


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
