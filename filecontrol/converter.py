"""Conversion of unsupported formats into allowed formats.

Only pure-Python converters are used (no external software required):
archives, Outlook/e-mail messages, macro-enabled/template Office Open XML
files, TSV and HTML. Any other format is not converted and stays rejected.
"""

from __future__ import annotations

import bz2
import csv
import gzip
import lzma
import os
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from typing import Callable
from xml.sax.saxutils import escape

from .longpath import long_path

Logger = Callable[[str], None]

# Source extension (lowercase, no dot) -> allowed target extension.
# Only formats that can be converted in pure Python are listed.
CONVERSIONS: dict[str, str] = {
    # Macro-enabled / template Word -> docx
    "docm": "docx",
    "dotx": "docx",
    "dotm": "docx",
    # Macro-enabled / template Excel -> xlsx
    "xlsm": "xlsx",
    "xltx": "xlsx",
    "xltm": "xlsx",
    # Spreadsheet -> csv
    "tsv": "csv",
    # Macro-enabled / template / slideshow PowerPoint -> pptx
    "pptm": "pptx",
    "potx": "pptx",
    "potm": "pptx",
    "ppsx": "pptx",
    "ppsm": "pptx",
    # Web pages and e-mails -> pdf
    "html": "pdf",
    "htm": "pdf",
    "mhtml": "pdf",
    "mht": "pdf",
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
    "7z": "zip",
    "rar": "zip",
}

# Office Open XML variants (macro-enabled, template, slideshow) that can be
# turned into the plain document type by rewriting the package metadata.
_OOXML_SOURCES = {"docm", "dotx", "dotm", "xlsm", "xltx", "xltm", "pptm", "potx", "potm", "ppsx", "ppsm"}
_OOXML_TARGET_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml",
}
_OOXML_SOURCE_TYPES = {
    "application/vnd.ms-word.document.macroEnabled.main+xml": "docx",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml": "docx",
    "application/vnd.ms-word.template.macroEnabledTemplate.main+xml": "docx",
    "application/vnd.ms-excel.sheet.macroEnabled.main+xml": "xlsx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.template.main+xml": "xlsx",
    "application/vnd.ms-excel.template.macroEnabled.main+xml": "xlsx",
    "application/vnd.ms-powerpoint.presentation.macroEnabled.main+xml": "pptx",
    "application/vnd.openxmlformats-officedocument.presentationml.template.main+xml": "pptx",
    "application/vnd.ms-powerpoint.template.macroEnabled.main+xml": "pptx",
    "application/vnd.openxmlformats-officedocument.presentationml.slideshow.main+xml": "pptx",
    "application/vnd.ms-powerpoint.slideshow.macroEnabled.main+xml": "pptx",
}
_VBA_MARKERS = ("vbaproject", "vbadata")
_EMAIL_SOURCES = {"eml", "mhtml", "mht"}
_HTML_SOURCES = {"html", "htm"}

_ARCHIVE_SUFFIXES = (".tar.gz", ".tar.bz2", ".tar.xz", ".tgz", ".tbz", ".txz")
_SUPPORTED_ARCHIVE_TYPES = {"gz", "bz2", "xz", "tar", "tgz", "tbz", "txz", "7z", "rar"}
_UNSUPPORTED_ARCHIVE_TYPES = {"7z", "rar"}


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


def is_archive_name(name: str) -> bool:
    """True when `name` is an archive type that can be repacked as zip."""
    lowered = name.lower()
    return lowered.endswith(_ARCHIVE_SUFFIXES) or lowered.rsplit(".", 1)[-1] in _SUPPORTED_ARCHIVE_TYPES


def converted_name(name: str, target_ext: str) -> str:
    """File name after conversion, handling compound suffixes such as `.tar.gz`."""
    lowered = name.lower()
    for suffix in (".tar.gz", ".tar.bz2", ".tar.xz"):
        if lowered.endswith(suffix):
            return f"{name[: -len(suffix)]}.{target_ext}"
    stem = name.rsplit(".", 1)[0] if "." in name else name
    return f"{stem}.{target_ext}"


def _safe_extract_tar(archive_path: Path, dest_dir: Path) -> None:
    """Safely unpack a (possibly compressed) tar archive.

    Guards against path traversal and skips links, devices and other special
    members so nothing can be written outside `dest_dir`.
    """
    dest_root = dest_dir.resolve()
    with tarfile.open(long_path(archive_path), "r:*") as archive:
        for member in archive.getmembers():
            if not (member.isfile() or member.isdir()):
                continue
            target_path = (dest_dir / member.name).resolve()
            if target_path != dest_root and dest_root not in target_path.parents:
                raise ValueError(f"Unsafe archive path detected: {member.name}")
            if hasattr(tarfile, "data_filter"):
                archive.extract(member, dest_dir, filter="data")
            else:
                archive.extract(member, dest_dir)


def _zip_dir_contents(source_dir: Path, zip_path: Path) -> None:
    """Write the extracted directory contents into a zip archive."""
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
        for child in sorted(source_dir.rglob("*")):
            if child.is_file():
                rel_path = child.relative_to(source_dir)
                archive.write(child, arcname=str(rel_path), compress_type=zipfile.ZIP_DEFLATED)


def convert_archive_to_zip(source_path: Path, work_dir: Path, log: Logger | None = None) -> Path | None:
    """Convert supported archive formats into a standard ZIP archive."""
    log = log or (lambda _msg: None)
    lower = source_path.name.lower()

    target_name = source_path.name
    if lower.endswith(".tar.gz"):
        target_name = target_name[:-7] + ".zip"
    elif lower.endswith(".tar.bz2"):
        target_name = target_name[:-8] + ".zip"
    elif lower.endswith(".tar.xz"):
        target_name = target_name[:-7] + ".zip"
    elif lower.endswith((".tgz", ".tbz", ".txz", ".gz", ".bz2", ".xz", ".tar", ".7z", ".rar")):
        target_name = target_name.rsplit(".", 1)[0] + ".zip"
    else:
        target_name = source_path.stem + ".zip"

    target_path = Path(work_dir) / target_name
    temp_dir = Path(work_dir) / "archive_extract"
    if temp_dir.exists():
        shutil.rmtree(temp_dir, ignore_errors=True)
    temp_dir.mkdir(parents=True, exist_ok=True)
    source = long_path(source_path)
    try:
        if lower.endswith((".tar.gz", ".tgz", ".tar.bz2", ".tbz", ".tar.xz", ".txz", ".tar")):
            _safe_extract_tar(source_path, temp_dir)
        elif lower.endswith(".gz"):
            decompressed_name = source_path.name[:-3]
            with gzip.open(source, "rb") as src, open(temp_dir / decompressed_name, "wb") as dst:
                shutil.copyfileobj(src, dst)
        elif lower.endswith(".bz2"):
            decompressed_name = source_path.name[:-4]
            with bz2.open(source, "rb") as src, open(temp_dir / decompressed_name, "wb") as dst:
                shutil.copyfileobj(src, dst)
        elif lower.endswith(".xz"):
            decompressed_name = source_path.name[:-3]
            with lzma.open(source, "rb") as src, open(temp_dir / decompressed_name, "wb") as dst:
                shutil.copyfileobj(src, dst)
        elif lower.endswith((".7z", ".rar")):
            if not _safe_extract_with_7za(source_path, temp_dir, log):
                return None
        else:
            return None

        _zip_dir_contents(temp_dir, target_path)
        if target_path.exists():
            log(f"Converted archive to ZIP: {target_path.name}")
            return target_path
        return None
    except (OSError, EOFError, tarfile.TarError, lzma.LZMAError, ValueError, RuntimeError) as exc:
        log(f"  ! Archive conversion failed ({exc})")
        return None


def convert_file(
    source_path: Path,
    target_ext: str,
    work_dir: Path,
    log: Logger | None = None,
) -> Path | None:
    """Convert `source_path` into `target_ext` inside `work_dir`.

    Returns the path of the converted file on success, otherwise None.
    The original input is never modified.
    """
    log = log or (lambda _msg: None)
    source_path = Path(source_path)
    work_dir = Path(work_dir)
    Path(long_path(work_dir)).mkdir(parents=True, exist_ok=True)

    # 1. Archives -> zip.
    if is_archive_name(source_path.name):
        if target_ext.lower().lstrip(".") != "zip":
            return None
        return convert_archive_to_zip(source_path, work_dir, log)

    target = target_ext.lower().lstrip(".")
    ext = source_path.suffix.lower().lstrip(".")

    # 2. Other supported formats.
    python_converter = _python_converter_for(source_path, ext, target)
    if python_converter is None:
        log(f"  ! No converter available for .{ext} -> .{target}")
        return None
    try:
        return python_converter(source_path, work_dir, log)
    except Exception as exc:  # noqa: BLE001 - one bad file must not abort the scan
        log(f"  ! .{ext} conversion failed ({exc})")
        return None


def _python_converter_for(
    source_path: Path, ext: str, target: str
) -> Callable[[Path, Path, Logger], Path | None] | None:
    """Return the converter able to handle `ext` -> `target`, if any."""
    if ext == "msg" and target == "pdf":
        return lambda src, work, log: convert_msg_to_pdf(src, "pdf", work, log)
    if (
        ext in _OOXML_SOURCES
        and target in _OOXML_TARGET_TYPES
        and zipfile.is_zipfile(long_path(source_path))
    ):
        return lambda src, work, log: convert_ooxml_variant(src, target, work, log)
    if ext == "tsv" and target == "csv":
        return convert_tsv_to_csv
    if ext in _EMAIL_SOURCES and target == "pdf":
        return convert_email_to_pdf
    if ext in _HTML_SOURCES and target == "pdf":
        return convert_html_to_pdf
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
    except ImportError:
        log("  ! .msg conversion requires extract-msg and reportlab")
        return None

    source_path = Path(source_path)
    work_dir = Path(work_dir)
    Path(long_path(work_dir)).mkdir(parents=True, exist_ok=True)
    output_path = work_dir / f"{source_path.stem}.pdf"

    message = extract_msg.Message(long_path(source_path))
    try:
        attachments = [
            str(
                getattr(attachment, "longFilename", None)
                or getattr(attachment, "shortFilename", None)
                or "(unnamed attachment)"
            )
            for attachment in list(getattr(message, "attachments", []) or [])
        ]
        _render_report_pdf(
            output_path,
            "Outlook Message Report",
            [
                ("Subject", str(getattr(message, "subject", "") or "")),
                ("From", str(getattr(message, "sender", "") or "")),
                ("To", str(getattr(message, "to", "") or "")),
                ("Date", str(getattr(message, "date", "") or "")),
            ],
            str(getattr(message, "body", "") or ""),
            attachments,
        )
    finally:
        try:
            message.close()
        except Exception:
            pass

    return output_path if output_path.exists() else None


_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _clean(text: str) -> str:
    """Remove control characters that would break the PDF paragraph parser."""
    return _CONTROL_CHARS.sub("", text)


def _render_report_pdf(
    output_path: Path,
    title: str,
    metadata: list[tuple[str, str]],
    body_text: str,
    attachments: list[str],
) -> None:
    """Render a simple report-style PDF: title, metadata table, body, attachments."""
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import letter
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import inch
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError as exc:
        raise RuntimeError("PDF rendering requires reportlab") from exc

    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            name="BodyWrap",
            parent=styles["BodyText"],
            leading=12,
            spaceAfter=6,
        )
    )
    cell = ParagraphStyle(name="Cell", parent=styles["BodyText"], fontSize=9, leading=11)

    doc = SimpleDocTemplate(str(output_path), pagesize=letter)
    story = []

    story.append(Paragraph(escape(title), styles["Title"]))
    story.append(Spacer(1, 0.2 * inch))

    if metadata:
        rows = [[label, Paragraph(escape(_clean(value)), cell)] for label, value in metadata]
        table = Table(rows, colWidths=(1.2 * inch, 5.8 * inch))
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
    body_text = _clean(body_text).strip() or "(No content)"
    for paragraph in body_text.splitlines():
        if paragraph.strip():
            story.append(Paragraph(escape(paragraph), styles["BodyWrap"]))
        else:
            story.append(Spacer(1, 0.12 * inch))

    if attachments:
        story.append(Spacer(1, 0.2 * inch))
        story.append(Paragraph("Attachments", styles["Heading2"]))
        for name in attachments:
            story.append(Paragraph(escape(_clean(name)), styles["BodyWrap"]))

    doc.build(story)


def convert_ooxml_variant(
    source_path: Path, target_ext: str, work_dir: Path, log: Logger | None = None
) -> Path | None:
    """Turn a macro-enabled / template / slideshow Office file into plain docx/xlsx/pptx.

    The package is copied part by part: the main part content type is switched
    to the plain document type and VBA macro parts are dropped. Content,
    formatting and embedded media are kept unchanged.
    """
    log = log or (lambda _msg: None)
    target_type = _OOXML_TARGET_TYPES[target_ext]
    output_path = Path(work_dir) / converted_name(Path(source_path).name, target_ext)
    switched = False

    def is_vba(text: str) -> bool:
        lowered = text.lower()
        return any(marker in lowered for marker in _VBA_MARKERS)

    def fix_content_type(match: re.Match[str]) -> str:
        nonlocal switched
        tag = match.group(0)
        if is_vba(tag):
            return ""
        content_type = re.search(r'ContentType="([^"]+)"', tag)
        if content_type and _OOXML_SOURCE_TYPES.get(content_type.group(1)) == target_ext:
            switched = True
            return tag.replace(content_type.group(1), target_type)
        return tag

    with zipfile.ZipFile(long_path(source_path)) as src, zipfile.ZipFile(
        long_path(output_path), "w", zipfile.ZIP_DEFLATED, allowZip64=True
    ) as dst:
        for info in src.infolist():
            if is_vba(PurePosixPath(info.filename).name):
                continue
            out_info = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            out_info.compress_type = zipfile.ZIP_DEFLATED
            if info.filename == "[Content_Types].xml":
                xml = src.read(info).decode("utf-8-sig")
                xml = re.sub(r"<(?:Override|Default)\b[^>]*/>", fix_content_type, xml)
                dst.writestr(out_info, xml.encode("utf-8"))
            elif info.filename.endswith(".rels"):
                xml = src.read(info).decode("utf-8-sig")
                xml = re.sub(
                    r"<Relationship\b[^>]*/>",
                    lambda m: "" if is_vba(m.group(0)) else m.group(0),
                    xml,
                )
                dst.writestr(out_info, xml.encode("utf-8"))
            else:
                with src.open(info) as part, dst.open(out_info, "w") as out:
                    shutil.copyfileobj(part, out, 1024 * 1024)

    if not switched:
        output_path.unlink(missing_ok=True)
        log(f"  ! {Path(source_path).name} is not a recognised Office Open XML file")
        return None
    log(f"  Repackaged as plain .{target_ext} (macros removed if any)")
    return output_path


def convert_tsv_to_csv(source_path: Path, work_dir: Path, log: Logger | None = None) -> Path | None:
    """Convert a tab-separated file into a comma-separated file."""
    output_path = Path(work_dir) / converted_name(Path(source_path).name, "csv")
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            with open(long_path(source_path), encoding=encoding, newline="") as src, open(
                long_path(output_path), "w", encoding="utf-8-sig", newline=""
            ) as dst:
                writer = csv.writer(dst)
                for row in csv.reader(src, delimiter="\t"):
                    writer.writerow(row)
            return output_path
        except UnicodeDecodeError:
            continue
    return None


class _HTMLText(HTMLParser):
    """Extract readable text (and the page title) from an HTML document."""

    _BLOCK = {
        "p", "div", "br", "li", "tr", "table", "ul", "ol", "hr", "pre", "blockquote",
        "section", "article", "header", "footer", "h1", "h2", "h3", "h4", "h5", "h6",
    }
    _SKIP = {"script", "style", "noscript", "template"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title_parts: list[str] = []
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIP:
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag in self._BLOCK:
            self.parts.append("\n")
        elif tag in ("td", "th"):
            self.parts.append("  ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag == "title":
            self._in_title = False
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._in_title:
            self.title_parts.append(data)
        else:
            self.parts.append(data)

    def result(self) -> tuple[str, str]:
        lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in "".join(self.parts).split("\n")]
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
        title = re.sub(r"\s+", " ", "".join(self.title_parts)).strip()
        return title, text


def _html_to_text(markup: str) -> tuple[str, str]:
    """Return (title, readable text) for an HTML string."""
    parser = _HTMLText()
    parser.feed(markup)
    parser.close()
    return parser.result()


def _decode_bytes(raw: bytes, hint: str | None = None) -> str:
    """Decode text bytes, trying the declared charset first."""
    for encoding in (hint, "utf-8-sig", "cp1252"):
        if not encoding:
            continue
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("latin-1")


def convert_html_to_pdf(source_path: Path, work_dir: Path, log: Logger | None = None) -> Path | None:
    """Render the readable text of an HTML page as a PDF (layout is not kept)."""
    log = log or (lambda _msg: None)
    with open(long_path(source_path), "rb") as handle:
        raw = handle.read()
    charset = re.search(rb"charset=[\"']?([A-Za-z0-9_-]+)", raw[:4096])
    title, text = _html_to_text(_decode_bytes(raw, charset.group(1).decode("ascii") if charset else None))

    output_path = Path(work_dir) / converted_name(Path(source_path).name, "pdf")
    _render_report_pdf(output_path, "Web Page Report", [("Title", title)] if title else [], text, [])
    log("  Rendered page text as PDF (layout not kept)")
    return output_path if output_path.exists() else None


def convert_email_to_pdf(source_path: Path, work_dir: Path, log: Logger | None = None) -> Path | None:
    """Convert a MIME message (.eml, .mhtml/.mht web archive) into a report-style PDF."""
    from email import policy
    from email.parser import BytesParser

    source_path = Path(source_path)
    is_web_archive = source_path.suffix.lower() in (".mhtml", ".mht")
    with open(long_path(source_path), "rb") as handle:
        message = BytesParser(policy=policy.default).parse(handle)

    preference = ("html", "plain") if is_web_archive else ("plain", "html")
    body_part = message.get_body(preferencelist=preference)
    body = ""
    page_title = ""
    if body_part is not None:
        try:
            body = body_part.get_content()
        except (LookupError, ValueError):
            payload = body_part.get_payload(decode=True)
            body = _decode_bytes(payload if isinstance(payload, bytes) else b"", body_part.get_content_charset())
        if body_part.get_content_type() == "text/html":
            page_title, body = _html_to_text(body)

    attachments: list[str] = []
    if not is_web_archive:
        attachments = [part.get_filename() or "(unnamed attachment)" for part in message.iter_attachments()]

    metadata = [
        ("Subject", str(message.get("subject", "") or page_title)),
        ("From", str(message.get("from", "") or "")),
        ("To", str(message.get("to", "") or "")),
        ("Date", str(message.get("date", "") or "")),
    ]
    if is_web_archive:
        metadata = [("Title", page_title or metadata[0][1]), metadata[3],
                    ("Source", str(message.get("snapshot-content-location", "") or ""))]

    output_path = Path(work_dir) / converted_name(source_path.name, "pdf")
    _render_report_pdf(
        output_path,
        "Web Archive Report" if is_web_archive else "Email Message Report",
        metadata,
        body,
        attachments,
    )
    return output_path if output_path.exists() else None


def _find_7za() -> str | None:
    """Locate the bundled 7-Zip command-line extractor, or a system copy."""
    for name in ("7z", "7z.exe", "7za", "7za.exe"):
        found = shutil.which(name)
        if found:
            return found

    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "7z.exe")
    candidates.extend([
        Path(sys.executable).with_name("7z.exe"),
        Path(__file__).resolve().parent.parent / "tools" / "7z-full" / "7z.exe",
        Path(__file__).resolve().parent.parent / "tools" / "7za" / "x64" / "7za.exe",
    ])
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def _safe_extract_with_7za(source_path: Path, dest_dir: Path, log: Logger) -> bool:
    """Safely extract a .7z or .rar archive with the bundled 7-Zip executable."""
    exe = _find_7za()
    if exe is None:
        log("  ! .7z/.rar extraction requires the bundled 7-Zip extractor")
        return False

    dest_dir.mkdir(parents=True, exist_ok=True)
    try:
        completed = subprocess.run(
            [exe, "x", "-y", "-bd", "-bb1", f"-o{dest_dir}", str(source_path)],
            capture_output=True,
            timeout=600,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        log(f"  ! Archive extraction failed ({exc})")
        return False

    if completed.returncode not in (0, 1):
        detail = (completed.stderr or completed.stdout).decode("utf-8", "replace").strip()
        log(f"  ! Archive extraction failed{(': ' + detail) if detail else ''}")
        return False

    root = dest_dir.resolve()
    for child in dest_dir.rglob("*"):
        if child.is_symlink():
            log(f"  ! Unsafe archive link skipped: {child.name}")
            return False
        resolved = child.resolve()
        if resolved != root and root not in resolved.parents:
            log(f"  ! Unsafe archive path skipped: {child.name}")
            return False
    return True
