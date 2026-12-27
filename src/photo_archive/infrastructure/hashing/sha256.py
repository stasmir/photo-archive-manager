"""Streaming SHA-256 calculation for immutable source observations."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import BinaryIO

DEFAULT_CHUNK_SIZE = 8 * 1024 * 1024


def sha256_file(path: Path, *, chunk_size: int = DEFAULT_CHUNK_SIZE) -> str:
    """Return a file's SHA-256 digest without reading the entire file into memory."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than zero")

    digest = hashlib.sha256()
    with path.open("rb") as source:
        _update_digest(source, digest, chunk_size)
    return digest.hexdigest()


def _update_digest(source: BinaryIO, digest: hashlib._Hash, chunk_size: int) -> None:
    while chunk := source.read(chunk_size):
        digest.update(chunk)
