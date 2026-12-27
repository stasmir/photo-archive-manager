"""Read stable macOS volume identity without modifying the mounted volume."""

from __future__ import annotations

import plistlib
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class VolumeIdentityError(RuntimeError):
    """Raised when macOS cannot identify the requested mounted volume."""


@dataclass(frozen=True, slots=True)
class DetectedVolume:
    """Identity and mount details reported by macOS diskutil."""

    volume_uuid: str | None
    volume_name: str
    mount_point: Path
    device_identifier: str | None


def detect_macos_volume(path: Path) -> DetectedVolume:
    """Resolve a mounted path to its APFS/HFS volume UUID using diskutil.

    The UUID is the preferred persistent catalog identifier. Device identifiers
    such as disk4s1 are returned for diagnostics only; they are not stable IDs.
    """
    requested_path = path.expanduser()
    if not requested_path.exists() or not requested_path.is_dir():
        raise VolumeIdentityError(f"Mounted volume path is unavailable: {requested_path}")

    try:
        result = subprocess.run(
            ["diskutil", "info", "-plist", str(requested_path)],
            check=True,
            capture_output=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise VolumeIdentityError(f"Unable to query diskutil: {exc}") from exc

    try:
        info: dict[str, Any] = plistlib.loads(result.stdout)
    except (plistlib.InvalidFileException, ValueError) as exc:
        raise VolumeIdentityError("diskutil returned invalid plist data") from exc

    mount_value = info.get("MountPoint")
    if not isinstance(mount_value, str) or not mount_value:
        raise VolumeIdentityError("The selected path is not a mounted volume")
    mount_point = Path(mount_value).expanduser()
    try:
        requested_resolved = requested_path.resolve(strict=True)
        mount_resolved = mount_point.resolve(strict=True)
        requested_resolved.relative_to(mount_resolved)
    except (OSError, ValueError) as exc:
        raise VolumeIdentityError(
            "diskutil volume mount point does not contain the selected path"
        ) from exc

    uuid_value = info.get("VolumeUUID") or info.get("APFSVolumeUUID")
    device_value = info.get("DeviceIdentifier")
    name_value = info.get("VolumeName") or mount_point.name

    return DetectedVolume(
        volume_uuid=uuid_value.strip() if isinstance(uuid_value, str) and uuid_value.strip() else None,
        volume_name=name_value.strip() if isinstance(name_value, str) else mount_point.name,
        mount_point=mount_point,
        device_identifier=device_value if isinstance(device_value, str) else None,
    )
