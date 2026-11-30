"""Conversion of unsupported formats into allowed formats.

Conversion relies on LibreOffice / OpenOffice in "headless" mode
(the ``soffice`` executable). If the tool is not installed, conversion is
simply skipped and the file stays rejected.
"""

from __future__ import annotations

import bz2
import gzip
import lzma
import os
import shutil
import subprocess
import tarfile
import zipfile
from functools import lru_cache
from pathlib import Path
from typing import Callable

from .longpath import long_path

Logger = Callable[[str], None]

# Source extension (lowercase, no dot) -> allowed target extension.
# Covers in particular OpenOffice/LibreOffice formats to their Office equivalents.
CONVERSIONS: dict[str, str] = {
    # Word processing -> docx
    "odt": "docx",
    "ott": "docx",
    "fodt": "docx",
    "sxw": "docx",
    "rtf": "docx",
    "wpd": "docx",
    "docm": "docx",
    "dotx": "docx",
    "dot": "docx",
    "wps": "docx",
    # Spreadsheet -> xlsx
    "ods": "xlsx",
    "ots": "xlsx",
    "fods": "xlsx",
    "sxc": "xlsx",
    "xlsm": "xlsx",
    "xltx": "xlsx",
    "xlt": "xlsx",
    "xlsb": "xlsx",
    "xltm": "xlsx",
    # Spreadsheet -> csv
    "tsv": "csv",
    # Presentation -> pptx
    "odp": "pptx",
    "otp": "pptx",
    "fodp": "pptx",
    "sxi": "pptx",
    "pptm": "pptx",
    "potx": "pptx",
    "pot": "pptx",
    "ppsx": "pptx",
    "ppsm": "pptx",
    # Drawing -> pdf
    "odg": "pdf",
    "fodg": "pdf",
    # Documents -> pdf
    "odf": "pdf",
    "html": "pdf",
    "htm": "pdf",
    "mhtml": "pdf",
    "eml": "pdf",
    # Outlook message -> pdf
    "msg": "pdf",
    # Archive formats -> zip
    "gz": "zip",
    "bz2": "zip",
    "xz": "zip",
    "tar": "zip",
    "tgz": "zip",
    "tbz": "zip",
    "txz": "zip",
}

_ARCHIVE_SUFFIXES = (".tar.gz", ".tar.bz2", ".tar.xz", ".tgz", ".tbz", ".txz")
_SUPPORTED_ARCHIVE_TYPES = {"gz", "bz2", "xz", "tar", "tgz", "tbz", "txz"}
_UNSUPPORTED_ARCHIVE_TYPES = {"7z", "rar"}

# Common Windows locations for LibreOffice/OpenOffice.
_WINDOWS_CANDIDATES = [
    r"C:\Program Files\LibreOffice\program\soffice.exe",
    r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    r"C:\Program Files\OpenOffice\program\soffice.exe",
    r"C:\Program Files (x86)\OpenOffice\program\soffice.exe",
    r"C:\Program Files\OpenOffice 4\program\soffice.exe",
    r"C:\Program Files (x86)\OpenOffice 4\program\soffice.exe",
]


@lru_cache(maxsize=1)
def find_soffice() -> str | None:
    """Locate the ``soffice`` executable (LibreOffice/OpenOffice), or None."""
    for name in ("soffice", "soffice.exe"):
        found = shutil.which(name)
        if found:
            return found
    for candidate in _WINDOWS_CANDIDATES:
        if os.path.isfile(candidate):
            return candidate
    return None


def conversion_available() -> bool:
    """Report whether a conversion engine is available on the machine."""
    return find_soffice() is not None


def _archive_name_to_target(name: str) -> str:
    """Return ZIP when the filename is a supported archive type that can be packed into a zip."""
    lowered = name.lower()
    if any(lowered.endswith(suffix) for suffix in _ARCHIVE_SUFFIXES):
        return "zip"
    ext = lowered.rsplit(".", 1)[-1] if "." in lowered else ""
    return CONVERSIONS.get(ext, "")


def target_for(ext: str, allowed_extensions: set[str]) -> str:
    """Return the allowed target extension for `ext`, or "" if conversion is impossible.

    Conversion is only offered if the target format is among the allowed formats.
    """
    target = _archive_name_to_target(ext)
    if target and target in allowed_extensions:
        return target
    return ""


def _safe_extract_tar(archive_path: Path, dest_dir: Path) -> None:
    """Safely unpack a tar archive without path traversal."""
    with tarfile.open(archive_path, "r:*") as archive:
        for member in archive.getmembers():
            target_path = (dest_dir / member.name).resolve()
            if not str(target_path).startswith(str(dest_dir.resolve())):
                raise ValueError(f"Unsafe archive path detected: {member.name}")
            archive.extract(member, dest_dir)


def _zip_dir_contents(source_dir: Path, zip_path: Path) -> None:
    """Write the extracted directory contents into a zip archive."""
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
        for child in sorted(source_dir.rglob("*")):
            if child.is_file():
                rel_path = child.relative_to(source_dir)
                archive.write(child, arcname=str(rel_path), compress_type=zipfile.ZIP_DEFLATED)


def convert_archive_to_zip(source_path: Path, work_dir: Path, log: Logger | None = None) -> Path | None:
    """Convert archive formats that Python can safely expand into a standard zip archive."""
    log = log or (lambda _msg: None)
    lower = source_path.name.lower()
    if any(lower.endswith(suffix) for suffix in (".7z", ".rar")):
        return None

    target_name = source_path.name
    if lower.endswith(".tar.gz"):
        target_name = target_name[:-7] + ".zip"
    elif lower.endswith(".tar.bz2"):
        target_name = target_name[:-8] + ".zip"
    elif lower.endswith(".tar.xz"):
        target_name = target_name[:-7] + ".zip"
    elif lower.endswith((".tgz", ".tbz", ".txz", ".gz", ".bz2", ".xz", ".tar")):
        target_name = target_name.rsplit(".", 1)[0] + ".zip"
    else:
        target_name = source_path.stem + ".zip"

    target_path = Path(work_dir) / target_name
    temp_dir = Path(work_dir) / "archive_extract"
    temp_dir.mkdir(parents=True, exist_ok=True)
    try:
        if lower.endswith((".tar.gz", ".tgz")):
            with tarfile.open(source_path, "r:gz") as archive:
                archive.extractall(temp_dir)
        elif lower.endswith((".tar.bz2", ".tbz")):
            with tarfile.open(source_path, "r:bz2") as archive:
                archive.extractall(temp_dir)
        elif lower.endswith((".tar.xz", ".txz")):
            with tarfile.open(source_path, "r:xz") as archive:
                archive.extractall(temp_dir)
        elif lower.endswith(".tar"):
            _safe_extract_tar(source_path, temp_dir)
        elif lower.endswith(".gz"):
            decompressed_name = source_path.name[:-3]
            with gzip.open(source_path, "rb") as src, open(temp_dir / decompressed_name, "wb") as dst:
                shutil.copyfileobj(src, dst)
        elif lower.endswith(".bz2"):
            decompressed_name = source_path.name[:-4]
            with bz2.open(source_path, "rb") as src, open(temp_dir / decompressed_name, "wb") as dst:
                shutil.copyfileobj(src, dst)
        elif lower.endswith(".xz"):
            decompressed_name = source_path.name[:-3]
            with lzma.open(source_path, "rb") as src, open(temp_dir / decompressed_name, "wb") as dst:
                shutil.copyfileobj(src, dst)
        else:
            return None

        _zip_dir_contents(temp_dir, target_path)
        if target_path.exists():
            log(f"Converted archive to ZIP: {target_path.name}")
            return target_path
        return None
    except (OSError, tarfile.TarError, ValueError, RuntimeError):
        return None


def convert_file(
    source_path: Path,
    target_ext: str,
    work_dir: Path,
    log: Logger | None = None,
    timeout: int = 120,
) -> Path | None:
    """Convert `source_path` into `target_ext` inside `work_dir`.

    Returns the path of the converted file on success, otherwise None.
    The original input is never modified.
    """
    log = log or (lambda _msg: None)
    source_path = Path(source_path)
    work_dir = Path(work_dir)
    Path(long_path(work_dir)).mkdir(parents=True, exist_ok=True)

    lower_name = source_path.name.lower()
    if any(lower_name.endswith(suffix) for suffix in (".gz", ".bz2", ".xz", ".tar", ".tgz", ".tbz", ".txz", ".tar.gz", ".tar.bz2", ".tar.xz")):
        zip_path = convert_archive_to_zip(source_path, work_dir, log)
        if zip_path is not None:
            return zip_path

    soffice = find_soffice()
    if not soffice:
        return None

    local_in = work_dir / f"source{source_path.suffix.lower()}"
    with open(long_path(source_path), "rb") as src, open(long_path(local_in), "wb") as dst:
        shutil.copyfileobj(src, dst)

    if source_path.suffix.lower() == ".msg" and target_ext.lower().lstrip(".") == "pdf":
        pdf_path = convert_msg_to_pdf(source_path, target_ext, work_dir, log)
        if pdf_path is not None:
            return pdf_path

    try:
        completed = subprocess.run(
            [
                soffice,
                "--headless",
                "--norestore",
                "--convert-to",
                target_ext,
                "--outdir",
                str(work_dir),
                str(local_in),
            ],
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        log(f"  ! Conversion failed ({exc})")
        return None

    expected = work_dir / f"source.{target_ext}"
    if completed.returncode == 0 and expected.exists():
        return expected

    detail = completed.stderr.decode("utf-8", "replace").strip() if completed.stderr else ""
    if detail:
        log(f"  ! Conversion failed ({detail})")
    return None


def convert_msg_to_pdf(source_path: Path, target_ext: str, work_dir: Path, log: Logger | None = None) -> Path | None:
    """Convert a Microsoft Outlook .msg file to PDF.

    The message is extracted with ``extract_msg`` and rendered as a simple
    report-style PDF.
    """
    log = log or (lambda _msg: None)
    if target_ext.lower().lstrip(".") != "pdf":
        return None

    try:
        import extract_msg
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import letter
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import inch
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError:
        log("  ! .msg conversion requires extract-msg and reportlab")
        return None

    source_path = Path(source_path)
    work_dir = Path(work_dir)
    Path(long_path(work_dir)).mkdir(parents=True, exist_ok=True)
    output_path = work_dir / f"{source_path.stem}.pdf"

    message = extract_msg.Message(str(source_path))
    try:
        message.process()
        styles = getSampleStyleSheet()
        styles.add(
            ParagraphStyle(
                name="BodyWrap",
                parent=styles["BodyText"],
                leading=12,
                spaceAfter=6,
            )
        )

        doc = SimpleDocTemplate(str(output_path), pagesize=letter)
        story = []

        story.append(Paragraph("Outlook Message Report", styles["Title"]))
        story.append(Spacer(1, 0.2 * inch))

        metadata = [
            ["Subject", getattr(message, "subject", "") or ""],
            ["From", getattr(message, "sender", "") or ""],
            ["To", getattr(message, "to", "") or ""],
            ["Date", getattr(message, "date", "") or ""],
        ]
        table = Table(metadata, colWidths=(1.2 * inch, 5.8 * inch))
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#1f2937")),
                    ("TEXTCOLOR", (0, 0), (0, -1), colors.white),
                    ("TEXTCOLOR", (1, 0), (-1, -1), colors.black),
                    ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("LEADING", (0, 0), (-1, -1), 11),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("BACKGROUND", (1, 0), (1, -1), colors.whitesmoke),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(table)
        story.append(Spacer(1, 0.2 * inch))

        story.append(Paragraph("Body", styles["Heading2"]))
        body_text = (getattr(message, "body", "") or "").strip() or "(No message body)"
        for paragraph in body_text.splitlines():
            if paragraph.strip():
                story.append(Paragraph(escape(paragraph), styles["BodyWrap"]))
            else:
                story.append(Spacer(1, 0.12 * inch))

        attachments = list(getattr(message, "attachments", []) or [])
        if attachments:
            story.append(Spacer(1, 0.2 * inch))
            story.append(Paragraph("Attachments", styles["Heading2"]))
            for attachment in attachments:
                name = getattr(attachment, "longFilename", None) or getattr(attachment, "shortFilename", None) or "(unnamed attachment)"
                story.append(Paragraph(escape(str(name)), styles["BodyWrap"]))

        doc.build(story)
    finally:
        try:
            message.close()
        except Exception:
            pass
