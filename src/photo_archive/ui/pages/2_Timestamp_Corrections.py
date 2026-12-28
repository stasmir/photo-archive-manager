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
    update_timestamp_correction_offset,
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
    col3, col4, col5 = st.columns(3)
    offset_hours = col3.number_input("Offset hours", min_value=-23, max_value=23, value=7, step=1)
    offset_minutes = col4.number_input("Additional minutes", min_value=-59, max_value=59, value=37, step=1)
    offset_remainder_seconds = col5.number_input("Additional seconds", min_value=-59, max_value=59, value=0, step=1)
    rule_name = st.text_input("Rule name", value="Nikon D300 folder 002 timestamp correction")
    preview_clicked = st.form_submit_button("Preview affected photos")

if preview_clicked:
    offset_seconds = int(offset_hours * 3600 + offset_minutes * 60 + offset_remainder_seconds)
    try:
        preview = preview_timestamp_correction(
            catalog,
            volume_id=volume_id,
            folder_prefix=folder_prefix.strip().strip("/"),
            filename_prefix=filename_prefix.strip(),
            start_number=int(start_number),
            end_number=int(end_number),
            offset_seconds=offset_seconds,
            camera_serial_number=camera.camera_serial_number,
        )
        st.session_state["timestamp_preview"] = {
            "volume_id": volume_id,
            "folder_prefix": folder_prefix.strip().strip("/"),
            "filename_prefix": filename_prefix.strip(),
            "start_number": int(start_number),
            "end_number": int(end_number),
            "offset_seconds": offset_seconds,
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
                st.success(f"Correction rule #{rule_id} activated.")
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
        st.subheader("Adjust an existing correction")
        st.caption("Use this to correct the calendar date while preserving the existing time-of-day adjustment. The selected rule is updated in place; no overlapping rule is created.")
        selected_rule_id = st.selectbox(
            "Active rule to adjust", active_ids,
            format_func=lambda value: f"Rule #{value} · " + next(r.name for r in rules if r.id == value),
            key="adjust_timestamp_rule_id",
        )
        selected_rule = next(rule for rule in rules if rule.id == selected_rule_id)
        with st.form("date_adjustment_form"):
            date_shift_days = st.number_input(
                "Additional calendar-date shift (days)", min_value=-3650, max_value=3650,
                value=34, step=1,
                help="This is added to the existing rule. Its current time correction is preserved.",
            )
            date_preview_clicked = st.form_submit_button("Preview date adjustment")
        if date_preview_clicked:
            new_offset_seconds = selected_rule.offset_seconds + int(date_shift_days) * 86400
            try:
                adjustment_preview = preview_timestamp_correction(
                    catalog,
                    volume_id=selected_rule.volume_id,
                    folder_prefix=selected_rule.folder_prefix,
                    filename_prefix=selected_rule.filename_prefix,
                    start_number=selected_rule.start_number,
                    end_number=selected_rule.end_number,
                    offset_seconds=new_offset_seconds,
                    camera_serial_number=selected_rule.camera_serial_number,
                    exclude_rule_id=selected_rule.id,
                )
                st.session_state["date_adjustment_preview"] = {
                    "rule_id": selected_rule.id,
                    "offset_seconds": new_offset_seconds,
                    "preview": adjustment_preview,
                }
            except (ValueError, OSError) as exc:
                st.error(str(exc))
        pending_adjustment = st.session_state.get("date_adjustment_preview")
        if pending_adjustment and pending_adjustment["rule_id"] == selected_rule.id:
            adjustment_preview = pending_adjustment["preview"]
            st.metric("Photos affected", len(adjustment_preview.candidates))
            if adjustment_preview.conflicts:
                st.error("The adjustment overlaps another active rule; it cannot be applied.")
            if adjustment_preview.candidates:
                st.dataframe(
                    [
                        {"File": item.relative_path,
                         "Original timestamp": item.original_timestamp,
                         "New corrected timestamp": item.corrected_timestamp}
                        for item in adjustment_preview.candidates[:20]
                    ], use_container_width=True, hide_index=True,
                )
                if len(adjustment_preview.candidates) > 20:
                    st.caption(f"Showing 20 of {len(adjustment_preview.candidates)} matching files.")
                confirm_adjustment = st.checkbox(
                    "I reviewed the dates and approve updating this existing rule.",
                    key=f"confirm_date_adjustment_{selected_rule.id}",
                )
                if st.button(
                    "Apply date adjustment to existing rule",
                    type="primary",
                    disabled=not confirm_adjustment or bool(adjustment_preview.conflicts),
                    key=f"apply_date_adjustment_{selected_rule.id}",
                ):
                    try:
                        update_timestamp_correction_offset(
                            catalog, selected_rule.id, pending_adjustment["offset_seconds"]
                        )
                        st.session_state.pop("date_adjustment_preview", None)
                        st.success(f"Rule #{selected_rule.id} updated. Original EXIF timestamps remain unchanged.")
                        st.rerun()
                    except (ValueError, OSError) as exc:
                        st.error(str(exc))
    if active_ids:
        rule_to_disable = st.selectbox("Rule to undo", active_ids, format_func=lambda value: f"Rule #{value}")
        if st.button("Disable correction (undo)"):
            disable_timestamp_correction(catalog, int(rule_to_disable))
            st.success(f"Rule #{rule_to_disable} disabled. Original timestamps are visible again.")
            st.rerun()
else:
    st.caption("No timestamp correction rules have been created for this volume.")
