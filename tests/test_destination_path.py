import shutil
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from unittest.mock import patch
import zipfile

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
        self.assertEqual(target_for("archive.7z", {"zip"}), "zip")
        self.assertEqual(target_for("archive.rar", {"zip"}), "zip")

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


class ScanConversionFlowTests(unittest.TestCase):
    def _run(self, root: Path, config: Config):
        from filecontrol.processor import ProcessSession

        session = ProcessSession(root / "input", root / "out", config)
        try:
            session.analyze()
            report = (root / "out" / "rejects_report.csv").read_text(encoding="utf-8-sig")
            return session, report
        finally:
            session.close()

    def test_tar_gz_is_converted_and_reported(self) -> None:
        import tarfile

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "input").mkdir()
            payload = root / "payload.txt"
            payload.write_text("some useful content", encoding="utf-8")
            with tarfile.open(root / "input" / "bundle.tar.gz", "w:gz") as archive:
                archive.add(payload, arcname="payload.txt")

            session, report = self._run(root, Config(allowed_extensions=["zip", "txt"]))

            self.assertEqual([str(e.rel_path) for e in session.accepted], ["bundle.zip"])
            self.assertEqual(session.summary.converted_files, 1)
            self.assertIn("Converted;bundle.tar.gz;gz", report)
            self.assertIn("bundle.zip", report)

    def test_converted_pdf_too_large_is_then_compressed(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "input").mkdir()
            (root / "input" / "mail.msg").write_bytes(b"x" * 100)

            def fake_convert(source, target, work_dir, log):
                out = Path(work_dir) / "mail.pdf"
                out.write_bytes(b"%PDF" + b"0" * 4000)
                return out

            def fake_compress(source_pdf, output_pdf, max_size_mb, log):
                Path(output_pdf).write_bytes(b"%PDF" + b"0" * 100)
                return Path(output_pdf), True

            config = Config(allowed_extensions=["pdf"], max_file_size_mb=0.002)
            with patch("filecontrol.processor.convert_file", side_effect=fake_convert), \
                 patch("filecontrol.processor.compress_pdf_under_size", side_effect=fake_compress):
                session, report = self._run(root, config)

            self.assertEqual([str(e.rel_path) for e in session.accepted], ["mail.pdf"])
            self.assertEqual(session.summary.converted_files, 1)
            self.assertEqual(session.summary.compressed_files, 1)
            self.assertIn("Converted + Compressed;mail.msg;msg", report)

    def test_failed_conversion_is_rejected_with_reason(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "input").mkdir()
            (root / "input" / "doc.docm").write_bytes(b"x" * 100)

            with patch("filecontrol.processor.convert_file", return_value=None):
                session, report = self._run(root, Config(allowed_extensions=["docx"]))

            self.assertEqual(len(session.rejected), 1)
            self.assertTrue((root / "out" / "rejected" / "doc.docm").exists())
            self.assertIn("Rejected;doc.docm", report)
            self.assertIn("conversion to .docx failed", report)

    def test_opendocument_is_not_converted(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "input").mkdir()
            (root / "input" / "doc.odt").write_bytes(b"x" * 100)

            session, report = self._run(root, Config(allowed_extensions=["docx"]))

            self.assertEqual(session.summary.converted_files, 0)
            self.assertEqual(len(session.rejected), 1)
            self.assertIn("Rejected;doc.odt", report)
            self.assertNotIn("conversion to", report)

    def test_tar_path_traversal_is_blocked(self) -> None:
        import io
        import tarfile

        from filecontrol.converter import convert_archive_to_zip

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            evil = root / "evil.tar.gz"
            with tarfile.open(evil, "w:gz") as archive:
                info = tarfile.TarInfo("../escape.txt")
                info.size = 4
                archive.addfile(info, io.BytesIO(b"evil"))
            work = root / "work"
            work.mkdir()

            self.assertIsNone(convert_archive_to_zip(evil, work))
            self.assertFalse((root / "escape.txt").exists())


class PythonConverterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.work = self.root / "work"
        self.work.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_xlsm_becomes_macro_free_xlsx(self) -> None:
        import zipfile

        from filecontrol.converter import convert_file

        source = self.root / "book.xlsm"
        with zipfile.ZipFile(source, "w") as package:
            package.writestr(
                "[Content_Types].xml",
                '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="bin" ContentType="application/vnd.ms-office.vbaProject"/>'
                '<Override PartName="/xl/workbook.xml" '
                'ContentType="application/vnd.ms-excel.sheet.macroEnabled.main+xml"/></Types>',
            )
            package.writestr(
                "xl/_rels/workbook.xml.rels",
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="x/worksheet" Target="worksheets/sheet1.xml"/>'
                '<Relationship Id="rId9" Type="x/vbaProject" Target="vbaProject.bin"/></Relationships>',
            )
            package.writestr("xl/workbook.xml", "<workbook/>")
            package.writestr("xl/vbaProject.bin", b"macro")

        result = convert_file(source, "xlsx", self.work)

        self.assertIsNotNone(result)
        self.assertEqual(result.name, "book.xlsx")
        with zipfile.ZipFile(result) as package:
            names = package.namelist()
            types = package.read("[Content_Types].xml").decode()
            rels = package.read("xl/_rels/workbook.xml.rels").decode()
        self.assertNotIn("xl/vbaProject.bin", names)
        self.assertIn("spreadsheetml.sheet.main+xml", types)
        self.assertNotIn("vbaProject", types)
        self.assertNotIn("vbaProject", rels)
        self.assertIn("worksheets/sheet1.xml", rels)

    def test_tsv_becomes_csv(self) -> None:
        from filecontrol.converter import convert_file

        source = self.root / "data.tsv"
        source.write_text("Name\tCity\nAlpha\tParis, FR\n", encoding="utf-8")

        result = convert_file(source, "csv", self.work)

        self.assertEqual(result.read_bytes().decode("utf-8-sig"), 'Name,City\r\nAlpha,"Paris, FR"\r\n')

    def test_eml_and_html_become_pdf(self) -> None:
        try:
            import pypdf
            import reportlab  # noqa: F401
        except ImportError:
            self.skipTest("PDF dependencies are not installed")

        from filecontrol.converter import convert_file

        eml = self.root / "mail.eml"
        eml.write_bytes(
            b"Subject: Tender update\r\nFrom: a@example.com\r\nTo: b@example.com\r\n"
            b"Content-Type: text/plain; charset=utf-8\r\n\r\nPlease review <the> offer.\r\n"
        )
        page = self.root / "page.html"
        page.write_text(
            "<html><head><title>Spec</title><script>var x=1;</script></head>"
            "<body><h1>Scope</h1><p>Steel &amp; concrete</p></body></html>",
            encoding="utf-8",
        )

        for source, expected in ((eml, ["Tender update", "Please review <the> offer."]),
                                 (page, ["Spec", "Steel & concrete"])):
            result = convert_file(source, "pdf", self.work / source.stem)
            self.assertIsNotNone(result, source.name)
            text = "\n".join(p.extract_text() or "" for p in pypdf.PdfReader(str(result)).pages)
            for snippet in expected:
                self.assertIn(snippet, text)
            self.assertNotIn("var x", text)

    def test_libreoffice_only_formats_are_not_offered(self) -> None:
        from filecontrol.converter import target_for

        for name in ("doc.odt", "sheet.ods", "slides.odp", "text.rtf", "old.doc", "book.xlsb"):
            self.assertEqual(target_for(name, {"docx", "xlsx", "pptx", "pdf"}), "", name)

    def test_7z_is_converted_to_zip(self) -> None:
        import subprocess

        from filecontrol.converter import _find_7za, convert_file

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            payload = root / "payload.txt"
            payload.write_text("some 7z content", encoding="utf-8")
            archive = root / "bundle.7z"
            extractor = _find_7za()
            if extractor is None:
                self.skipTest("The 7-Zip test extractor is unavailable")
            completed = subprocess.run(
                [extractor, "a", "-t7z", str(archive), str(payload)],
                capture_output=True,
                check=False,
            )
            if completed.returncode != 0:
                self.skipTest("The 7-Zip test extractor cannot create a fixture")

            work = root / "work"
            work.mkdir()
            result = convert_file(archive, "zip", work)

            self.assertIsNotNone(result)
            with zipfile.ZipFile(result) as zip_out:
                self.assertIn("payload.txt", zip_out.namelist())

    def test_rar_conversion_uses_bundled_extractor(self) -> None:
        import subprocess

        from filecontrol.converter import convert_file

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "bundle.rar"
            source.write_bytes(b"fake rar test")
            work = root / "work"
            work.mkdir()

            def fake_run(command, **kwargs):
                dest_arg = next(a for a in command if a.startswith("-o"))
                dest = Path(dest_arg[2:])
                (dest / "payload.txt").write_text("rar content", encoding="utf-8")
                return subprocess.CompletedProcess(command, 0, b"", b"")

            with patch("filecontrol.converter._find_7za", return_value="7za.exe"), \
                 patch("filecontrol.converter.subprocess.run", side_effect=fake_run):
                result = convert_file(source, "zip", work)

            self.assertIsNotNone(result)
            with zipfile.ZipFile(result) as zip_out:
                self.assertIn("payload.txt", zip_out.namelist())


if __name__ == "__main__":
    unittest.main()
