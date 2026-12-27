"""Read-only extraction of embedded previews from Nikon NEF files."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import rawpy
from PIL import Image


def extract_nef_preview(path: Path) -> bytes:
    """Return an embedded NEF thumbnail as JPEG bytes.

    No preview is written beside the source file. Bitmap thumbnails are encoded
    in memory; JPEG thumbnails are returned unchanged.
    """
    if path.suffix.casefold() != ".nef":
        raise ValueError("Preview extraction currently supports Nikon NEF files only.")
    with rawpy.imread(str(path)) as raw:
        thumbnail = raw.extract_thumb()
    if thumbnail.format == rawpy.ThumbFormat.JPEG:
        return thumbnail.data
    image = Image.fromarray(thumbnail.data)
    output = BytesIO()
    image.save(output, format="JPEG", quality=90)
    return output.getvalue()
