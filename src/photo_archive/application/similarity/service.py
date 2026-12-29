"""Read-only perceptual hashing and candidate similarity grouping."""

from __future__ import annotations

import hashlib
import json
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
    SimilarityReviewRecord,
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


def _candidate_index_pairs(hashes: list[int], max_distance: int):
    """Yield candidate index pairs using multi-index hashing.

    Split each 64-bit hash into max_distance + 1 disjoint chunks. By the
    pigeonhole principle, any pair within the Hamming threshold must share
    at least one complete chunk. This avoids comparing unrelated hashes
    while preserving exact results (the final Hamming check remains below).
    """
    count = len(hashes)
    if max_distance == 64:
        for left_index in range(count):
            for right_index in range(left_index + 1, count):
                yield left_index, right_index
        return

    chunk_count = max_distance + 1
    base_width, wider_chunks = divmod(64, chunk_count)
    buckets: dict[tuple[int, int], list[int]] = {}
    chunk_specs: list[tuple[int, int]] = []
    offset = 0
    for chunk_index in range(chunk_count):
        width = base_width + (1 if chunk_index < wider_chunks else 0)
        mask = (1 << width) - 1
        chunk_specs.append((offset, mask))
        offset += width

    for item_index, value in enumerate(hashes):
        for chunk_index, (shift, mask) in enumerate(chunk_specs):
            key = (chunk_index, (value >> shift) & mask)
            buckets.setdefault(key, []).append(item_index)

    for left_index, value in enumerate(hashes):
        candidates: set[int] = set()
        for chunk_index, (shift, mask) in enumerate(chunk_specs):
            key = (chunk_index, (value >> shift) & mask)
            candidates.update(
                candidate for candidate in buckets[key] if candidate > left_index
            )
        for right_index in sorted(candidates):
            yield left_index, right_index


def find_similar_images(
    catalog: InventoryCatalog,
    volume_id: str | None = None,
    *,
    max_distance: int = 6,
) -> list[SimilarImagePair]:
    """Return image pairs whose 64-bit pHashes are within the Hamming threshold."""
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

    # Multi-index hashing narrows comparisons without losing any pair within
    # the threshold. Exact Hamming distance is still checked for every candidate.
    results: list[SimilarImagePair] = []
    hashes = [item[0] for item in items]
    for left_index, right_index in _candidate_index_pairs(hashes, max_distance):
        left, right = items[left_index], items[right_index]
        distance = (left[0] ^ right[0]).bit_count()
        if distance <= max_distance:
            results.append(SimilarImagePair(
                distance, (left[1], left[2]), (right[1], right[2])
            ))
    return sorted(results, key=lambda pair: (pair.distance, pair.left, pair.right))


SIMILARITY_REVIEW_LABELS = {"same_scene", "different_scene", "false_positive"}


def _review_pair_data(
    catalog: InventoryCatalog, pair: SimilarImagePair
) -> tuple[str, str, str]:
    """Return a stable review key and the current pHashes for a candidate pair."""
    return _review_data_for_pairs(catalog, [pair])[(pair.left, pair.right)]


def _review_data_for_pairs(
    catalog: InventoryCatalog, pairs: list[SimilarImagePair]
) -> dict[tuple[tuple[str, str], tuple[str, str]], tuple[str, str, str]]:
    """Load current hashes for all candidate files in one query."""
    file_keys = {file_key for pair in pairs for file_key in (pair.left, pair.right)}
    if not file_keys:
        return {}
    volume_ids = {key[0] for key in file_keys}
    paths = {key[1] for key in file_keys}
    with catalog.session() as session:
        rows = session.execute(
            select(MediaFileRecord.volume_id, MediaFileRecord.relative_path,
                   MediaPerceptualHashRecord.phash)
            .join(MediaPerceptualHashRecord,
                  MediaPerceptualHashRecord.media_file_id == MediaFileRecord.id)
            .where(
                MediaFileRecord.volume_id.in_(volume_ids),
                MediaFileRecord.relative_path.in_(paths),
                MediaPerceptualHashRecord.status == "hashed",
            )
        ).all()
    hashes = {(volume_id, path): value for volume_id, path, value in rows if value}
    result = {}
    for pair in pairs:
        ordered = tuple(sorted((pair.left, pair.right)))
        try:
            left_hash, right_hash = hashes[ordered[0]], hashes[ordered[1]]
        except KeyError as exc:
            raise ValueError(
                f"Current perceptual hash is unavailable for {exc.args[0][1]}"
            ) from exc
        payload = json.dumps(
            [ordered[0], ordered[1], left_hash, right_hash], ensure_ascii=False
        )
        pair_key = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        result[(pair.left, pair.right)] = (pair_key, left_hash, right_hash)
    return result


def save_similarity_review(
    catalog: InventoryCatalog, pair: SimilarImagePair, label: str
) -> None:
    """Save a human label tied to the current perceptual hashes of both files."""
    if label not in SIMILARITY_REVIEW_LABELS:
        raise ValueError(f"Unsupported similarity review label: {label}")
    pair_key, left_hash, right_hash = _review_pair_data(catalog, pair)
    ordered = sorted((pair.left, pair.right))
    with catalog.session() as session, session.begin():
        record = session.get(SimilarityReviewRecord, pair_key)
        if record is None:
            record = SimilarityReviewRecord(pair_key=pair_key)
            session.add(record)
        record.left_volume_id, record.left_path = ordered[0]
        record.right_volume_id, record.right_path = ordered[1]
        record.left_phash, record.right_phash = left_hash, right_hash
        record.label = label
        record.updated_at = datetime.now(UTC)


def get_similarity_reviews(
    catalog: InventoryCatalog, pairs: list[SimilarImagePair]
) -> dict[str, str]:
    """Return existing labels for the supplied candidates, keyed by current pair fingerprint."""
    pair_data = _review_data_for_pairs(catalog, pairs)
    keys = [values[0] for values in pair_data.values()]
    if not keys:
        return {}
    with catalog.session() as session:
        rows = session.scalars(
            select(SimilarityReviewRecord).where(SimilarityReviewRecord.pair_key.in_(keys))
        ).all()
        return {row.pair_key: row.label for row in rows}


def similarity_review_keys(
    catalog: InventoryCatalog, pairs: list[SimilarImagePair]
) -> dict[tuple[tuple[str, str], tuple[str, str]], str]:
    """Return current pair fingerprints with one catalog query."""
    return {
        pair_key: values[0]
        for pair_key, values in _review_data_for_pairs(catalog, pairs).items()
    }
