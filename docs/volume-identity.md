# macOS volume identity detection

The dashboard can query macOS `diskutil info -plist` for a selected mounted path.
When available, `VolumeUUID` (or `APFSVolumeUUID`) is the preferred stable
catalogue identifier. The transient BSD device name (for example, `disk4s1`)
is diagnostic only and must never be used as the persistent identity.

Detection is read-only and does not mount, unmount, repair, or modify a disk.
A path must exist and be contained by the mount point reported by diskutil.
If macOS does not report a volume UUID, the user must supply or retain a
manually assigned stable identifier; the application must not silently fall
back to a mount path or device name.

This is macOS-specific. Other platforms need separate identity providers.
