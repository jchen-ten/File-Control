import shutil
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from unittest.mock import patch

from filecontrol.config import Config
from filecontrol.packer import pack
from filecontrol.processor import default_output_dir, resolve_output_dir
from filecontrol.scanner import FileEntry


class DestinationPathTests(unittest.TestCase):
    def test_default_output_dir_uses_same_parent_and_new_suffix_for_zip(self) -> None:
        result = default_output_dir("C:/data/project.zip")
        self.assertEqual(result, Path("C:/data/project_NEW"))

    def test_default_output_dir_uses_same_parent_and_new_suffix_for_folder(self) -> None:
        result = default_output_dir("C:/data/project")
        self.assertEqual(result, Path("C:/data/project_NEW"))

    def test_custom_output_dir_overrides_default(self) -> None:
        result = resolve_output_dir("C:/data/project.zip", "C:/other/output")
        self.assertEqual(result, Path("C:/other/output"))

    def test_archive_formats_map_to_zip_when_supported(self) -> None:
        from filecontrol.converter import target_for

        self.assertEqual(target_for("report.tar.gz", {"zip"}), "zip")
        self.assertEqual(target_for("archive.gz", {"zip"}), "zip")
        self.assertEqual(target_for("data.bz2", {"zip"}), "zip")
        self.assertEqual(target_for("data.xz", {"zip"}), "zip")
        self.assertEqual(target_for("archive.7z", {"zip"}), "")
        self.assertEqual(target_for("archive.rar", {"zip"}), "")

    def test_pack_does_not_publish_invalid_archive_when_write_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source_dir = root / "source"
            archives_dir = root / "archives"
            source_dir.mkdir()
            archives_dir.mkdir()

            input_path = source_dir / "alpha.txt"
            input_path.write_text("hello world", encoding="utf-8")

            entries = [
                FileEntry(
                    source_path=input_path,
                    rel_path=PurePosixPath("alpha.txt"),
                    size=input_path.stat().st_size,
                    allowed=True,
                )
            ]
            config = Config(max_zip_size_mb=1, archive_prefix="archive")

            original_copy = shutil.copyfileobj

            def flaky_copy(src, dst, length=1024 * 1024):
                raise OSError("simulated write failure")

            with patch("filecontrol.packer.shutil.copyfileobj", side_effect=flaky_copy):
                with self.assertRaises(OSError):
                    pack(entries, archives_dir, config, lambda _: None)

            final_zip = archives_dir / "archive_001.zip"
            self.assertFalse(final_zip.exists(), "invalid archive should not be published")

    def test_pdf_to_csv_extracts_text_and_table_rows(self) -> None:
        try:
            import pdfplumber  # noqa: F401
        except ImportError:
            self.skipTest("pdfplumber is not installed")

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            pdf_path = root / "sample.pdf"

            try:
                from reportlab.pdfgen import canvas
            except ImportError:
                self.skipTest("reportlab is not installed")

            from filecontrol.csv_converter import CSVConverter

            writer = canvas.Canvas(str(pdf_path))
            writer.drawString(72, 720, "Tender Summary")
            writer.line(72, 680, 540, 680)
            writer.line(72, 680, 72, 620)
            writer.line(72, 620, 540, 620)
            writer.line(540, 680, 540, 620)
            writer.line(72, 650, 540, 650)
            writer.line(306, 680, 306, 620)
            writer.drawString(82, 660, "Item")
            writer.drawString(316, 660, "Amount")
            writer.drawString(82, 630, "Concrete")
            writer.drawString(316, 630, "125.50")
            writer.save()

            csv_path = CSVConverter().convert_to_csv(str(pdf_path))
            content = Path(csv_path).read_text(encoding="utf-8")

            self.assertIn("Tender Summary", content)
            self.assertIn("Item,Amount", content)
            self.assertIn("Concrete,125.50", content)

    def test_csv_to_pdf_creates_pdf_file(self) -> None:
        try:
            import reportlab  # noqa: F401
            import pypdf
        except ImportError:
            self.skipTest("PDF dependencies are not installed")

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            csv_path = root / "sample.csv"
            csv_path.write_text("Item,Amount\nConcrete,125.50\nSteel,80.00\n", encoding="utf-8")

            from filecontrol.csv_converter import CSVConverter

            pdf_path = CSVConverter().convert_csv_to_format(str(csv_path), ".pdf")
            pdf = Path(pdf_path)

            self.assertTrue(pdf.exists())
            self.assertGreater(pdf.stat().st_size, 0)

            reader = pypdf.PdfReader(str(pdf))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
            self.assertIn("CSV Data Report", text)
            self.assertIn("Concrete", text)

    def test_supported_sheet_format_allowlists_include_requested_formats(self) -> None:
        from filecontrol.csv_converter import CSVConverter

        required_sheets = {
            ".tsv", ".xlsx", ".xls", ".xlsm", ".xlsb",
            ".xltx", ".xltm", ".xlt", ".ods", ".txt",
        }
        self.assertTrue(required_sheets.issubset(set(CSVConverter.SUPPORTED_INPUT_FORMATS)))
        self.assertTrue(required_sheets.issubset(set(CSVConverter.SUPPORTED_OUTPUT_FORMATS)))

    def test_csv_to_tsv_and_txt(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            csv_path = root / "sample.csv"
            csv_path.write_text("Name,Value\nAlpha,123\n", encoding="utf-8")

            from filecontrol.csv_converter import CSVConverter

            converter = CSVConverter()
            tsv_path = converter.convert_csv_to_format(str(csv_path), ".tsv")
            txt_path = converter.convert_csv_to_format(str(csv_path), ".txt")

            self.assertEqual(Path(tsv_path).read_text(encoding="utf-8"), "Name\tValue\nAlpha\t123\n")
            self.assertEqual(Path(txt_path).read_text(encoding="utf-8"), "Name,Value\nAlpha,123\n")


if __name__ == "__main__":
    unittest.main()
