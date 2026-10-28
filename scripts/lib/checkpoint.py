"""Pinned checkpoint download, integrity verification, and safe loading."""

import hashlib
import os
import stat
from pathlib import Path
from typing import Any, Optional


MODEL_REPO_ID = "cuhkaih/rhofold"
MODEL_REVISION = "4458c1c5484a3a10a7f3059b9f0e8ca0447b23ac"
MODEL_FILENAME = "rhofold_pretrained_params.pt"
MODEL_SIZE = 508_317_553
MODEL_SHA256 = "3adb621978dfcd7ea0dc0edeb520d249f423d61530df85ff58a1fad2f33e5608"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_handle(handle) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def verify_checkpoint(
    checkpoint_path: Path,
    expected_sha256: Optional[str] = None,
    expected_size: Optional[int] = None,
) -> Path:
    """Verify that a checkpoint is a regular file with the expected identity."""
    checkpoint_path = Path(checkpoint_path)
    if checkpoint_path.is_symlink():
        raise ValueError(f"checkpoint must not be a symlink: {checkpoint_path}")
    if not checkpoint_path.exists():
        raise FileNotFoundError(f"checkpoint not found: {checkpoint_path}")
    mode = checkpoint_path.stat().st_mode
    if not stat.S_ISREG(mode):
        raise ValueError(f"checkpoint is not a regular file: {checkpoint_path}")
    size = checkpoint_path.stat().st_size
    if expected_size is not None and size != expected_size:
        raise ValueError(
            f"checkpoint size mismatch: expected {expected_size}, found {size}"
        )
    if expected_sha256 is not None:
        actual = _sha256(checkpoint_path)
        if actual.lower() != expected_sha256.lower():
            raise ValueError(
                f"checkpoint SHA-256 mismatch: expected {expected_sha256}, found {actual}"
            )
    return checkpoint_path


def resolve_checkpoint(
    checkpoint_path: Path,
    expected_sha256: Optional[str] = None,
    expected_size: Optional[int] = None,
    repo_id: str = MODEL_REPO_ID,
    revision: str = MODEL_REVISION,
    filename: str = MODEL_FILENAME,
    download_if_missing: bool = True,
) -> Path:
    """Resolve and verify a checkpoint before any deserialization."""
    checkpoint_path = _prepare_checkpoint(
        checkpoint_path,
        expected_sha256=expected_sha256,
        expected_size=expected_size,
        repo_id=repo_id,
        revision=revision,
        filename=filename,
        download_if_missing=download_if_missing,
    )
    verify_checkpoint(checkpoint_path, expected_sha256, expected_size)
    return checkpoint_path


def _prepare_checkpoint(
    checkpoint_path: Path,
    expected_sha256: Optional[str],
    expected_size: Optional[int],
    repo_id: str,
    revision: str,
    filename: str,
    download_if_missing: bool,
) -> Path:
    requested = Path(checkpoint_path).expanduser()
    if requested.is_symlink():
        raise ValueError(f"checkpoint must not be a symlink: {requested}")
    checkpoint_path = requested.resolve()
    if checkpoint_path.parent.exists() and not checkpoint_path.parent.is_dir():
        raise ValueError(
            f"checkpoint parent is not a directory: {checkpoint_path.parent}"
        )
    if not checkpoint_path.parent.exists():
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    if expected_sha256 is None or expected_size is None:
        raise ValueError(
            "checkpoint verification requires both SHA-256 and size pins"
        )
    if not checkpoint_path.exists():
        if not download_if_missing:
            raise FileNotFoundError(f"checkpoint not found: {checkpoint_path}")
        from huggingface_hub import snapshot_download

        snapshot_download(
            repo_id=repo_id,
            revision=revision,
            local_dir=str(checkpoint_path.parent),
            allow_patterns=[filename],
        )
    return checkpoint_path


def load_checkpoint(
    checkpoint_path: Path,
    torch: Any,
    expected_sha256: Optional[str] = None,
    expected_size: Optional[int] = None,
    repo_id: str = MODEL_REPO_ID,
    revision: str = MODEL_REVISION,
    filename: str = MODEL_FILENAME,
    download_if_missing: bool = True,
) -> Any:
    """Resolve, verify, and load a checkpoint with restricted deserialization."""
    checkpoint_path = _prepare_checkpoint(
        checkpoint_path,
        expected_sha256=expected_sha256,
        expected_size=expected_size,
        repo_id=repo_id,
        revision=revision,
        filename=filename,
        download_if_missing=download_if_missing,
    )
    requested = Path(checkpoint_path)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(str(requested), flags)
    except OSError as exc:
        raise ValueError(f"cannot open checkpoint safely: {exc}") from exc
    with os.fdopen(descriptor, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("checkpoint is not a regular file")
        if info.st_size != expected_size:
            raise ValueError(
                f"checkpoint size mismatch: expected {expected_size}, found {info.st_size}"
            )
        actual_sha256 = _sha256_handle(handle)
        if actual_sha256.lower() != expected_sha256.lower():
            raise ValueError(
                f"checkpoint SHA-256 mismatch: expected {expected_sha256}, found {actual_sha256}"
            )
        handle.seek(0)
        try:
            payload = torch.load(
                handle,
                map_location="cpu",
                weights_only=True,
            )
        except TypeError as exc:
            raise RuntimeError(
                "safe checkpoint loading requires PyTorch >= 1.13 "
                "(torch.load(weights_only=True))"
            ) from exc
    if not isinstance(payload, dict) or "model" not in payload:
        raise ValueError("checkpoint does not contain a 'model' state dictionary")
    return payload["model"]
