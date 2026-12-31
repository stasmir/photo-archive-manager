from pathlib import Path

from PIL import Image

from photo_archive.application.scan.service import run_inventory_scan
from photo_archive.application.similarity.service import (
from photo_archive.infrastructure.filesystem.scanner import ReadOnlyFilesystemScanner

    find_similar_images,
    hash_volume_for_similarity,
    perceptual_hash_file,
)
from photo_archive.infrastructure.database.catalog import InventoryCatalog


def test_perceptual_hash_is_stable_for_same_image(tmp_path: Path) -> None:
    image_path = tmp_path / "photo.jpg"
    Image.new("RGB", (128, 96), "navy").save(image_path)
    assert perceptual_hash_file(image_path) == perceptual_hash_file(image_path)


def test_similar_image_candidates_are_review_pairs(tmp_path: Path) -> None:
    root = tmp_path / "disk"
    root.mkdir()
    Image.new("RGB", (128, 96), "navy").save(root / "one.jpg")
    Image.new("RGB", (128, 96), "navy").save(root / "two.jpg")
    Image.new("RGB", (128, 96), "yellow").save(root / "different.jpg")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "disk-1", root)

    summary = hash_volume_for_similarity(catalog, "disk-1")
    pairs = find_similar_images(catalog, "disk-1", max_distance=0)

    assert summary.processed == 3
    assert len(pairs) >= 1
    assert any({pair.left[1], pair.right[1]} == {"one.jpg", "two.jpg"} for pair in pairs)


def test_non_raster_media_is_skipped(tmp_path: Path) -> None:
    root = tmp_path / "disk"
    root.mkdir()
    (root / "camera.nef").write_bytes(b"not a raster image")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "disk-1", root)

    summary = hash_volume_for_similarity(catalog, "disk-1")

    assert summary.unsupported == 1
    assert summary.processed == 0



def test_indexed_candidate_search_matches_brute_force() -> None:
    import random

    from photo_archive.application.similarity.service import _candidate_index_pairs

    randomizer = random.Random(20261228)
    hashes = [randomizer.getrandbits(64) for _ in range(350)]
    hashes.extend([hashes[0], hashes[1] ^ 0b10101])
    for threshold in (0, 1, 4, 6, 12, 32, 63, 64):
        expected = {
            (left, right)
            for left in range(len(hashes))
            for right in range(left + 1, len(hashes))
            if (hashes[left] ^ hashes[right]).bit_count() <= threshold
        }
        actual = {
            (left, right)
            for left, right in _candidate_index_pairs(hashes, threshold)
            if (hashes[left] ^ hashes[right]).bit_count() <= threshold
        }
        assert actual == expected


def test_indexed_search_prunes_most_random_comparisons() -> None:
    import random

    from photo_archive.application.similarity.service import _candidate_index_pairs

    randomizer = random.Random(42)
    hashes = [randomizer.getrandbits(64) for _ in range(5000)]
    candidate_count = sum(1 for _ in _candidate_index_pairs(hashes, 6))
    all_pairs = len(hashes) * (len(hashes) - 1) // 2

    assert candidate_count < all_pairs // 50

def test_similarity_reviews_persist_and_follow_current_hashes(tmp_path: Path) -> None:
    from photo_archive.application.similarity.service import (
        get_similarity_reviews,
        save_similarity_review,
        similarity_review_keys,
    )

    root = tmp_path / "disk"
    root.mkdir()
    Image.new("RGB", (128, 96), "navy").save(root / "one.jpg")
    Image.new("RGB", (128, 96), "navy").save(root / "two.jpg")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "disk-1", root)
    hash_volume_for_similarity(catalog, "disk-1")
    pairs = find_similar_images(catalog, "disk-1", max_distance=0)
    pair = next(pair for pair in pairs if {pair.left[1], pair.right[1]} == {"one.jpg", "two.jpg"})

    assert get_similarity_reviews(catalog, [pair]) == {}
    save_similarity_review(catalog, pair, "same_scene")
    pair_key = similarity_review_keys(catalog, [pair])[(pair.left, pair.right)]
    assert get_similarity_reviews(catalog, [pair]) == {pair_key: "same_scene"}

    save_similarity_review(catalog, pair, "false_positive")
    assert list(get_similarity_reviews(catalog, [pair]).values()) == ["false_positive"]


def test_similarity_review_rejects_unknown_label(tmp_path: Path) -> None:
    import pytest

    from photo_archive.application.similarity.service import save_similarity_review

    root = tmp_path / "disk"
    root.mkdir()
    Image.new("RGB", (128, 96), "navy").save(root / "one.jpg")
    Image.new("RGB", (128, 96), "navy").save(root / "two.jpg")
    catalog = InventoryCatalog(tmp_path / "catalog.sqlite3")
    run_inventory_scan(catalog, ReadOnlyFilesystemScanner(), "disk-1", root)
    hash_volume_for_similarity(catalog, "disk-1")
    pair = find_similar_images(catalog, "disk-1", max_distance=0)[0]

    with pytest.raises(ValueError, match="Unsupported similarity review label"):
        save_similarity_review(catalog, pair, "duplicate")
