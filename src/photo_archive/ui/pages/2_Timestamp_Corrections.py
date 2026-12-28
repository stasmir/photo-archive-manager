"""Local UI for previewing and managing virtual timestamp corrections."""

from __future__ import annotations

from pathlib import Path

import streamlit as st
from sqlalchemy import select

from photo_archive.application.metadata.service import MediaCameraMetadataRecord
from photo_archive.application.timestamp_correction.service import (
    TimestampCorrectionRuleRecord,
    apply_timestamp_correction,
    disable_timestamp_correction,
    preview_timestamp_correction,
)
from photo_archive.infrastructure.database.catalog import (
    InventoryCatalog,
    MediaFileRecord,
    VolumeRecord,
)
from photo_archive.ui.presentation import default_catalog_path

st.set_page_config(page_title="Timestamp Corrections", page_icon="🕒", layout="wide")
st.title("Virtual timestamp corrections")
st.caption("Corrections affect catalogue timestamps only. Original photos and embedded metadata are never modified.")

catalog_path = st.sidebar.text_input("Catalog database", value=str(default_catalog_path()))
catalog = InventoryCatalog(Path(catalog_path).expanduser())

with catalog.session() as session:
    volumes = session.scalars(select(VolumeRecord).order_by(VolumeRecord.volume_name, VolumeRecord.id)).all()

if not volumes:
    st.info("Scan a volume and extract metadata before creating a correction.")
    st.stop()

volume_labels = {f"{v.volume_name or v.id} — {v.id}": v.id for v in volumes}
selected_volume_label = st.selectbox("Volume", list(volume_labels))
volume_id = volume_labels[selected_volume_label]

with catalog.session() as session:
    cameras = session.execute(
        select(
            MediaCameraMetadataRecord.camera_make,
            MediaCameraMetadataRecord.camera_model,
            MediaCameraMetadataRecord.camera_serial_number,
        )
        .join(MediaFileRecord, MediaFileRecord.id == MediaCameraMetadataRecord.media_file_id)
        .where(
            MediaFileRecord.volume_id == volume_id,
            MediaCameraMetadataRecord.camera_serial_number.is_not(None),
        )
        .distinct()
        .order_by(MediaCameraMetadataRecord.camera_make, MediaCameraMetadataRecord.camera_model)
    ).all()

if not cameras:
    st.warning("No camera serial numbers are stored for this volume. Re-extract metadata first.")
    st.stop()

camera_options = {
    f"{row.camera_make or 'Unknown make'} {row.camera_model or 'Unknown model'} · serial ending {row.camera_serial_number[-2:]}": row
    for row in cameras
}
camera_label = st.selectbox("Camera body", list(camera_options))
camera = camera_options[camera_label]

st.subheader("Create a correction")
st.write("Use a folder and numbered filename range to limit the rule. Example: folder 002, files ART_2632 through ART_2779.")

with st.form("timestamp_correction_form"):
    folder_prefix = st.text_input("Folder relative to volume root", value="002")
    filename_prefix = st.text_input("Filename prefix", value="ART_")
    col1, col2 = st.columns(2)
    start_number = col1.number_input("First file number", min_value=0, value=2632, step=1)
    end_number = col2.number_input("Last file number", min_value=0, value=2779, step=1)
    col3, col4, col5, col6 = st.columns(4)
    offset_days = col3.number_input("Offset days", min_value=-3650, max_value=3650, value=34, step=1)
    offset_hours = col4.number_input("Offset hours", min_value=-23, max_value=23, value=7, step=1)
    offset_minutes = col5.number_input("Offset minutes", min_value=-59, max_value=59, value=37, step=1)
    offset_remainder_seconds = col6.number_input("Offset seconds", min_value=-59, max_value=59, value=0, step=1)
    rule_name = st.text_input("Rule name", value="Nikon D300 folder 002 timestamp correction")
    preview_clicked = st.form_submit_button("Preview affected photos")

if preview_clicked:
    offset_seconds = int(offset_days * 86400 + offset_hours * 3600 + offset_minutes * 60 + offset_remainder_seconds)
    try:
        with catalog.session() as session:
            existing_rule = session.scalar(
                select(TimestampCorrectionRuleRecord).where(
                    TimestampCorrectionRuleRecord.volume_id == volume_id,
                    TimestampCorrectionRuleRecord.folder_prefix == folder_prefix.strip().strip("/"),
                    TimestampCorrectionRuleRecord.filename_prefix == filename_prefix.strip(),
                    TimestampCorrectionRuleRecord.start_number == int(start_number),
                    TimestampCorrectionRuleRecord.end_number == int(end_number),
                    TimestampCorrectionRuleRecord.camera_serial_number == camera.camera_serial_number,
                    TimestampCorrectionRuleRecord.status == "active",
                )
            )
        preview = preview_timestamp_correction(
            catalog,
            volume_id=volume_id,
            folder_prefix=folder_prefix.strip().strip("/"),
            filename_prefix=filename_prefix.strip(),
            start_number=int(start_number),
            end_number=int(end_number),
            offset_seconds=offset_seconds,
            camera_serial_number=camera.camera_serial_number,
            exclude_rule_id=existing_rule.id if existing_rule else None,
        )
        st.session_state["timestamp_preview"] = {
            "volume_id": volume_id,
            "folder_prefix": folder_prefix.strip().strip("/"),
            "filename_prefix": filename_prefix.strip(),
            "start_number": int(start_number),
            "end_number": int(end_number),
            "offset_seconds": offset_seconds,
            "existing_rule_id": existing_rule.id if existing_rule else None,
            "camera_make": camera.camera_make or "",
            "camera_model": camera.camera_model or "",
            "camera_serial_number": camera.camera_serial_number,
            "name": rule_name,
            "preview": preview,
        }
    except (ValueError, OSError) as exc:
        st.error(str(exc))

pending = st.session_state.get("timestamp_preview")
if pending and pending["volume_id"] == volume_id:
    preview = pending["preview"]
    st.subheader("Preview")
    st.metric("Matching photos", len(preview.candidates))
    if preview.conflicts:
        st.error("This scope overlaps an existing active correction. Resolve the conflict before applying.")
        st.write(list(preview.conflicts))
    if preview.candidates:
        st.dataframe(
            [
                {
                    "File": item.relative_path,
                    "Original timestamp": item.original_timestamp,
                    "Corrected timestamp": item.corrected_timestamp,
                }
                for item in preview.candidates[:20]
            ],
            use_container_width=True,
            hide_index=True,
        )
        if len(preview.candidates) > 20:
            st.caption(f"Showing 20 of {len(preview.candidates)} matching files.")
        st.warning("Applying creates a virtual catalogue rule. Source files and original EXIF timestamps remain unchanged.")
        approved = st.checkbox("I reviewed the preview and approve this catalogue-only correction.", key="approve_timestamp_rule")
        if st.button("Apply virtual correction", type="primary", disabled=not approved or bool(preview.conflicts)):
            try:
                if pending.get("existing_rule_id") is not None:
                    from photo_archive.application.timestamp_correction.service import update_timestamp_correction_offset
                    update_timestamp_correction_offset(
                        catalog, pending["existing_rule_id"], pending["offset_seconds"]
                    )
                    rule_id = pending["existing_rule_id"]
                else:
                    rule_id = apply_timestamp_correction(
                        catalog,
                    name=pending["name"],
                    volume_id=pending["volume_id"],
                    folder_prefix=pending["folder_prefix"],
                    filename_prefix=pending["filename_prefix"],
                    start_number=pending["start_number"],
                    end_number=pending["end_number"],
                    offset_seconds=pending["offset_seconds"],
                    camera_make=pending["camera_make"],
                    camera_model=pending["camera_model"],
                    camera_serial_number=pending["camera_serial_number"],
                    )
                st.success(f"Correction rule #{rule_id} activated or updated.")
                st.session_state.pop("timestamp_preview", None)
                st.rerun()
            except (ValueError, OSError) as exc:
                st.error(str(exc))

st.subheader("Correction history")
with catalog.session() as session:
    rules = session.scalars(
        select(TimestampCorrectionRuleRecord)
        .where(TimestampCorrectionRuleRecord.volume_id == volume_id)
        .order_by(TimestampCorrectionRuleRecord.created_at.desc())
    ).all()

if rules:
    st.dataframe(
        [
            {
                "ID": rule.id,
                "Name": rule.name,
                "Folder": rule.folder_prefix,
                "Files": f"{rule.filename_prefix}{rule.start_number}–{rule.filename_prefix}{rule.end_number}",
                "Offset seconds": rule.offset_seconds,
                "Status": rule.status,
                "Created": rule.created_at,
            }
            for rule in rules
        ],
        use_container_width=True,
        hide_index=True,
    )
    active_ids = [rule.id for rule in rules if rule.status == "active"]
    if active_ids:
        rule_to_disable = st.selectbox("Rule to undo", active_ids, format_func=lambda value: f"Rule #{value}")
        if st.button("Disable correction (undo)"):
            disable_timestamp_correction(catalog, int(rule_to_disable))
            st.success(f"Rule #{rule_to_disable} disabled. Original timestamps are visible again.")
            st.rerun()
else:
    st.caption("No timestamp correction rules have been created for this volume.")
