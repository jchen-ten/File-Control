"""Compression of allowed files with splitting into multiple archives."""

from __future__ import annotations

import hashlib
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Callable, Sequence

from .config import Config
from .longpath import long_path
from .scanner import FileEntry

Logger = Callable[[str], None]

# Size of read/write blocks (streaming), to avoid loading entire files
# into memory.
_CHUNK = 1024 * 1024

# Windows Explorer's built-in zip reader silently enumerates ZERO items when
# any contained path exceeds the legacy MAX_PATH limit (260 characters), making
# the whole archive appear empty/invalid even though it is perfectly valid.
# We keep every archive-internal path at or below this to stay openable in
# Explorer; other tools (7-Zip, Python, .NET) are unaffected.
_MAX_ARCNAME = 255

# Already-compressed formats: recompressing them is slow for a negligible gain.
# We store them as-is (ZIP_STORED) to greatly speed up archiving.
_ALREADY_COMPRESSED = {
    "zip", "7z", "rar", "gz", "bz2", "xz",
    "pdf", "png", "jpg", "jpeg", "gif", "webp",
    "docx", "xlsx", "pptx", "odt", "ods", "odp",
    "mp3", "mp4", "avi", "mov", "mkv", "m4a", "aac",
}


def _compress_type_for(rel_path: PurePosixPath) -> int:
    ext = PurePosixPath(rel_path).suffix.lstrip(".").lower()
    return zipfile.ZIP_STORED if ext in _ALREADY_COMPRESSED else zipfile.ZIP_DEFLATED


def _arcname_for(rel_path: PurePosixPath, used: set[str]) -> str:
    """Archive-internal name for an entry, shortened if it would break Explorer.

    If the relative path is at or below the Explorer limit it is used as-is.
    Otherwise it is shortened while preserving the top-level folder (for
    grouping), the file extension, and uniqueness (via a short hash of the
    original path).
    """
    name = str(rel_path)
    if len(name) <= _MAX_ARCNAME and name not in used:
        used.add(name)
        return name

    posix = PurePosixPath(rel_path)
    suffix = posix.suffix
    stem = posix.name[: len(posix.name) - len(suffix)] or "file"
    top = f"{posix.parts[0]}/" if len(posix.parts) > 1 else ""
    marker = f"[{hashlib.sha1(name.encode('utf-8')).hexdigest()[:8]}]"

    candidate = f"{top}{marker}_{stem}{suffix}"
    if len(candidate) > _MAX_ARCNAME:
        overflow = len(candidate) - _MAX_ARCNAME
        stem = stem[: max(1, len(stem) - overflow)]
        candidate = f"{top}{marker}_{stem}{suffix}"

    base = candidate
    counter = 1
    while candidate in used:
        candidate = f"{top}{marker}_{counter}_{stem}{suffix}"
        counter += 1
    used.add(candidate)
    return candidate


def pack(
    entries: Sequence[FileEntry],
    archives_dir: Path,
    config: Config,
    log: Logger,
) -> list[Path]:
    """Compress the allowed files into one or more zip archives.

    A new archive is started as soon as adding a file would exceed
    `max_zip_size`. A file larger than the limit is placed alone in its own
    archive.
    """
    if not entries:
        log("No allowed files to compress.")
        return []

    archives_dir.mkdir(parents=True, exist_ok=True)

    created: list[Path] = []
    part = 1
    current_size = 0
    current_zip: zipfile.ZipFile | None = None
    current_final: Path | None = None
    current_temp: Path | None = None

    def open_new() -> None:
        nonlocal part, current_size, current_zip, current_final, current_temp
        current_final = archives_dir / f"{config.archive_prefix}_{part:03d}.zip"
        current_temp = archives_dir / f".{config.archive_prefix}_{part:03d}.zip.tmp"
        if current_temp.exists():
            current_temp.unlink()

        log(f"Creating archive: {current_final.name}")
        current_zip = zipfile.ZipFile(long_path(current_temp), "w", zipfile.ZIP_DEFLATED, allowZip64=True)
        current_size = 0

    def finalize_current() -> None:
        nonlocal current_zip, current_final, current_temp
        if current_zip is None or current_final is None or current_temp is None:
            return

        try:
            current_zip.close()
        finally:
            if current_temp.exists():
                current_temp.replace(current_final)
            created.append(current_final)
            current_zip = None
            current_final = None
            current_temp = None

    total = len(entries)
    used_arcnames: set[str] = set()
    open_new()
    try:
        for index, entry in enumerate(entries, 1):
            if current_size > 0 and current_size + entry.size > config.max_zip_size:
                finalize_current()
                part += 1
                open_new()

            arcname = _arcname_for(entry.rel_path, used_arcnames)
            log(f"  Adding ({index}/{total}): {entry.rel_path} ({entry.size / (1024 * 1024):.1f} MB)")
            if arcname != str(entry.rel_path):
                log(f"    Shortened long path for Windows Explorer compatibility: {arcname}")
            info = zipfile.ZipInfo(arcname)
            info.compress_type = _compress_type_for(entry.rel_path)
            with open(long_path(entry.source_path), "rb") as source, current_zip.open(info, "w") as dest:
                shutil.copyfileobj(source, dest, _CHUNK)
            current_size += entry.size
    except Exception:
        if current_zip is not None:
            try:
                current_zip.close()
            except OSError:
                pass
        if current_temp is not None and current_temp.exists():
            current_temp.unlink()
        if current_final is not None and current_final.exists():
            current_final.unlink()
        raise
    else:
        finalize_current()

    return created
