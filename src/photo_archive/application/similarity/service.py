"""Read-only perceptual hashing and candidate similarity grouping."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import imagehash
from PIL import Image, UnidentifiedImageError
from sqlalchemy import select

from photo_archive.infrastructure.database.catalog import (
    InventoryCatalog,
    MediaFileRecord,
    MediaPerceptualHashRecord,
    VolumeRecord,
)

SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}


@dataclass(frozen=True, slots=True)
class SimilaritySummary:
    processed: int
    unchanged: int
    unsupported: int
    changed: int
    errors: int


@dataclass(frozen=True, slots=True)
class SimilarImagePair:
    distance: int
    left: tuple[str, str]
    right: tuple[str, str]


def perceptual_hash_file(path: Path) -> str:
    """Return a 64-bit pHash for a supported raster image."""
    with Image.open(path) as image:
        image.load()
        return str(imagehash.phash(image.convert("RGB")))


def hash_volume_for_similarity(
    catalog: InventoryCatalog,
    volume_id: str,
    *,
    force: bool = False,
) -> SimilaritySummary:
    """Calculate pHashes for supported raster images on one mounted volume."""
    with catalog.session() as session:
        volume = session.get(VolumeRecord, volume_id)
        if volume is None:
            raise ValueError(f"Unknown volume: {volume_id}")
        root = Path(volume.mount_path_last_seen)
        rows = session.scalars(
            select(MediaFileRecord)
            .where(MediaFileRecord.volume_id == volume_id)
            .order_by(MediaFileRecord.relative_path)
        ).all()
        candidates = [
            (row.id, row.relative_path, row.extension, row.size_bytes, row.mtime_ns)
            for row in rows
        ]

    if not root.is_dir():
        raise FileNotFoundError(f"Volume is not currently mounted: {root}")

    processed = unchanged = unsupported = changed = errors = 0
    for media_id, relative_path, extension, size, mtime_ns in candidates:
        if extension.casefold() not in SUPPORTED_EXTENSIONS:
            unsupported += 1
            continue

        path = root / relative_path
        try:
            if path.is_symlink():
                _save(catalog, media_id, None, size, mtime_ns, "error", "Symbolic links are not processed.")
                errors += 1
                continue
            before = path.stat(follow_symlinks=False)
            if not path.is_file() or before.st_size != size or before.st_mtime_ns != mtime_ns:
                _save(catalog, media_id, None, before.st_size, before.st_mtime_ns,
                      "changed_since_scan", "File differs from the last inventory scan.")
                changed += 1
                continue
            if not force:
                with catalog.session() as session:
                    previous = session.get(MediaPerceptualHashRecord, media_id)
                    if (previous is not None and previous.status == "hashed"
                            and previous.size_bytes == size and previous.mtime_ns == mtime_ns
                            and previous.phash):
                        unchanged += 1
                        continue
            value = perceptual_hash_file(path)
            after = path.stat(follow_symlinks=False)
        except (OSError, ValueError, UnidentifiedImageError) as exc:
            _save(catalog, media_id, None, size, mtime_ns, "error",
                  f"{type(exc).__name__}: {exc}")
            errors += 1
            continue

        if path.is_symlink() or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            _save(catalog, media_id, None, after.st_size, after.st_mtime_ns,
                  "changed_during_hash", "File changed while it was being processed.")
            changed += 1
            continue
        _save(catalog, media_id, value, after.st_size, after.st_mtime_ns, "hashed", None)
        processed += 1

    return SimilaritySummary(processed, unchanged, unsupported, changed, errors)


def _save(
    catalog: InventoryCatalog,
    media_id: int,
    value: str | None,
    size: int,
    mtime_ns: int,
    status: str,
    error: str | None,
) -> None:
    with catalog.session() as session, session.begin():
        record = session.get(MediaPerceptualHashRecord, media_id)
        if record is None:
            record = MediaPerceptualHashRecord(media_file_id=media_id)
            session.add(record)
        record.phash = value
        record.size_bytes = size
        record.mtime_ns = mtime_ns
        record.status = status
        record.error = error
        record.hashed_at = datetime.now(UTC)


class _BKNode:
    """A node in a BK-tree keyed by 64-bit perceptual hashes."""

    def __init__(self, value: int, item_index: int) -> None:
        self.value = value
        self.item_indices = [item_index]
        self.children: dict[int, _BKNode] = {}


class _BKTree:
    """Metric index for exact Hamming-radius queries."""

    def __init__(self) -> None:
        self.root: _BKNode | None = None

    def add(self, value: int, item_index: int) -> None:
        if self.root is None:
            self.root = _BKNode(value, item_index)
            return

        node = self.root
        while True:
            distance = (value ^ node.value).bit_count()
            if distance == 0:
                node.item_indices.append(item_index)
                return
            child = node.children.get(distance)
            if child is None:
                node.children[distance] = _BKNode(value, item_index)
                return
            node = child

    def query(self, value: int, max_distance: int) -> list[int]:
        """Return indices within the requested Hamming radius."""
        if self.root is None:
            return []

        matches: list[int] = []
        pending = [self.root]
        while pending:
            node = pending.pop()
            distance = (value ^ node.value).bit_count()
            if distance <= max_distance:
                matches.extend(node.item_indices)

            lower = distance - max_distance
            upper = distance + max_distance
            pending.extend(
                child for edge_distance, child in node.children.items()
                if lower <= edge_distance <= upper
            )
        return matches


def find_similar_images(
    catalog: InventoryCatalog,
    volume_id: str | None = None,
    *,
    max_distance: int = 6,
) -> list[SimilarImagePair]:
    """Return image pairs whose 64-bit pHashes are within the Hamming threshold.

    A BK-tree narrows comparisons to metric-neighbour candidates. The final
    Hamming distance is still calculated exactly, so the index does not change
    matching semantics or introduce approximate results.
    """
    if not 0 <= max_distance <= 64:
        raise ValueError("max_distance must be between 0 and 64")
    statement = (
        select(MediaPerceptualHashRecord, MediaFileRecord)
        .join(MediaFileRecord, MediaFileRecord.id == MediaPerceptualHashRecord.media_file_id)
        .where(MediaPerceptualHashRecord.status == "hashed",
               MediaPerceptualHashRecord.phash.is_not(None))
        .order_by(MediaFileRecord.volume_id, MediaFileRecord.relative_path)
    )
    if volume_id is not None:
        statement = statement.where(MediaFileRecord.volume_id == volume_id)

    items: list[tuple[int, str, str, int]] = []
    with catalog.session() as session:
        for hash_record, media_record in session.execute(statement):
            assert hash_record.phash is not None
            items.append((int(hash_record.phash, 16), media_record.volume_id,
                          media_record.relative_path, hash_record.size_bytes))

    tree = _BKTree()
    results: list[SimilarImagePair] = []
    for index, item in enumerate(items):
        value = item[0]
        for neighbour_index in tree.query(value, max_distance):
            neighbour = items[neighbour_index]
            distance = (value ^ neighbour[0]).bit_count()
            if distance <= max_distance:
                results.append(SimilarImagePair(
                    distance, (neighbour[1], neighbour[2]), (item[1], item[2])
                ))
        tree.add(value, index)

    return sorted(results, key=lambda pair: (pair.distance, pair.left, pair.right))
