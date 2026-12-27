from pathlib import Path

import numpy as np
import pytest
import rawpy

from photo_archive.infrastructure.preview.nef import extract_nef_preview


class FakeRaw:
    def __init__(self, thumbnail):
        self.thumbnail = thumbnail

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def extract_thumb(self):
        return self.thumbnail


def test_extract_nef_preview_returns_embedded_jpeg(monkeypatch, tmp_path: Path) -> None:
    source = tmp_path / "sample.NEF"
    source.write_bytes(b"not a real NEF; rawpy is mocked")
    expected = b"embedded-jpeg-data"
    thumbnail = type(
        "Thumbnail", (), {"format": rawpy.ThumbFormat.JPEG, "data": expected}
    )()
    monkeypatch.setattr(rawpy, "imread", lambda _path: FakeRaw(thumbnail))

    assert extract_nef_preview(source) == expected
    assert source.read_bytes() == b"not a real NEF; rawpy is mocked"


def test_extract_nef_preview_encodes_bitmap_thumbnail(monkeypatch, tmp_path: Path) -> None:
    from io import BytesIO

    from PIL import Image

    source = tmp_path / "sample.nef"
    source.write_bytes(b"mocked")
    thumbnail = type(
        "Thumbnail",
        (),
        {
            "format": rawpy.ThumbFormat.BITMAP,
            "data": np.zeros((8, 12, 3), dtype=np.uint8),
        },
    )()
    monkeypatch.setattr(rawpy, "imread", lambda _path: FakeRaw(thumbnail))

    result = extract_nef_preview(source)
    with Image.open(BytesIO(result)) as preview:
        assert preview.format == "JPEG"
        assert preview.size == (12, 8)


def test_extract_nef_preview_rejects_non_nef_without_opening(monkeypatch, tmp_path: Path) -> None:
    source = tmp_path / "sample.jpg"
    source.write_bytes(b"jpeg")
    called = False

    def unexpected_read(_path):
        nonlocal called
        called = True
        raise AssertionError("rawpy must not be called for JPEG files")

    monkeypatch.setattr(rawpy, "imread", unexpected_read)
    with pytest.raises(ValueError, match="Nikon NEF"):
        extract_nef_preview(source)
    assert called is False


def test_extract_nef_preview_propagates_corrupt_file_error(monkeypatch, tmp_path: Path) -> None:
    source = tmp_path / "corrupt.NEF"
    source.write_bytes(b"corrupt")

    def fail_read(_path):
        raise OSError("simulated unreadable NEF")

    monkeypatch.setattr(rawpy, "imread", fail_read)
    with pytest.raises(OSError, match="simulated unreadable NEF"):
        extract_nef_preview(source)
