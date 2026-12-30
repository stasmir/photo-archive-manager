# Nikon NEF corrected-metadata export: feasibility spike

Status: investigation only — NEF export remains unsupported and must stay blocked.

## Goal

Determine whether corrected capture timestamps can be written to new Nikon NEF copies without changing RAW image data or losing Nikon MakerNotes. Source NEF files must remain read-only.

## Candidate tool

ExifTool is the leading candidate. It supports reading and writing metadata in many RAW formats and exposes Nikon-specific tags. It also documents that writing metadata modifies the target file and recommends validating the result before trusting it.

References:
- ExifTool documentation: https://exiftool.org/
- ExifTool FAQ on metadata group structure: https://exiftool.sourceforge.net/faq.html
- ExifTool tag documentation: https://exiftool.org/TagNames.pdf

ExifTool's ability to write a tag is not proof that a particular NEF's proprietary RAW payload and MakerNotes remain unchanged.

## Proposed experimental workflow

All experiments must operate on a temporary copy in the selected destination filesystem. Never run ExifTool against the source path.

1. Record SHA-256 of the source NEF.
2. Extract a baseline metadata report, including available Nikon MakerNotes, using ExifTool JSON output.
3. Decode the visible RAW mosaic with rawpy and record a cryptographic digest plus dimensions, bit depth, and CFA pattern.
4. Copy the NEF to a temporary file whose final extension remains .NEF, in the destination directory.
5. Ask ExifTool to update only explicitly approved date tags: EXIF:DateTimeOriginal; EXIF:DateTimeDigitized only if it already exists; IFD0:ModifyDate only if it already exists.
6. Reopen the temporary NEF with ExifTool and verify each requested value exactly.
7. Re-extract MakerNotes and compare the complete available MakerNotes report with the baseline. Any difference blocks publication.
8. Decode the temporary NEF with rawpy and compare the RAW mosaic digest and structural properties with the baseline. Any difference blocks publication.
9. Run ExifTool validation and check for warnings/errors.
10. Verify the source SHA-256 is unchanged.
11. Only after every check succeeds, publish the new copy using exclusive creation. Never overwrite an existing destination.

## Important limitations

- A decoded RAW mosaic comparison is a strong practical check, but not a byte-for-byte comparison of every proprietary NEF block.
- ExifTool's decoded MakerNotes report may not represent every opaque or undocumented maker-note byte. Byte-level preservation may require a lower-level TIFF/NEF parser.
- Different Nikon models, firmware versions, compression modes, and NEF variants may behave differently.
- SubSecTimeOriginal must be preserved if present. Corrected EXIF timestamps cannot represent subsecond precision unless the correction model and writer explicitly support it.
- No timezone is inferred. EXIF wall-clock timestamps remain naive.
- A successful test on one Nikon D300 sample is not sufficient to enable all NEF models.

## Required test corpus before enabling NEF export

Obtain user-approved copies of representative Nikon D300 NEF files, including:
- NEF with standard EXIF dates and MakerNotes.
- NEF with SubSecTimeOriginal, if present.
- NEF with no DateTimeDigitized or ModifyDate.
- NEF with embedded preview and thumbnail data.
- NEF from each compression mode represented in the archive, if known.
- At least one file with an unusually large or complex MakerNote block.

For each fixture, retain original and exported copies and record source/output SHA-256, ExifTool version and arguments, before/after date values, MakerNotes reports, rawpy mosaic digests and structural properties, ExifTool validation output, and warnings.

Do not commit personal photographs or camera serial numbers to the repository. Tests should use synthetic or explicitly sanitized fixtures; real samples should remain local unless the user explicitly approves sharing.

## Exit criteria

NEF export stays disabled until representative fixtures pass on the supported Nikon D300 corpus, preservation evidence is reviewed, and regression coverage exists. If any preservation property cannot be established, keep NEF virtual-only and report it as unsupported.

## Current application behaviour

The export planner intentionally blocks non-JPEG formats. This is the correct safe behaviour while the investigation is open. No NEF writer or planner enablement is included in this spike.