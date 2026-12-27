from __future__ import annotations

import plistlib
import subprocess
from pathlib import Path

import pytest

from photo_archive.infrastructure.filesystem.volume_identity import (
    VolumeIdentityError,
    detect_macos_volume,
)


def test_detects_volume_uuid_and_mount_point(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mount = tmp_path / "Photo Disk"
    mount.mkdir()
    payload = plistlib.dumps({
        "VolumeUUID": "1234-ABCD",
        "VolumeName": "Photo Disk",
        "MountPoint": str(mount),
        "DeviceIdentifier": "disk4s1",
    })

    def fake_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(args, 0, payload, b"")

    monkeypatch.setattr(subprocess, "run", fake_run)

    detected = detect_macos_volume(mount)

    assert detected.volume_uuid == "1234-ABCD"
    assert detected.volume_name == "Photo Disk"
    assert detected.mount_point == mount
    assert detected.device_identifier == "disk4s1"


def test_does_not_use_device_identifier_as_stable_uuid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mount = tmp_path / "Disk"
    mount.mkdir()
    payload = plistlib.dumps({
        "VolumeName": "Disk",
        "MountPoint": str(mount),
        "DeviceIdentifier": "disk8s2",
    })

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args, 0, payload, b""),
    )

    detected = detect_macos_volume(mount)

    assert detected.volume_uuid is None
    assert detected.device_identifier == "disk8s2"


def test_rejects_unavailable_path(tmp_path: Path) -> None:
    with pytest.raises(VolumeIdentityError, match="unavailable"):
        detect_macos_volume(tmp_path / "offline")


def test_rejects_mount_point_outside_selected_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    selected = tmp_path / "selected"
    selected.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    payload = plistlib.dumps({
        "VolumeUUID": "1234",
        "MountPoint": str(other),
    })
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args, 0, payload, b""),
    )

    with pytest.raises(VolumeIdentityError, match="does not contain"):
        detect_macos_volume(selected)


def test_reports_diskutil_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mount = tmp_path / "Disk"
    mount.mkdir()

    def fail(*args: object, **kwargs: object) -> None:
        raise subprocess.CalledProcessError(1, "diskutil")

    monkeypatch.setattr(subprocess, "run", fail)

    with pytest.raises(VolumeIdentityError, match="diskutil"):
        detect_macos_volume(mount)
