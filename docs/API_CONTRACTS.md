# API Contracts

Initial internal Python contracts. Refine with tests before implementation. Breaking changes require coordinated updates.

## Shared domain types
```python
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal, Protocol

MediaKind = Literal["image", "video", "other"]

@dataclass(frozen=True)
class VolumeRef:
    volume_id: str
    mount_path: Path
    display_name: str

@dataclass(frozen=True)
class FileCandidate:
    volume_id: str
    relative_path: Path
    absolute_path: Path
    size_bytes: int
    mtime_ns: int

@dataclass(frozen=True)
class HashResult:
    algorithm: Literal["sha256"]
    digest: str
    bytes_read: int

@dataclass(frozen=True)
class CaptureMetadata:
    capture_datetime: datetime | None
    camera_make: str | None
    camera_model: str | None
    width: int | None
    height: int | None
    orientation: int | None
    raw_fields: dict[str, object]
```

## Scanner

The implemented inventory scan use case accepts application-owned `ScanCatalog`
and `VolumeScanner` ports. The UI composition root supplies the SQLAlchemy-backed
catalog and read-only filesystem scanner adapters; the application service does not
import either infrastructure implementation.

```python
def run_inventory_scan(
    catalog: ScanCatalog,
    scanner: VolumeScanner,
    volume_id: str,
    root: Path,
    *,
    volume_name: str = "",
) -> str: ...
```

```python
class VolumeScanner(Protocol):
    def scan(self, volume: VolumeRef, root: Path, *, resume: bool = True):
        ...
```
Yields discovered `FileCandidate` records. Must never mutate source files. Checkpoint persistence is owned by application services/repositories.

## Metadata adapter
```python
class MetadataExtractor(Protocol):
    def supports(self, path: Path) -> bool: ...
    def extract(self, path: Path) -> CaptureMetadata: ...
```
ExifTool is the default metadata adapter. Per-file failures are explicit.

## Hash service
```python
class FileHasher(Protocol):
    def sha256(self, path: Path, *, chunk_size: int = 8 * 1024 * 1024) -> HashResult: ...
```
Streaming only.

## Preview adapter
```python
@dataclass(frozen=True)
class PreviewResult:
    cache_path: Path
    width: int
    height: int
    source: Literal["embedded", "decoded", "external"]
    decoder_name: str

class PreviewProvider(Protocol):
    def supports(self, path: Path) -> bool: ...
    def create_preview(self, path: Path, cache_dir: Path) -> PreviewResult: ...
```

## Similarity
```python
@dataclass(frozen=True)
class SimilarityResult:
    left_id: int
    right_id: int
    algorithm: str
    distance: int
    threshold: int
    is_candidate: bool

class ImageSimilarity(Protocol):
    def compare(self, left_preview: Path, right_preview: Path) -> SimilarityResult: ...
```
A candidate is not a confirmed duplicate.

## Migration
```python
@dataclass(frozen=True)
class MigrationPlanItem:
    media_file_id: int
    source_path: Path
    destination_path: Path
    expected_size: int

class MigrationService(Protocol):
    def create_plan(self, media_file_ids: list[int], destination_root: Path): ...
    def execute_copy(self, plan_id: int): ...
    def verify(self, plan_id: int): ...
    def approve(self, plan_id: int, *, confirmation: str): ...
```
Approval accepts the verified copy only. It must not delete or alter source.

## Repository ports
VolumeRepository, MediaRepository, ScanJobRepository, DuplicateRepository, MigrationRepository, OperationLogRepository.

## Contract rules
- Public functions typed and documented.
- Normalize I/O errors at adapter boundaries.
- Long-running operations expose progress and cancellation.
- No module imports Streamlit except `ui`.
- UI does not issue raw SQL or traverse media roots.

## Implemented capture metadata adapter (Phase 2)

```python
@dataclass(frozen=True, slots=True)
class CaptureMetadata:
    status: str  # found, not_found, invalid_date, error
    capture_datetime: str | None = None
    source_tag: str | None = None
    error: str | None = None

def extract_capture_metadata(path: Path) -> CaptureMetadata: ...
def extract_volume_metadata(catalog: InventoryCatalog, volume_id: str) -> int: ...
```

The adapter reads embedded EXIF/TIFF tags in this order: `EXIF DateTimeOriginal`, `EXIF DateTimeDigitized`, then `Image DateTime`. It does not use filesystem mtime as a capture-date fallback. Per-file failures are stored as metadata status/error records. The source file is opened read-only.

## RAW/JPEG relationships and NEF preview (Phase 5)

```python
@dataclass(frozen=True, slots=True)
class RawJpegPair:
    raw_volume_id: str
    raw_path: str
    jpeg_volume_id: str
    jpeg_path: str
    capture_datetime: str

def find_raw_jpeg_pairs(
    catalog: InventoryCatalog, volume_id: str | None = None
) -> list[RawJpegPair]: ...

def extract_nef_preview(path: Path) -> bytes: ...
```

RAW/JPEG candidates require the same registered volume, directory, case-insensitive filename stem, and identical successfully extracted embedded capture timestamps. Filename-only matches and ambiguous one-to-many matches are excluded. The relationship does not imply byte duplication or select a keeper. NEF previews are returned as in-memory JPEG bytes from the embedded thumbnail; no source-adjacent preview cache is created.
