"""Orchestration: scan, sorting of rejected files, and compression."""

from __future__ import annotations

import csv
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable

from .config import Config
from .converter import convert_file, converted_name
from .ext import available_pdf_compression_backends, compress_pdf_under_size
from .longpath import long_path, remove_tree
from .packer import pack
from .scanner import FileEntry, safe_extract, scan

Logger = Callable[[str], None]


def default_output_dir(input_path: str | Path) -> Path:
    """Default output folder: same location as the input, suffixed with `_NEW`.

    - Folder `C:/data/project`     -> `C:/data/project_NEW`
    - Zip    `C:/data/project.zip` -> `C:/data/project_NEW`
    """
    input_path = Path(input_path)
    base_name = input_path.stem if input_path.suffix.lower() == ".zip" else input_path.name
    return input_path.parent / f"{base_name}_NEW"


def resolve_output_dir(input_path: str | Path, output_path: str | Path | None = None) -> Path:
    """Resolve the destination directory, using the default sibling folder when none is supplied."""
    if output_path is None or str(output_path).strip() == "":
        return default_output_dir(input_path)
    return Path(output_path).expanduser()


@dataclass
class Summary:
    """Result of a complete processing run."""

    total_files: int = 0
    accepted_files: int = 0
    rejected_files: int = 0
    converted_files: int = 0
    compressed_files: int = 0
    accepted_size: int = 0
    rejected_size: int = 0
    archives: list[Path] = field(default_factory=list)
    rejected_dir: Path | None = None
    report_path: Path | None = None

    def as_text(self) -> str:
        mb = 1024 * 1024
        lines = [
            "----- Summary -----",
            f"Files scanned      : {self.total_files}",
            f"Allowed files      : {self.accepted_files} ({self.accepted_size / mb:.1f} MB)",
            f"Converted files    : {self.converted_files}",
            f"Compressed PDFs    : {self.compressed_files}",
            f"Rejected files     : {self.rejected_files} ({self.rejected_size / mb:.1f} MB)",
            f"Archives created   : {len(self.archives)}",
        ]
        for archive in self.archives:
            size = archive.stat().st_size / mb if archive.exists() else 0
            lines.append(f"  - {archive.name} ({size:.1f} MB)")
        if self.rejected_dir and self.rejected_files:
            lines.append(f"Rejected folder    : {self.rejected_dir}")
        if self.report_path:
            lines.append(f"Report             : {self.report_path}")
        return "\n".join(lines)


def process(
    input_path: str | Path,
    output_dir: str | Path,
    config: Config,
    log: Logger | None = None,
) -> Summary:
    """Process a folder or a zip in a single pass (analyze + compress).

    Kept for compatibility. For a two-step flow (analyze then confirmation),
    use `ProcessSession`.
    """
    with ProcessSession(input_path, output_dir, config, log) as session:
        session.analyze()
        session.create_archives()
        return session.summary


class ProcessSession:
    """Two-step processing: `analyze()` then `create_archives()`.

    The temporary folder (zip extraction, conversions) stays alive between the
    two steps and is only cleaned up when `close()` is called.
    The original input is never modified.
    """

    def __init__(
        self,
        input_path: str | Path,
        output_dir: str | Path,
        config: Config,
        log: Logger | None = None,
    ) -> None:
        self.input_path = Path(input_path)
        self.output_dir = Path(output_dir)
        self.config = config
        self.log = log or (lambda _msg: None)

        self.rejected_dir = self.output_dir / "rejected"
        self.archives_dir = self.output_dir / "archives"
        self.summary = Summary(rejected_dir=self.rejected_dir)
        self.accepted: list[FileEntry] = []
        self.rejected: list[FileEntry] = []
        self.transformed: list[FileEntry] = []  # converted and/or compressed, accepted

        self._tmp: Path | None = None
        self._analyzed = False

    # ------------------------------------------------------------ Step 1
    def analyze(self) -> Summary:
        """Step 1: scan, convert if possible, and list the rejected files.

        Copies unsupported files into `rejected/` and writes the CSV report.
        Does not create any archive.
        """
        if self._analyzed:
            return self.summary
        if not self.input_path.exists():
            raise FileNotFoundError(f"Input not found: {self.input_path}")

        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._tmp = Path(tempfile.mkdtemp(prefix="filecontrol_"))

        if self.input_path.is_file() and self.input_path.suffix.lower() == ".zip":
            self.log(f"Extracting input archive: {self.input_path.name}")
            root = self._tmp / "input"
            try:
                safe_extract(self.input_path, root)
            except (zipfile.BadZipFile, ValueError, RuntimeError) as exc:
                raise ValueError(f"Cannot extract input archive: {exc}") from exc
        elif self.input_path.is_dir():
            root = self.input_path
        else:
            raise ValueError("The input must be a folder or a .zip file")

        self.log("Analyzing files...")
        if self.config.compress_oversized_pdfs:
            backends = available_pdf_compression_backends()
            if backends:
                self.log(f"PDF oversize compression enabled (backend: {', '.join(backends)}).")
            else:
                self.log(
                    "PDF oversize compression enabled, but no backend available "
                    "(Ghostscript or pypdf). Oversized PDFs will be rejected."
                )
        else:
            self.log("PDF oversize compression disabled.")

        entries = list(scan(root, self._tmp, self.config, self.log))
        self.summary.total_files = len(entries)

        convert_dir = self._tmp / "conversions"
        convert_enabled = self.config.convert_unsupported

        for original in entries:
            entry = original
            notes: list[str] = []

            # Step A: convert any format supported by converter.py.
            if not entry.allowed and entry.convert_to and convert_enabled and not entry.blocked:
                converted = _try_convert(entry, convert_dir, self.config, self.log)
                if converted is None:
                    notes.append(f"conversion to .{entry.convert_to} failed")
                else:
                    entry = converted
                    if not entry.allowed:
                        notes.append(entry.reason)

            # Step B: compress oversized PDFs (original or freshly converted).
            if not entry.allowed:
                skip_reason = _pdf_compression_skip_reason(entry, self.config)
                if skip_reason is not None:
                    self.log(f"Skipping PDF compression for {entry.rel_path}: {skip_reason}")

            if not entry.allowed and _can_try_pdf_compression(entry, self.config):
                compressed = _try_compress_pdf(entry, convert_dir, self.config, self.log)
                if compressed is None:
                    notes.append("PDF compression could not reach the size limit")
                else:
                    entry = compressed

            # Step C: route to the zip or to rejected/.
            if entry.allowed:
                self.accepted.append(entry)
                self.summary.accepted_files += 1
                self.summary.accepted_size += entry.size
                if entry.actions:
                    self.transformed.append(entry)
                    if any(a.startswith("converted") for a in entry.actions):
                        self.summary.converted_files += 1
                    if any(a.startswith("compressed") for a in entry.actions):
                        self.summary.compressed_files += 1
            else:
                # Always reject the ORIGINAL file, with the full history in the reason.
                if notes:
                    original.reason = " ; ".join([original.reason, *notes]) if original.reason else " ; ".join(notes)
                self.rejected.append(original)
                self.summary.rejected_files += 1
                self.summary.rejected_size += original.size
                _copy_rejected(original, self.rejected_dir, self.log)

        if self.rejected or self.transformed:
            self.summary.report_path = _write_report(
                self.rejected, self.transformed, self.output_dir, self.log
            )

        self._analyzed = True
        self.log("Analysis complete.")
        return self.summary

    def rejected_listing(self) -> str:
        """Readable list of unsupported files (format or size)."""
        if not self.rejected:
            return "No unsupported files."
        mb = 1024 * 1024
        lines = [f"Unsupported files ({len(self.rejected)}):"]
        for entry in self.rejected:
            lines.append(f"  - {entry.rel_path} ({entry.size / mb:.1f} MB): {entry.reason}")
        return "\n".join(lines)

    # ------------------------------------------------------------ Step 2
    def create_archives(self) -> Summary:
        """Step 2: compress the allowed files into one or more archives."""
        if not self._analyzed:
            raise RuntimeError("Call analyze() before create_archives().")
        self.summary.archives = pack(self.accepted, self.archives_dir, self.config, self.log)
        self.log("Compression complete.")
        return self.summary

    # ------------------------------------------------------------ Cleanup
    def close(self) -> None:
        """Remove the temporary folder."""
        if self._tmp is not None:
            try:
                remove_tree(self._tmp)
            except OSError as exc:
                self.log(f"Warning: incomplete cleanup of the temporary folder ({exc})")
            self._tmp = None

    def __enter__(self) -> "ProcessSession":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def _try_convert(
    entry: FileEntry,
    convert_dir: Path,
    config: Config,
    log: Logger,
) -> FileEntry | None:
    """Try to convert a rejected file into an allowed format.

    Returns the converted FileEntry (accepted, or rejected if still too large
    so that a PDF can still be compressed afterwards), or None on failure.
    """
    source_ext = PurePosixPath(entry.rel_path).suffix.lstrip(".").lower()
    log(f"Converting: {entry.rel_path} (.{source_ext} -> .{entry.convert_to})")
    convert_dir.mkdir(parents=True, exist_ok=True)
    work_dir = Path(tempfile.mkdtemp(dir=convert_dir))

    try:
        converted_path = convert_file(entry.source_path, entry.convert_to, work_dir, log)
    except Exception as exc:  # noqa: BLE001 - one bad file must not abort the scan
        log(f"  ! Conversion failed ({exc})")
        return None
    if converted_path is None:
        log("  ! Conversion failed, file rejected")
        return None

    new_rel = entry.rel_path.with_name(converted_name(entry.rel_path.name, entry.convert_to))
    new_size = converted_path.stat().st_size
    action = f"converted .{source_ext} -> .{entry.convert_to}"
    converted = FileEntry(
        source_path=converted_path,
        rel_path=new_rel,
        size=new_size,
        allowed=True,
        reason=action,
        original_rel_path=entry.rel_path,
        original_size=entry.size,
        actions=[action],
    )
    if new_size > config.max_file_size:
        converted.allowed = False
        converted.reason = (
            f"{action} but size {new_size / (1024 * 1024):.1f} MB > limit {config.max_file_size_mb} MB"
        )
        log(f"  ! Converted file too large ({new_size / (1024 * 1024):.1f} MB)")
        return converted

    log(f"  -> Converted to {new_rel.name}")
    return converted


def _can_try_pdf_compression(entry: FileEntry, config: Config) -> bool:
    """Return True when a rejected entry is an oversized PDF we can try to shrink."""
    if not config.compress_oversized_pdfs or entry.blocked:
        return False

    ext = PurePosixPath(entry.rel_path).suffix.lower()
    if ext != ".pdf":
        return False

    # Keep behavior predictable: only try to repair size-only rejections for
    # formats that are otherwise allowed.
    allowed_exts = config.normalized_extensions
    if allowed_exts and "pdf" not in allowed_exts:
        return False

    return entry.size > config.max_file_size


def _pdf_compression_skip_reason(entry: FileEntry, config: Config) -> str | None:
    """Return a human-readable reason when oversized PDF compression is skipped."""
    ext = PurePosixPath(entry.rel_path).suffix.lower()
    if ext != ".pdf":
        return None
    if entry.size <= config.max_file_size:
        return None
    if not config.compress_oversized_pdfs:
        return "feature disabled in settings"
    allowed_exts = config.normalized_extensions
    if allowed_exts and "pdf" not in allowed_exts:
        return "PDF format is not in allowed formats"
    return None


def _try_compress_pdf(
    entry: FileEntry,
    convert_dir: Path,
    config: Config,
    log: Logger,
) -> FileEntry | None:
    """Try to compress an oversized PDF below the configured max file size."""
    convert_dir.mkdir(parents=True, exist_ok=True)
    # Unique work folder per file: two PDFs with the same name in different
    # folders must not overwrite each other.
    work_dir = Path(tempfile.mkdtemp(dir=convert_dir))
    output_path = work_dir / f"{PurePosixPath(entry.rel_path).stem}_compressed.pdf"
    log(
        f"Trying PDF compression: {entry.rel_path} "
        f"({entry.size / (1024 * 1024):.1f} MB -> <= {config.max_file_size_mb:.1f} MB)"
    )
    try:
        compressed_path, under_limit = compress_pdf_under_size(
            source_pdf=entry.source_path,
            output_pdf=output_path,
            max_size_mb=config.max_file_size_mb,
            log=log,
        )
    except Exception as exc:
        log(
            "  ! PDF compression failed "
            f"({exc}) - install Ghostscript or rebuild with pypdf included."
        )
        return None

    new_size = compressed_path.stat().st_size
    if not under_limit or new_size > config.max_file_size:
        log(f"  ! Compressed PDF still too large ({new_size / (1024 * 1024):.1f} MB), rejected")
        return None

    log(f"  -> PDF compressed successfully ({new_size / (1024 * 1024):.1f} MB)")
    action = (
        f"compressed PDF {entry.size / (1024 * 1024):.1f} MB -> {new_size / (1024 * 1024):.1f} MB"
    )
    return FileEntry(
        source_path=compressed_path,
        rel_path=entry.rel_path,
        size=new_size,
        allowed=True,
        reason=action,
        original_rel_path=entry.original_rel_path or entry.rel_path,
        original_size=entry.original_size if entry.original_size is not None else entry.size,
        actions=[*entry.actions, action],
    )


def _copy_rejected(entry: FileEntry, rejected_dir: Path, log: Logger) -> None:
    destination = rejected_dir / Path(*entry.rel_path.parts)
    Path(long_path(destination.parent)).mkdir(parents=True, exist_ok=True)
    with open(long_path(entry.source_path), "rb") as source, open(long_path(destination), "wb") as target:
        shutil.copyfileobj(source, target)
    log(f"Rejected: {entry.rel_path} ({entry.reason})")


def _csv_safe(value: object) -> object:
    """Neutralize spreadsheet formula injection in text cells (e.g. file names)."""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _split_rel(rel: PurePosixPath) -> tuple[str, str, str]:
    """Return (file name, extension, parent folder) for a relative path."""
    posix = PurePosixPath(rel)
    ext = posix.suffix.lstrip(".").lower() or "(no extension)"
    parent = str(posix.parent)
    return posix.name, ext, "" if parent == "." else parent


def _write_report(
    rejected: list[FileEntry],
    transformed: list[FileEntry],
    output_dir: Path,
    log: Logger,
) -> Path:
    """Write a CSV report of rejected files and of converted/compressed files."""
    mb = 1024 * 1024
    report_path = output_dir / "rejects_report.csv"
    with report_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow([
            "Status",
            "File name",
            "Format",
            "Size (MB)",
            "Size (bytes)",
            "Original path",
            "New file name",
            "New format",
            "New size (MB)",
            "Details",
        ])

        for entry in transformed:
            original_rel = entry.original_rel_path or entry.rel_path
            original_size = entry.original_size if entry.original_size is not None else entry.size
            name, ext, origin = _split_rel(original_rel)
            new_name, new_ext, _ = _split_rel(entry.rel_path)
            labels = []
            if any(a.startswith("converted") for a in entry.actions):
                labels.append("Converted")
            if any(a.startswith("compressed") for a in entry.actions):
                labels.append("Compressed")
            writer.writerow([_csv_safe(v) for v in (
                " + ".join(labels),
                name,
                ext,
                f"{original_size / mb:.3f}",
                original_size,
                origin,
                new_name,
                new_ext,
                f"{entry.size / mb:.3f}",
                " ; ".join(entry.actions) + " ; included in zip",
            )])

        for entry in rejected:
            name, ext, origin = _split_rel(entry.rel_path)
            writer.writerow([_csv_safe(v) for v in (
                "Rejected",
                name,
                ext,
                f"{entry.size / mb:.3f}",
                entry.size,
                origin,
                "",
                "",
                "",
                entry.reason,
            )])
    log(f"Report written: {report_path.name}")
    return report_path
