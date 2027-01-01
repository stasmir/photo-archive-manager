"""Run with: streamlit run src/photo_archive/ui/app.py --server.address 127.0.0.1"""

# ruff: noqa: I001

from __future__ import annotations

import csv
import io
from datetime import date
from pathlib import Path

import streamlit as st
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from photo_archive.application.backup.verification import verify_volume
from photo_archive.application.backup.registry import register_backup_set, verify_backup_set
from photo_archive.application.health.archive import build_archive_health_report
from photo_archive.application.duplicates.service import find_exact_duplicates, hash_volume
from photo_archive.application.migration.service import execute_migration, plan_migration
from photo_archive.application.metadata.service import (
    MediaMetadataRecord,
    extract_volume_metadata,
)
from photo_archive.application.scan.service import run_inventory_scan
from photo_archive.infrastructure.filesystem.scanner import ReadOnlyFilesystemScanner
from photo_archive.application.timestamp_correction.service import corrected_timestamps_for_volume
from photo_archive.application.raw_jpeg.service import find_raw_jpeg_pairs
from photo_archive.application.similarity.service import (
    find_similar_images,
    get_similarity_reviews,
    hash_volume_for_similarity,
    save_similarity_review,
    similarity_review_keys,
)
from photo_archive.infrastructure.filesystem.volume_identity import (
    VolumeIdentityError,
    detect_macos_volume,
)
from photo_archive.infrastructure.database.backup import backup_catalog, check_catalog_integrity
from photo_archive.infrastructure.database.catalog import (
    InventoryCatalog,
    MediaFileRecord,
    MigrationJobRecord,
    BackupSetRecord,
    BackupFileVerificationRecord,
    ScanJobRecord,
    VolumeRecord,
)
from photo_archive.ui.presentation import default_catalog_path, inventory_csv, validate_scan_root


st.set_page_config(page_title="Photo Archive Manager", page_icon="📷", layout="wide")
st.title("Photo Archive Manager")
st.caption("Local inventory · read-only source scanning · no cloud uploads")

with st.sidebar:
    st.header("Catalog")
    catalog_path_text = st.text_input("Catalog database", value=str(default_catalog_path()))
    st.caption("Choose a catalog location outside source folders. The default is your macOS application-data folder.")

try:
    catalog = InventoryCatalog(Path(catalog_path_text).expanduser())
except (OSError, ValueError, SQLAlchemyError) as exc:
    st.error(f"Cannot open catalog: {type(exc).__name__}: {exc}")
    st.stop()

st.subheader("Scan a connected volume")
st.info("Connect a disk first, then enter its mounted path. A disconnected disk is offline — it is never treated as empty.")
root_text = st.text_input(
    "Mounted volume or folder path",
    placeholder="/Volumes/My Photo Disk",
    key="scan_root_path",
)
if st.button("Detect macOS volume identity"):
    try:
        detected = detect_macos_volume(Path(root_text))
        if detected.volume_uuid:
            st.session_state["scan_volume_id"] = detected.volume_uuid
        else:
            st.warning(
                "macOS did not report a volume UUID. Enter or retain a manually assigned "
                "stable identifier; the device name is not stable."
            )
        st.session_state["scan_volume_name"] = detected.volume_name
        st.success(
            f"Detected {detected.volume_name} at {detected.mount_point}"
            + (f" · UUID: {detected.volume_uuid}" if detected.volume_uuid else "")
        )
    except VolumeIdentityError as exc:
        st.error(str(exc))

with st.form("scan_form"):
    volume_id = st.text_input(
        "Stable volume identifier",
        placeholder="e.g. photo-disk-01",
        key="scan_volume_id",
        help="The detected macOS volume UUID is preferred. Otherwise use a manually assigned ID.",
    )
    volume_name = st.text_input(
        "Display name (optional)",
        placeholder="Nikon archive disk",
        key="scan_volume_name",
    )
    scan_submitted = st.form_submit_button("Start read-only scan", type="primary")

if scan_submitted:
    try:
        if not volume_id.strip():
            raise ValueError("Enter a stable volume identifier so rescans update the same catalog record.")
        scan_root = validate_scan_root(root_text)
        with st.spinner("Scanning selected volume…"):
            job_id = run_inventory_scan(
                catalog, ReadOnlyFilesystemScanner(), volume_id.strip(), scan_root,
                volume_name=volume_name.strip(),
            )
        st.success(f"Scan completed. Job ID: {job_id}")
    except (OSError, ValueError, SQLAlchemyError) as exc:
        st.error(f"Scan did not complete: {type(exc).__name__}: {exc}")

with catalog.session() as session:
    volumes = session.scalars(select(VolumeRecord).order_by(VolumeRecord.volume_name, VolumeRecord.id)).all()
    total_files = session.scalar(select(func.count(MediaFileRecord.id))) or 0
    total_bytes = session.scalar(select(func.coalesce(func.sum(MediaFileRecord.size_bytes), 0))) or 0

metric1, metric2, metric3 = st.columns(3)
metric1.metric("Registered volumes", len(volumes))
metric2.metric("Catalogued media files", f"{total_files:,}")
metric3.metric("Catalogued size", f"{total_bytes / (1024 ** 3):,.1f} GB")

st.subheader("Archive health")
health = build_archive_health_report(catalog)
health_columns = st.columns(5)
health_columns[0].metric("Offline volumes", health.offline_volumes)
health_columns[1].metric("Missing files", f"{health.missing_files:,}")
health_columns[2].metric("Files without trusted hash", f"{health.files_without_hash:,}")
health_columns[3].metric("Hash errors", f"{health.hash_errors:,}")
health_columns[4].metric("Failed scans", f"{health.failed_scans:,}")
online_capacity = [volume for volume in health.volumes if volume.mounted and volume.filesystem_free_bytes is not None]
capacity_columns = st.columns(2)
capacity_columns[0].metric("Mounted volumes with capacity data", len(online_capacity))
capacity_columns[1].metric(
    "Mounted volumes below 10% free",
    sum(
        volume.filesystem_used_percent is not None
        and volume.filesystem_used_percent >= 90
        for volume in online_capacity
    ),
)
if health.volumes:
    st.dataframe(
        [
            {
                "volume": volume.name,
                "volume_id": volume.volume_id,
                "availability": "Online" if volume.mounted else "Offline",
                "files": volume.file_count,
                "present": volume.present_count,
                "missing": volume.missing_count,
                "catalogued_size_gb": round(volume.total_bytes / (1024 ** 3), 2),
                "filesystem_total_gb": (
                    round(volume.filesystem_total_bytes / (1024 ** 3), 2)
                    if volume.filesystem_total_bytes is not None
                    else None
                ),
                "filesystem_free_gb": (
                    round(volume.filesystem_free_bytes / (1024 ** 3), 2)
                    if volume.filesystem_free_bytes is not None
                    else None
                ),
                "filesystem_used_percent": volume.filesystem_used_percent,
                "hashed": volume.hashed_count,
                "without_trusted_hash": volume.hash_missing_count,
                "hash_errors": volume.hash_error_count,
                "failed_scans": volume.failed_scan_count,
                "latest_scan": volume.latest_scan_status or "Not scanned",
            }
            for volume in health.volumes
        ],
        use_container_width=True,
        hide_index=True,
    )
st.caption(
    "Health is derived from the catalogue and last-known mount paths. "
    "Offline disks retain their inventory counts. Capacity is for the filesystem containing the last-known mount path and is shown only while mounted; it is not a per-folder quota. This report does not scan or modify media."
)

st.subheader("Catalog backup")
st.caption("Create a consistent SQLite backup. Choose a destination on a different physical disk where possible.")
backup_destination_text = st.text_input(
    "Backup file destination",
    placeholder="/Volumes/BackupDrive/photo-archive-catalog.sqlite3",
    key="catalog_backup_destination",
)
if st.button("Create catalog backup"):
    try:
        if not backup_destination_text.strip():
            raise ValueError("Enter a backup destination path.")
        backup_destination = Path(backup_destination_text).expanduser()
        if backup_destination.exists():
            raise FileExistsError(
                f"Destination already exists; choose a new filename to avoid replacing a backup: {backup_destination}"
            )
        with st.spinner("Creating and checking catalog backup…"):
            backup_result = backup_catalog(catalog, backup_destination)
        st.success(
            f"Backup created: {backup_result.path} · {backup_result.size_bytes:,} bytes · "
            f"SHA-256: {backup_result.sha256}"
        )
        st.caption(f"SQLite integrity check: {check_catalog_integrity(backup_result.path)}")
    except (OSError, ValueError, SQLAlchemyError) as exc:
        st.error(f"Catalog backup did not complete: {type(exc).__name__}: {exc}")

if volumes:
    st.subheader("Volumes")
    options = {
        f"{volume.volume_name or volume.id} — {volume.status} — {volume.mount_path_last_seen}": volume.id
        for volume in volumes
    }
    selected_label = st.selectbox("Choose a volume to inspect", list(options))
    selected_id = options[selected_label]

    st.subheader("Media backup registry")
    st.caption(
        "Register a directory mirror with the same relative folder structure as the source. "
        "Registration does not copy files; verification reads the backup and compares it "
        "with existing catalogue SHA-256 baselines."
    )
    backup_root_text = st.text_input(
        "Backup directory for selected source volume",
        placeholder="/Volumes/BackupDrive/PhotoArchive",
        key=f"media_backup_root_{selected_id}",
    )
    backup_name = st.text_input(
        "Backup name (optional)",
        key=f"media_backup_name_{selected_id}",
    )
    if st.button("Register backup directory", key=f"register_media_backup_{selected_id}"):
        try:
            if not backup_root_text.strip():
                raise ValueError("Enter an existing backup directory.")
            registered = register_backup_set(
                catalog,
                selected_id,
                Path(backup_root_text).expanduser(),
                name=backup_name,
            )
            st.success(f"Backup directory registered: {registered.name}")
        except (OSError, ValueError, SQLAlchemyError) as exc:
            st.error(f"Backup directory could not be registered: {type(exc).__name__}: {exc}")

    with catalog.session() as session:
        backup_sets = session.scalars(
            select(BackupSetRecord)
            .where(BackupSetRecord.source_volume_id == selected_id)
            .order_by(BackupSetRecord.created_at.desc())
        ).all()
    if backup_sets:
        for backup_set in backup_sets:
            st.markdown(f"**{backup_set.name}** · {backup_set.backup_root}")
            st.caption(
                f"Status: {backup_set.status} · Last verified: "
                f"{backup_set.last_verified_at or 'Never'}"
            )
            if st.button(
                "Verify backup against SHA-256",
                key=f"verify_media_backup_{backup_set.id}",
            ):
                try:
                    with st.spinner("Reading backup files and comparing SHA-256…"):
                        result = verify_backup_set(catalog, backup_set.id)
                    st.success(
                        f"Verification: {result.verified:,} verified · "
                        f"{result.missing:,} missing · {result.mismatched:,} mismatched · "
                        f"{result.missing_baseline:,} without source baseline · "
                        f"{result.errors:,} errors."
                    )
                except (OSError, ValueError, SQLAlchemyError) as exc:
                    st.error(f"Backup verification failed: {type(exc).__name__}: {exc}")
            with catalog.session() as session:
                verification_rows = session.scalars(
                    select(BackupFileVerificationRecord)
                    .where(BackupFileVerificationRecord.backup_set_id == backup_set.id)
                    .order_by(BackupFileVerificationRecord.relative_path)
                ).all()
            if verification_rows:
                with st.expander("Latest per-file backup verification"):
                    st.dataframe(
                        [
                            {
                                "relative_path": row.relative_path,
                                "status": row.status,
                                "expected_sha256": row.expected_sha256 or "",
                                "observed_sha256": row.observed_sha256 or "",
                                "detail": row.detail or "",
                                "checked_at": row.checked_at,
                            }
                            for row in verification_rows
                        ],
                        use_container_width=True,
                        hide_index=True,
                    )
    else:
        st.caption("No media backup directory is registered for this source volume.")

    with catalog.session() as session:
        jobs = session.scalars(
            select(ScanJobRecord)
            .where(ScanJobRecord.volume_id == selected_id)
            .order_by(ScanJobRecord.updated_at.desc())
        ).all()
        records = session.scalars(
            select(MediaFileRecord)
            .where(MediaFileRecord.volume_id == selected_id)
            .order_by(MediaFileRecord.relative_path)
        ).all()

    if jobs:
        latest = jobs[0]
        st.caption(f"Latest scan: {latest.status} · {latest.files_processed:,} files processed · {latest.updated_at}")

    effective_timestamps = corrected_timestamps_for_volume(catalog, selected_id)
    search = st.text_input("Filter by path or filename")
    dated_values = [
        (record, effective_timestamps.get(record.id, (None, None)))
        for record in records
        if effective_timestamps.get(record.id, (None, None))[1]
    ]
    available_dates = [
        date.fromisoformat(values[1][:10])
        for _, values in dated_values
    ]
    filter_by_capture_date = st.checkbox(
        "Filter by capture date",
        value=False,
        key=f"filter_by_capture_date_{selected_id}",
        help="When disabled, files without a capture date remain visible.",
    )
    date_range = None
    if filter_by_capture_date:
        if available_dates:
            date_range = st.date_input(
                "Capture date range (uses corrected timestamps)",
                value=(min(available_dates), max(available_dates)),
                min_value=min(available_dates),
                max_value=max(available_dates),
                key=f"capture_date_range_{selected_id}",
            )
        else:
            st.info("No capture dates are available for this volume.")
    visible = []
    for record in records:
        _, effective_timestamp = effective_timestamps.get(record.id, (None, None))
        if search and search.casefold() not in record.relative_path.casefold():
            continue
        if filter_by_capture_date and date_range and len(date_range) == 2:
            if not effective_timestamp:
                continue
            capture_date = date.fromisoformat(effective_timestamp[:10])
            if not date_range[0] <= capture_date <= date_range[1]:
                continue
        visible.append(
            {
                "relative_path": record.relative_path,
                "filename": record.filename,
                "capture_datetime": effective_timestamp or "",
                "format": record.format_family,
                "kind": record.media_kind,
                "size_mb": round(record.size_bytes / (1024 ** 2), 2),
            }
        )
    st.write(f"Showing {len(visible):,} catalogued files")
    st.dataframe(visible, use_container_width=True, hide_index=True)
    if dated_values:
        daily_counts = {}
        for _, (_, effective_timestamp) in dated_values:
            day = effective_timestamp[:10]
            daily_counts[day] = daily_counts.get(day, 0) + 1
        st.caption("Photos grouped by corrected capture date")
        st.dataframe(
            [{"capture_date": day, "files": count} for day, count in sorted(daily_counts.items())],
            use_container_width=True,
            hide_index=True,
        )
    st.subheader("Safe migration")
    st.caption("Build a dry-run plan first. Execution requires separate approval. Source files are never deleted or modified.")
    migration_destination = st.text_input(
        "Destination folder on a separate backup drive",
        placeholder="/Volumes/BackupDrive/PhotoArchive",
        key=f"migration_destination_{selected_id}",
    )
    if st.button("Build migration dry-run", key=f"migration_plan_{selected_id}"):
        try:
            if not migration_destination.strip():
                raise ValueError("Enter a destination folder.")
            with st.spinner("Checking source files, SHA-256 baselines, destination and capacity…"):
                st.session_state["migration_plan"] = plan_migration(catalog, selected_id, Path(migration_destination).expanduser())
            st.session_state["migration_plan_volume"] = selected_id
            st.success("Dry-run plan created. Review every item before approving execution.")
        except (OSError, ValueError, SQLAlchemyError) as exc:
            st.error(f"Migration planning failed: {type(exc).__name__}: {exc}")

    migration_plan = st.session_state.get("migration_plan")
    if migration_plan is not None and st.session_state.get("migration_plan_volume") == selected_id:
        st.write(f"Plan {migration_plan.job_id} · {migration_plan.total_bytes:,} bytes to copy · {migration_plan.available_bytes:,} bytes available")
        st.dataframe(
            [{"path": item.relative_path, "size_bytes": item.size_bytes, "status": item.status, "detail": item.detail} for item in migration_plan.items],
            use_container_width=True, hide_index=True,
        )
        if migration_plan.ready:
            st.success("Plan is ready. Already-verified destination files will be skipped.")
            approve_migration = st.checkbox("I reviewed this plan and approve copying the listed files.", key=f"approve_migration_{migration_plan.job_id}")
            if st.button("Execute approved migration", type="primary", disabled=not approve_migration, key=f"execute_migration_{migration_plan.job_id}"):
                try:
                    with st.spinner("Copying and verifying files…"):
                        result = execute_migration(migration_plan, approved=True, catalog=catalog)
                    if result.error:
                        st.error(f"Migration stopped at {result.failed_path}: {result.error}. Rebuild the plan to resume safely.")
                    else:
                        st.success(f"Migration completed. {len(result.copied):,} new files copied and verified; previously verified files were skipped.")
                    st.session_state.pop("migration_plan", None)
                except (OSError, ValueError, PermissionError, SQLAlchemyError) as exc:
                    st.error(f"Migration did not complete: {type(exc).__name__}: {exc}")
        else:
            st.warning("This plan is not ready. Resolve every flagged item and build a new plan.")

        with catalog.session() as session:
            history = session.scalars(
                select(MigrationJobRecord).where(MigrationJobRecord.volume_id == selected_id).order_by(MigrationJobRecord.updated_at.desc()).limit(5)
            ).all()
        if history:
            st.caption("Recent migration history")
            st.dataframe(
                [{"job_id": job.id, "status": job.status, "destination": job.destination_root, "updated_at": job.updated_at, "error": job.error_summary or ""} for job in history],
                use_container_width=True, hide_index=True,
            )

    st.subheader("Visually similar images")
    st.caption("Candidate pairs only. Review the original files before drawing conclusions.")
    similarity_threshold = st.slider(
        "Maximum pHash distance (lower means more similar)",
        min_value=0, max_value=20, value=6,
        help="A 64-bit perceptual hash is compared by Hamming distance.",
    )
    if st.button("Calculate perceptual hashes for this volume"):
        try:
            with st.spinner("Analysing raster images in read-only mode…"):
                summary = hash_volume_for_similarity(catalog, selected_id)
            st.success(
                f"Similarity analysis finished: {summary.processed:,} hashed, "
                f"{summary.unchanged:,} already current, {summary.unsupported:,} unsupported, "
                f"{summary.changed:,} changed, {summary.errors:,} errors."
            )
        except (OSError, ValueError, SQLAlchemyError) as exc:
            st.error(f"Similarity analysis did not complete: {type(exc).__name__}: {exc}")

    similar_pairs = find_similar_images(
        catalog, selected_id, max_distance=similarity_threshold
    )
    if similar_pairs:
        st.write(f"Found {len(similar_pairs):,} candidate pairs.")
        band_names = [
            (0, 2, "Very close (0–2)"),
            (3, 6, "Close (3–6)"),
            (7, 10, "Moderate (7–10)"),
            (11, 64, "Distant (11+)"),
        ]
        for lower, upper, band_name in band_names:
            band = [pair for pair in similar_pairs if lower <= pair.distance <= upper]
            if not band:
                continue
            with st.expander(f"{band_name} · {len(band):,} pairs", expanded=lower == 0):
                pair_keys = similarity_review_keys(catalog, band)
                review_map = get_similarity_reviews(catalog, band)
                for pair in band:
                    pair_key = pair_keys[(pair.left, pair.right)]
                    left_path, right_path = pair.left[1], pair.right[1]
                    st.markdown(f"**Distance {pair.distance}**")
                    st.caption(f"{left_path}  ↔  {right_path}")
                    current = review_map.get(pair_key, "unreviewed")
                    options = ["unreviewed", "same_scene", "different_scene", "false_positive"]
                    selected_label = st.selectbox(
                        "Review label",
                        options,
                        index=options.index(current),
                        key=f"similarity_review_{pair_key}",
                    )
                    if st.button(
                        "Save review",
                        key=f"save_similarity_review_{pair_key}",
                        disabled=selected_label == "unreviewed",
                    ):
                        try:
                            save_similarity_review(catalog, pair, selected_label)
                            st.success("Review saved.")
                        except (OSError, ValueError, SQLAlchemyError) as exc:
                            st.error(f"Review could not be saved: {type(exc).__name__}: {exc}")
                    st.divider()

        export_rows = []
        pair_keys = similarity_review_keys(catalog, similar_pairs)
        review_map = get_similarity_reviews(catalog, similar_pairs)
        for pair in similar_pairs:
            pair_key = pair_keys[(pair.left, pair.right)]
            export_rows.append(
                {
                    "distance": pair.distance,
                    "left_volume": pair.left[0],
                    "left_path": pair.left[1],
                    "right_volume": pair.right[0],
                    "right_path": pair.right[1],
                    "review_label": review_map.get(pair_key, "unreviewed"),
                }
            )
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=list(export_rows[0]))
        writer.writeheader()
        writer.writerows(export_rows)
        st.download_button(
            "Export similarity candidates and reviews (CSV)",
            data=output.getvalue().encode("utf-8-sig"),
            file_name=f"similarity-reviews-{selected_id}.csv",
            mime="text/csv",
        )
    else:
        st.caption("No similar-image candidates recorded at this threshold.")

    st.subheader("Media integrity verification")
    st.caption("Re-hashes files against an existing SHA-256 baseline. This is read-only and does not update the catalog.")
    if st.button("Verify media files against stored hashes"):
        try:
            with st.spinner("Verifying media files…"):
                verification = verify_volume(catalog, selected_id)
            st.success(
                f"Verification finished: {verification.verified:,} verified, "
                f"{verification.checked:,} checked, {len(verification.issues):,} issues."
            )
            if verification.issues:
                st.dataframe(
                    [
                        {"relative_path": issue.relative_path, "status": issue.status, "detail": issue.detail}
                        for issue in verification.issues
                    ],
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.caption("No verification issues were found.")
        except (OSError, ValueError, SQLAlchemyError) as exc:
            st.error(f"Media verification did not complete: {type(exc).__name__}: {exc}")

    st.subheader("Exact duplicates")
    if st.button("Calculate SHA-256 hashes for this volume"):
        try:
            with st.spinner("Hashing media files in read-only mode…"):
                summary = hash_volume(catalog, selected_id)
            st.success(
                f"Hashing finished: {summary.processed:,} hashed, "
                f"{summary.unchanged:,} already current, {summary.changed:,} changed, "
                f"{summary.errors:,} errors."
            )
        except (OSError, ValueError, SQLAlchemyError) as exc:
            st.error(f"Hashing did not complete: {type(exc).__name__}: {exc}")

    duplicate_groups = find_exact_duplicates(catalog, selected_id)
    if duplicate_groups:
        st.write(f"Found {len(duplicate_groups):,} exact-duplicate groups.")
        for index, group in enumerate(duplicate_groups, start=1):
            st.markdown(f"**Group {index}** · {group.size_bytes:,} bytes · SHA-256")
            st.code(group.sha256)
            st.dataframe(
                [{"volume_id": volume, "relative_path": path} for volume, path in group.files],
                use_container_width=True,
                hide_index=True,
            )
    else:
        st.caption("No exact-duplicate groups are currently recorded. Run SHA-256 hashing to check this volume.")

    if st.button("Extract capture metadata for this volume"):
        try:
            with st.spinner("Reading embedded photo metadata…"):
                count = extract_volume_metadata(catalog, selected_id)
            st.success(f"Metadata extraction completed for {count:,} image files.")
        except (OSError, ValueError, SQLAlchemyError) as exc:
            st.error(f"Metadata extraction did not complete: {type(exc).__name__}: {exc}")

    with catalog.session() as session:
        metadata_rows = session.execute(
            select(MediaFileRecord.relative_path, MediaMetadataRecord.status,
                   MediaMetadataRecord.capture_datetime, MediaMetadataRecord.source_tag)
            .join(MediaMetadataRecord, MediaMetadataRecord.media_file_id == MediaFileRecord.id)
            .where(MediaFileRecord.volume_id == selected_id)
            .order_by(MediaFileRecord.relative_path)
        ).all()
    if metadata_rows:
        st.subheader("Capture metadata")
        original_by_path = {
            record.relative_path: effective_timestamps.get(record.id, (None, None))[0]
            for record in records
        }
        effective_by_path = {
            record.relative_path: effective_timestamps.get(record.id, (None, None))[1]
            for record in records
        }
        st.dataframe(
            [
                {
                    "relative_path": row.relative_path,
                    "status": row.status,
                    "capture_datetime": effective_by_path.get(row.relative_path) or "",
                    "original_capture_datetime": original_by_path.get(row.relative_path) or "",
                    "source_tag": row.source_tag or "",
                }
                for row in metadata_rows
            ], use_container_width=True, hide_index=True,
        )

    st.subheader("RAW/JPEG companion pairs")
    st.caption(
        "Review-only matches require the same volume, directory, filename stem and "
        "successfully extracted capture timestamp. Unmatched files are not guessed."
    )
    raw_jpeg_pairs = find_raw_jpeg_pairs(catalog, selected_id)
    paired_raw_paths = {pair.raw_path for pair in raw_jpeg_pairs}
    paired_jpeg_paths = {pair.jpeg_path for pair in raw_jpeg_pairs}
    raw_paths = {
        record.relative_path for record in records
        if Path(record.relative_path).suffix.casefold()
        in {".nef", ".cr2", ".cr3", ".arw", ".raf", ".orf", ".rw2", ".dng"}
    }
    jpeg_paths = {
        record.relative_path for record in records
        if Path(record.relative_path).suffix.casefold() in {".jpg", ".jpeg"}
    }
    st.metric("Confirmed RAW/JPEG pairs", f"{len(raw_jpeg_pairs):,}")
    pair_rows = [
        {
            "RAW file": pair.raw_path,
            "JPEG file": pair.jpeg_path,
            "Capture date": pair.capture_datetime,
        }
        for pair in raw_jpeg_pairs
    ]
    pair_filter = st.text_input(
        "Filter RAW/JPEG pairs by filename or folder",
        key=f"raw_jpeg_filter_{selected_id}",
    )
    filtered_pairs = [
        row for row in pair_rows
        if not pair_filter
        or pair_filter.casefold() in row["RAW file"].casefold()
        or pair_filter.casefold() in row["JPEG file"].casefold()
    ]
    st.write(f"Showing {len(filtered_pairs):,} of {len(pair_rows):,} confirmed pairs")
    if filtered_pairs:
        st.dataframe(filtered_pairs, use_container_width=True, hide_index=True)
        pair_csv = io.StringIO(newline="")
        pair_writer = csv.DictWriter(
            pair_csv, fieldnames=["RAW file", "JPEG file", "Capture date"]
        )
        pair_writer.writeheader()
        pair_writer.writerows(filtered_pairs)
        st.download_button(
            "Download RAW/JPEG pairs (CSV)",
            data=pair_csv.getvalue().encode("utf-8-sig"),
            file_name=f"raw-jpeg-pairs-{selected_id}.csv",
            mime="text/csv",
            key=f"download_raw_jpeg_pairs_{selected_id}",
        )
    else:
        st.caption("No confirmed RAW/JPEG pairs match this filter.")
    st.caption(
        f"Unmatched RAW files: {len(raw_paths - paired_raw_paths):,} · "
        f"Unmatched JPEG files: {len(jpeg_paths - paired_jpeg_paths):,}. "
        "Unmatched files remain independent; no files are modified."
    )

    export_rows = catalog.export_rows(selected_id)
    record_ids_by_path = {record.relative_path: record.id for record in records}
    for export_row in export_rows:
        original_timestamp, effective_timestamp = effective_timestamps.get(
            record_ids_by_path[export_row["relative_path"]], (None, None)
        )
        export_row["original_capture_datetime"] = original_timestamp or ""
        export_row["capture_datetime"] = effective_timestamp or ""
    st.download_button(
        "Download full inventory (CSV)",
        data=inventory_csv(export_rows),
        file_name=f"inventory-{selected_id}.csv",
        mime="text/csv",
    )
else:
    st.write("No volumes have been scanned yet. Connect a disk and start an explicit scan above.")

st.divider()
st.caption("This version reads source directory entries and file metadata only. It does not rename, move, delete, or write to source media.")
