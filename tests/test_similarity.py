from pathlib import Path

from PIL import Image

from photo_archive.application.scan.service import run_inventory_scan
from photo_archive.application.similarity.service import (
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
    run_inventory_scan(catalog, "disk-1", root)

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
    run_inventory_scan(catalog, "disk-1", root)

    summary = hash_volume_for_similarity(catalog, "disk-1")

    assert summary.unsupported == 1
    assert summary.processed == 0
