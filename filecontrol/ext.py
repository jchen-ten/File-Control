"""Extension utilities for File Control."""

from __future__ import annotations

import shutil
import subprocess
import importlib.util
from pathlib import Path
from typing import Callable, Iterable

Logger = Callable[[str], None]

_MB = 1024 * 1024


def _find_ghostscript() -> str | None:
    """Return the Ghostscript executable path if available on PATH."""
    for candidate in ("gswin64c", "gswin32c", "gs"):
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
    return None


def has_pypdf() -> bool:
    """Return True when pypdf is importable."""
    return importlib.util.find_spec("pypdf") is not None


def available_pdf_compression_backends() -> list[str]:
    """List available compression backends for diagnostics/logging."""
    backends: list[str] = []
    if _find_ghostscript():
        backends.append("ghostscript")
    if has_pypdf():
        backends.append("pypdf")
    return backends


def _compression_profiles() -> Iterable[str]:
    """Profiles ordered from light to aggressive compression."""
    return ("/default", "/ebook", "/screen")


def _compress_with_pypdf(source: Path, destination: Path) -> tuple[Path, int] | None:
    """Try a pure-Python PDF rewrite/compression using pypdf if installed."""
    if not has_pypdf():
        return None
    try:
        from pypdf import PdfReader, PdfWriter  # type: ignore
    except Exception:
        return None

    reader = PdfReader(str(source))
    writer = PdfWriter()
    for page in reader.pages:
        try:
            page.compress_content_streams()
        except Exception:
            pass
        writer.add_page(page)

    writer.add_metadata({})
    with destination.open("wb") as handle:
        writer.write(handle)

    return destination, destination.stat().st_size


def compress_pdf_under_size(
    source_pdf: str | Path,
    output_pdf: str | Path | None = None,
    max_size_mb: float = 50.0,
    log: Logger | None = None,
) -> tuple[Path, bool]:
    """Compress a PDF and try to keep it under ``max_size_mb``.

    Returns:
        Tuple ``(output_path, reached_target)`` where ``reached_target`` is
        ``True`` when the resulting file size is <= ``max_size_mb``.

    Raises:
        FileNotFoundError: Source file does not exist.
        ValueError: Input is not a .pdf file.
        RuntimeError: Ghostscript is missing or compression failed.
    """
    src = Path(source_pdf)
    if not src.exists() or not src.is_file():
        raise FileNotFoundError(f"PDF not found: {src}")
    if src.suffix.lower() != ".pdf":
        raise ValueError(f"Expected a PDF file, got: {src.name}")
    if max_size_mb <= 0:
        raise ValueError("max_size_mb must be > 0")

    max_bytes = int(max_size_mb * _MB)
    destination = Path(output_pdf) if output_pdf else src.with_name(f"{src.stem}_compressed.pdf")
    destination.parent.mkdir(parents=True, exist_ok=True)

    original_size = src.stat().st_size
    if original_size <= max_bytes:
        if log:
            log(f"Source PDF already under {max_size_mb:.1f} MB. Copying unchanged.")
        shutil.copy2(src, destination)
        return destination, True

    best_path: Path | None = None
    best_size = original_size

    gs = _find_ghostscript()
    if not gs:
        fallback = _compress_with_pypdf(src, destination)
        if fallback is None:
            raise RuntimeError(
                "PDF compression requires Ghostscript on PATH or the optional pypdf package."
            )
        _, size = fallback
        if log:
            log(
                f"pypdf fallback: {size / _MB:.2f} MB "
                f"(target <= {max_size_mb:.2f} MB)"
            )
        return destination, size <= max_bytes

    tmp_path = destination.with_suffix(destination.suffix + ".tmp")

    for profile in _compression_profiles():
        if tmp_path.exists():
            tmp_path.unlink()

        command = [
            gs,
            "-sDEVICE=pdfwrite",
            "-dCompatibilityLevel=1.4",
            f"-dPDFSETTINGS={profile}",
            "-dNOPAUSE",
            "-dQUIET",
            "-dBATCH",
            f"-sOutputFile={str(tmp_path)}",
            str(src),
        ]

        run = subprocess.run(command, capture_output=True, text=True)
        if run.returncode != 0:
            continue
        if not tmp_path.exists() or tmp_path.stat().st_size == 0:
            continue

        candidate_size = tmp_path.stat().st_size
        if log:
            log(
                f"Profile {profile}: "
                f"{candidate_size / _MB:.2f} MB (target <= {max_size_mb:.2f} MB)"
            )

        if candidate_size < best_size:
            if best_path and best_path.exists():
                best_path.unlink()
            best_path = destination.with_name(f"{destination.stem}{profile.replace('/', '_')}.pdf")
            if best_path.exists():
                best_path.unlink()
            tmp_path.replace(best_path)
            best_size = candidate_size
        else:
            tmp_path.unlink(missing_ok=True)

        if candidate_size <= max_bytes:
            break

    tmp_path.unlink(missing_ok=True)

    if best_path is None or not best_path.exists():
        fallback = _compress_with_pypdf(src, destination)
        if fallback is None:
            raise RuntimeError("Failed to compress PDF with available Ghostscript profiles.")
        _, size = fallback
        return destination, size <= max_bytes

    if destination.exists():
        destination.unlink()
    best_path.replace(destination)

    return destination, best_size <= max_bytes