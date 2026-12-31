from pathlib import Path

import pytest

from photo_archive.infrastructure.filesystem.scanner import (
    ReadOnlyFilesystemScanner,
    RootUnavailableError,
    ScanIncompleteError,
)


def test_scans_supported_media_recursively_and_ignores_other_files(tmp_path: Path) -> None:
    (tmp_path / "2024" / "Поездка").mkdir(parents=True)
    photo = tmp_path / "2024" / "Поездка" / "NIKON_001.NEF"
    photo.write_bytes(b"nef fixture")
    (tmp_path / "notes.txt").write_text("not media", encoding="utf-8")

    found = list(ReadOnlyFilesystemScanner().scan("disk-1", tmp_path))

    assert len(found) == 1
    assert found[0].relative_path.as_posix() == "2024/Поездка/NIKON_001.NEF"
    assert found[0].format_family == "raw"
    assert found[0].size_bytes == len(b"nef fixture")


def test_excludes_catalog_directory(tmp_path: Path) -> None:
    catalog = tmp_path / ".photo-archive-manager"
    catalog.mkdir()
    (catalog / "cover.jpg").write_bytes(b"not a photo")
    (tmp_path / "real.jpg").write_bytes(b"photo")

    found = list(ReadOnlyFilesystemScanner().scan("disk-1", tmp_path))

    assert [item.filename for item in found] == ["real.jpg"]


def test_checkpoint_skips_already_processed_paths(tmp_path: Path) -> None:
    (tmp_path / "a.jpg").write_bytes(b"a")
    (tmp_path / "b.jpg").write_bytes(b"b")

    found = list(ReadOnlyFilesystemScanner().scan("disk-1", tmp_path, checkpoint="a.jpg"))

    assert [item.filename for item in found] == ["b.jpg"]


def test_scanner_does_not_modify_source_files(tmp_path: Path) -> None:
    source = tmp_path / "photo.jpg"
    source.write_bytes(b"original bytes")
    before = (source.read_bytes(), source.stat().st_mtime_ns)

    list(ReadOnlyFilesystemScanner().scan("disk-1", tmp_path))

    after = (source.read_bytes(), source.stat().st_mtime_ns)
    assert after == before


def test_missing_root_is_not_treated_as_empty(tmp_path: Path) -> None:
    with pytest.raises(RootUnavailableError):
        list(ReadOnlyFilesystemScanner().scan("disk-1", tmp_path / "not-mounted"))



def test_missing_resume_checkpoint_fails_instead_of_completing_empty_scan(tmp_path: Path) -> None:
    (tmp_path / "a.jpg").write_bytes(b"a")

    with pytest.raises(ScanIncompleteError, match="checkpoint was not found"):
        list(ReadOnlyFilesystemScanner().scan("disk-1", tmp_path, checkpoint="removed.jpg"))


def test_directory_traversal_error_fails_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    def failing_walk(*args: object, onerror=None, **kwargs: object):
        assert onerror is not None
        onerror(PermissionError("permission denied", str(tmp_path / "private")))
        yield

    monkeypatch.setattr(os, "walk", failing_walk)

    with pytest.raises(ScanIncompleteError, match="Cannot traverse directory"):
        list(ReadOnlyFilesystemScanner().scan("disk-1", tmp_path))


def test_supported_media_stat_error_fails_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    photo = tmp_path / "photo.jpg"
    photo.write_bytes(b"photo")
    original_stat = Path.stat

    def failing_stat(self: Path, *args: object, **kwargs: object):
        if self == photo:
            raise PermissionError("permission denied")
        return original_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", failing_stat)

    with pytest.raises(ScanIncompleteError, match="Cannot inspect media file"):
        list(ReadOnlyFilesystemScanner().scan("disk-1", tmp_path))


def test_ignores_macos_appledouble_sidecars(tmp_path: Path) -> None:
    (tmp_path / "IMG_1234.JPG").write_bytes(b"real photo")
    (tmp_path / "._IMG_1234.JPG").write_bytes(b"appledouble metadata")
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "._IMG_5678.NEF").write_bytes(b"appledouble metadata")

    found = list(ReadOnlyFilesystemScanner().scan("disk-1", tmp_path))

    assert [item.relative_path.as_posix() for item in found] == ["IMG_1234.JPG"]
