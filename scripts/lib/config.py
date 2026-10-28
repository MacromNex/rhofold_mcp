"""Validated configuration loading for RhoFold MCP entrypoints."""

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, Iterable, Optional


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEVICE_RE = re.compile(r"^(cpu|cuda(:\d+)?|mps)$")
LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
PATH_KEYS = {"checkpoint_path"}
INT_RANGES = {
    "max_sequences": (1, 1_000_000),
    "msa_depth": (1, 1024),
    "relax_steps": (0, 100_000),
}
MAX_CONFIG_BYTES = 1024 * 1024


class ConfigError(ValueError):
    """Raised when a configuration file or resolved value is invalid."""


def _object_without_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ConfigError(f"duplicate configuration key: {key}")
        result[key] = value
    return result


def _reject_constant(value):
    raise ConfigError(f"non-finite JSON number is not allowed: {value}")


def load_config_file(config_file: Path) -> Dict[str, Any]:
    """Load a bounded, regular JSON config without symlink following."""
    config_file = Path(config_file)
    if config_file.is_symlink():
        raise ConfigError(f"configuration file must not be a symlink: {config_file}")
    if not config_file.exists():
        raise FileNotFoundError(f"Configuration file not found: {config_file}")
    if not config_file.is_file():
        raise ConfigError(f"configuration path is not a regular file: {config_file}")
    if config_file.stat().st_size > MAX_CONFIG_BYTES:
        raise ConfigError(f"configuration file exceeds {MAX_CONFIG_BYTES} bytes")

    try:
        with open(config_file, "r", encoding="utf-8") as handle:
            loaded = json.load(
                handle,
                object_pairs_hook=_object_without_duplicates,
                parse_constant=_reject_constant,
            )
    except json.JSONDecodeError as exc:
        raise ConfigError(f"invalid JSON configuration: {exc}") from exc

    if not isinstance(loaded, dict):
        raise ConfigError("configuration root must be a JSON object")
    return loaded


def _validate_value(key: str, value: Any) -> Any:
    if key == "max_sequences" and value is None:
        return None

    if key == "device":
        if not isinstance(value, str) or not DEVICE_RE.match(value):
            raise ConfigError("device must be cpu, mps, cuda, or cuda:<index>")
        return value

    if key == "log_level":
        if not isinstance(value, str) or value.upper() not in LOG_LEVELS:
            raise ConfigError("log_level must be DEBUG, INFO, WARNING, ERROR, or CRITICAL")
        return value.upper()

    if key in INT_RANGES:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"{key} must be an integer")
        minimum, maximum = INT_RANGES[key]
        if not minimum <= value <= maximum:
            raise ConfigError(f"{key} must be between {minimum} and {maximum}")
        return value

    if key in {"validate_sequence", "export_csv", "include_unrelaxed", "download_if_missing"}:
        if not isinstance(value, bool):
            raise ConfigError(f"{key} must be a boolean")
        return value

    if key in PATH_KEYS:
        if not isinstance(value, str) or not value.strip():
            raise ConfigError(f"{key} must be a non-empty path string")
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        return str(path.resolve())

    if isinstance(value, (dict, list)):
        raise ConfigError(
            f"{key} is not a supported scalar option; unsupported config sections are rejected"
        )
    if isinstance(value, float) and not math.isfinite(value):
        raise ConfigError(f"{key} must be finite")
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    raise ConfigError(f"unsupported value type for {key}: {type(value).__name__}")


def resolve_config(
    defaults: Dict[str, Any],
    config: Optional[Dict[str, Any]] = None,
    overrides: Optional[Dict[str, Any]] = None,
    allowed: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """Merge defaults, a JSON config, and explicit overrides with validation."""
    resolved = dict(defaults)
    allowed_keys = set(allowed if allowed is not None else defaults)
    allowed_keys.update(defaults)

    for source_name, source in (("config", config or {}), ("override", overrides or {})):
        if not isinstance(source, dict):
            raise ConfigError(f"{source_name} must be a mapping")
        for key, value in source.items():
            if key.startswith("_"):
                continue
            if key not in allowed_keys:
                raise ConfigError(f"unknown configuration option: {key}")
            resolved[key] = value

    for key in resolved:
        if not key.startswith("_"):
            resolved[key] = _validate_value(key, resolved[key])
    return resolved
