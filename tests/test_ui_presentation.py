from pathlib import Path

import pytest

from photo_archive.ui.presentation import default_catalog_path, inventory_csv, validate_scan_root


def test_default_catalog_path_is_in_user_application_data(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert default_catalog_path() == tmp_path / "Library" / "Application Support" / "Photo Archive Manager" / "catalog.sqlite3"


def test_validate_scan_root_accepts_existing_directory(tmp_path: Path) -> None:
    assert validate_scan_root(str(tmp_path)) == tmp_path.resolve()


def test_validate_scan_root_rejects_missing_path(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        validate_scan_root(str(tmp_path / "offline-disk"))


def test_validate_scan_root_rejects_symlink(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "link"
    link.symlink_to(target, target_is_directory=True)
    with pytest.raises(ValueError, match="symbolic link"):
        validate_scan_root(str(link))


def test_inventory_csv_is_utf8_and_contains_headers() -> None:
    payload = inventory_csv([{"volume_id": "disk-1", "relative_path": "旅行/DSC.NEF", "size_bytes": 12}])
    assert payload.startswith(bytes.fromhex("efbbbf"))
    assert "旅行/DSC.NEF" in payload.decode("utf-8-sig")
