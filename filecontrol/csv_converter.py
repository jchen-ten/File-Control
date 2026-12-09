"""CSV conversion utilities for File Control."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

# Common Windows locations for LibreOffice/OpenOffice.
_SOFFICE_CANDIDATES = (
    r"C:\Program Files\LibreOffice\program\soffice.exe",
    r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    r"C:\Program Files\OpenOffice\program\soffice.exe",
    r"C:\Program Files (x86)\OpenOffice\program\soffice.exe",
    r"C:\Program Files\OpenOffice 4\program\soffice.exe",
    r"C:\Program Files (x86)\OpenOffice 4\program\soffice.exe",
)


def _find_soffice() -> str | None:
    """Locate the ``soffice`` executable (LibreOffice/OpenOffice), or None."""
    import shutil

    for name in ("soffice", "soffice.exe"):
        found = shutil.which(name)
        if found:
            return found
    for candidate in _SOFFICE_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    return None


class CSVConversionError(Exception):
    """Base exception for CSV conversion operations."""

    pass


class CSVConverter:
    """Handle conversions between CSV and other file formats."""

    SUPPORTED_INPUT_FORMATS = {
        ".csv": "CSV File",
        ".xlsx": "Excel Workbook",
        ".xls": "Excel 97-2003 Workbook",
        ".xlsm": "Excel Macro-Enabled Workbook",
        ".xlsb": "Excel Binary Workbook",
        ".xltx": "Excel Template",
        ".xltm": "Macro-Enabled Excel Template",
        ".xlt": "Legacy Excel Template",
        ".json": "JSON File",
        ".txt": "Text File (comma/tab-delimited)",
        ".tsv": "Tab-Separated Values",
        ".ods": "LibreOffice Spreadsheet",
        ".pdf": "PDF Document",
    }

    SUPPORTED_OUTPUT_FORMATS = {
        ".csv": "CSV File",
        ".xlsx": "Excel Workbook",
        ".xls": "Excel 97-2003 Workbook",
        ".xlsm": "Excel Macro-Enabled Workbook",
        ".xlsb": "Excel Binary Workbook",
        ".xltx": "Excel Template",
        ".xltm": "Macro-Enabled Excel Template",
        ".xlt": "Legacy Excel Template",
        ".tsv": "Tab-Separated Values",
        ".txt": "Text File (comma/tab-delimited)",
        ".ods": "LibreOffice Spreadsheet",
        ".json": "JSON File",
        ".pdf": "PDF File",
    }

    def __init__(self, log: Callable[[str], None] | None = None) -> None:
        """Initialize converter with optional logging function."""
        self.log = log or (lambda msg: None)

    def _log(self, message: str) -> None:
        """Internal logging method."""
        self.log(message)

    def convert_to_csv(self, input_file: str, output_file: str | None = None) -> str:
        """
        Convert a file to CSV format.
        
        Args:
            input_file: Path to input file
            output_file: Path to output CSV file (optional, auto-generated if not provided)
            
        Returns:
            Path to the created CSV file
            
        Raises:
            CSVConversionError: If conversion fails
        """
        input_path = Path(input_file)
        
        if not input_path.exists():
            raise CSVConversionError(f"Input file not found: {input_file}")
        
        file_ext = input_path.suffix.lower()
        
        if file_ext not in self.SUPPORTED_INPUT_FORMATS:
            raise CSVConversionError(
                f"Unsupported input format: {file_ext}. "
                f"Supported formats: {', '.join(self.SUPPORTED_INPUT_FORMATS.keys())}"
            )
        
        if output_file is None:
            output_file = str(input_path.with_suffix(".csv"))
        
        self._log(f"Converting {input_path.name} to CSV...")
        
        try:
            if file_ext == ".csv":
                # If already CSV, just copy
                self._copy_file(input_file, output_file)
            elif file_ext in (".xlsx", ".xls", ".xlsm", ".xlsb", ".xltx", ".xltm", ".xlt", ".ods"):
                self._sheet_to_csv(input_file, output_file)
            elif file_ext == ".pdf":
                self._pdf_to_csv(input_file, output_file)
            elif file_ext == ".json":
                self._json_to_csv(input_file, output_file)
            elif file_ext in (".txt", ".tsv"):
                self._text_to_csv(input_file, output_file)
            else:
                raise CSVConversionError(f"Unsupported format: {file_ext}")
            
            self._log(f"Successfully converted to CSV: {output_file}")
            return output_file
            
        except CSVConversionError:
            raise
        except Exception as e:
            raise CSVConversionError(f"Conversion failed: {str(e)}") from e

    def convert_csv_to_format(self, csv_file: str, output_format: str, output_file: str | None = None) -> str:
        """
        Convert a CSV file to another format.
        
        Args:
            csv_file: Path to input CSV file
            output_format: Output format ('.xlsx', '.pdf', '.csv')
            output_file: Path to output file (optional, auto-generated if not provided)
            
        Returns:
            Path to the created file
            
        Raises:
            CSVConversionError: If conversion fails
        """
        input_path = Path(csv_file)
        
        if not input_path.exists():
            raise CSVConversionError(f"Input file not found: {csv_file}")
        
        if input_path.suffix.lower() != ".csv":
            raise CSVConversionError(f"Input file must be CSV format, got {input_path.suffix}")
        
        if output_format not in self.SUPPORTED_OUTPUT_FORMATS:
            raise CSVConversionError(
                f"Unsupported output format: {output_format}. "
                f"Supported formats: {', '.join(self.SUPPORTED_OUTPUT_FORMATS.keys())}"
            )
        
        if output_file is None:
            output_file = str(input_path.with_suffix(output_format))
        
        self._log(f"Converting CSV to {output_format.upper()[1:]}...")
        
        try:
            if output_format == ".csv":
                # If already CSV, just copy
                self._copy_file(csv_file, output_file)
            elif output_format in (
                ".xlsx", ".xls", ".xlsm", ".xlsb", ".xltx", ".xltm", ".xlt", ".ods",
                ".tsv", ".txt",
            ):
                self._csv_to_sheet(csv_file, output_format, output_file)
            elif output_format == ".json":
                self._csv_to_json(csv_file, output_file)
            elif output_format == ".pdf":
                self._csv_to_pdf(csv_file, output_file)
            else:
                raise CSVConversionError(f"Unsupported output format: {output_format}")
            
            self._log(f"Successfully converted to {output_format.upper()[1:]}: {output_file}")
            return output_file
            
        except CSVConversionError:
            raise
        except Exception as e:
            raise CSVConversionError(f"Conversion failed: {str(e)}") from e

    # ================================================================ Helpers

    def _copy_file(self, src: str, dst: str) -> None:
        """Copy a file."""
        import shutil
        shutil.copy2(src, dst)

    def _sheet_to_csv(self, sheet_file: str, csv_file: str) -> None:
        """Convert spreadsheet formats to CSV, preferring openpyxl for modern Excel files."""
        source_suffix = Path(sheet_file).suffix.lower()

        if source_suffix in (".xlsx", ".xlsm", ".xltx", ".xltm"):
            try:
                import openpyxl
            except ImportError:
                openpyxl = None

            if openpyxl is not None:
                workbook = openpyxl.load_workbook(sheet_file, data_only=True, read_only=True)
                try:
                    worksheet = workbook.active
                    if worksheet is None:
                        raise CSVConversionError("Spreadsheet has no active worksheet")
                    with open(csv_file, "w", newline="", encoding="utf-8") as f:
                        writer = csv.writer(f)
                        for row in worksheet.iter_rows(values_only=True):
                            writer.writerow(row)
                    return
                finally:
                    workbook.close()

        self._libreoffice_convert(sheet_file, ".csv", csv_file)

    def _csv_to_sheet(self, csv_file: str, output_format: str, output_file: str) -> None:
        """Convert CSV data to spreadsheet formats."""
        if output_format in (".tsv", ".txt"):
            delimiter = "\t" if output_format == ".tsv" else ","
            with open(csv_file, "r", encoding="utf-8-sig", newline="") as src:
                rows = list(csv.reader(src))
            with open(output_file, "w", encoding="utf-8", newline="") as dst:
                writer = csv.writer(dst, delimiter=delimiter)
                writer.writerows(rows)
            return

        if output_format in (".xlsx", ".xlsm", ".xltx", ".xltm"):
            try:
                import openpyxl
            except ImportError as exc:
                raise CSVConversionError(
                    "openpyxl library required for Excel support. Install it with: pip install openpyxl"
                ) from exc

            workbook = openpyxl.Workbook()
            ws = workbook.active
            if ws is None:
                workbook.close()
                raise CSVConversionError("Could not create Excel worksheet")

            for row in data:
                ws.append(row)

            workbook.save(output_file)
            workbook.close()
            return

        self._libreoffice_convert(csv_file, output_format, output_file)

    def _libreoffice_convert(self, source_file: str, target_format: str, output_file: str) -> None:
        """Convert between spreadsheet formats using LibreOffice headless mode."""
        soffice = _find_soffice()
        if not soffice:
            raise CSVConversionError(
                "LibreOffice is required for this spreadsheet format. "
                "Install LibreOffice and ensure soffice is on PATH or in a standard Program Files location."
            )

        import shutil
        import subprocess
        import tempfile

        target_format = target_format.lower()
        source_path = Path(source_file)

        filter_names = {
            ".csv": "Text - txt - csv (StarCalc):44,34,76,1,,0,false,true,true,false",
            ".xls": "MS Excel 97",
            ".xlsb": "Calc MS Excel 2007 Binary",
            ".ods": "calc8",
            ".xlt": "MS Excel 97 Vorlage",
            ".xltx": "Calc MS Excel 2007 XML Template",
            ".xltm": "Calc MS Excel 2007 VBA XML Template",
        }

        with tempfile.TemporaryDirectory(prefix="csv_converter_") as temp_dir:
            command = [
                soffice,
                "--headless",
                "--convert-to",
                f"{target_format.lstrip('.')}:{filter_names[target_format]}" if target_format in filter_names else target_format.lstrip('.'),
                "--outdir",
                temp_dir,
                str(source_path),
            ]
            try:
                completed = subprocess.run(command, capture_output=True, text=True, timeout=120, check=False)
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise CSVConversionError(f"LibreOffice conversion failed: {exc}") from exc

            if completed.returncode != 0:
                detail = (completed.stderr or completed.stdout).strip()
                raise CSVConversionError(f"LibreOffice conversion failed{': ' + detail if detail else ''}")

            converted_candidates = list(Path(temp_dir).glob("*"))
            if target_format == ".csv":
                converted_candidates = [p for p in converted_candidates if p.suffix.lower() == ".csv"]

            if not converted_candidates:
                raise CSVConversionError("LibreOffice did not create the converted output")

            shutil.move(str(converted_candidates[0]), output_file)

    def _json_to_csv(self, json_file: str, csv_file: str) -> None:
        """Convert JSON file to CSV."""
        import json
        
        with open(json_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        
        # Assume data is a list of dictionaries
        if not isinstance(data, list):
            if isinstance(data, dict):
                data = [data]
            else:
                raise CSVConversionError("JSON must be an object or array of objects")
        
        if not data:
            raise CSVConversionError("JSON data is empty")
        
        # Get headers from first record
        headers = list(data[0].keys()) if isinstance(data[0], dict) else None
        
        with open(csv_file, "w", newline="", encoding="utf-8") as f:
            if headers:
                writer = csv.DictWriter(f, fieldnames=headers)
                writer.writeheader()
                writer.writerows(data)
            else:
                writer = csv.writer(f)
                for record in data:
                    writer.writerow([record] if not isinstance(record, (list, tuple)) else record)

    def _text_to_csv(self, text_file: str, csv_file: str) -> None:
        """Convert tab/comma-delimited text file to CSV."""
        import shutil
        # For TXT/TSV files, we'll try to normalize them to CSV
        with open(text_file, "r", encoding="utf-8") as f:
            content = f.read()
        
        # Detect delimiter (tab or comma)
        lines = content.split("\n")
        delimiter = "\t" if any("\t" in line for line in lines) else ","
        
        # Read and write as CSV
        with open(text_file, "r", encoding="utf-8", newline="") as infile:
            reader = csv.reader(infile, delimiter=delimiter)
            with open(csv_file, "w", encoding="utf-8", newline="") as outfile:
                writer = csv.writer(outfile)
                writer.writerows(reader)

    def _csv_to_excel(self, csv_file: str, excel_file: str) -> None:
        """Convert CSV file to Excel using openpyxl."""
        try:
            import openpyxl
            from openpyxl.utils.dataframe import dataframe_to_rows
        except ImportError:
            raise CSVConversionError(
                "openpyxl library required for Excel support. "
                "Install it with: pip install openpyxl"
            )
        
        # Read CSV
        data = []
        with open(csv_file, "r", encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            data = list(reader)
        
        # Write to Excel
        wb = openpyxl.Workbook()
        ws = wb.active
        
        for row in data:
            ws.append(row)
        
        wb.save(excel_file)
        wb.close()

    def _csv_to_json(self, csv_file: str, json_file: str) -> None:
        """Convert CSV file to JSON."""
        import json

        with open(csv_file, "r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            rows = list(reader)

        if not reader.fieldnames:
            raise CSVConversionError("CSV file must contain a header row for JSON conversion")

        with open(json_file, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=2)

    def _csv_to_pdf(self, csv_file: str, pdf_file: str) -> None:
        """Convert CSV data to a readable, paginated PDF table."""
        try:
            from reportlab.lib import colors, pagesizes
            from reportlab.lib.styles import getSampleStyleSheet
            from reportlab.lib.units import inch
            from reportlab.platypus import (
                SimpleDocTemplate,
                Table,
                TableStyle,
                Paragraph,
                Spacer,
            )
        except ImportError as exc:
            raise CSVConversionError(
                "reportlab library required for PDF support. "
                "Install it with: pip install reportlab"
            ) from exc

        with open(csv_file, "r", encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            data = list(reader)

        if not data:
            raise CSVConversionError("CSV file is empty")

        styles = getSampleStyleSheet()
        page_width, page_height = pagesizes.landscape(pagesizes.letter)
        doc = SimpleDocTemplate(
            pdf_file,
            pagesize=(page_width, page_height),
            rightMargin=36,
            leftMargin=36,
            topMargin=36,
            bottomMargin=36,
        )

        column_count = max((len(row) for row in data), default=0)
        if column_count == 0:
            raise CSVConversionError("CSV file has no columns")

        normalized_rows = [row + [""] * (column_count - len(row)) for row in data]
        usable_width = page_width - 72
        column_width = usable_width / column_count

        table_data: list[list[Paragraph]] = []
        for row_index, row in enumerate(normalized_rows):
            style = styles["Heading4"] if row_index == 0 else styles["BodyText"]
            table_data.append([
                Paragraph(str(value).replace("\n", "<br/>"), style)
                for value in row
            ])

        table = Table(
            table_data,
            repeatRows=1,
            colWidths=[column_width] * column_count,
            hAlign="LEFT",
        )
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#4472C4")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ALIGN", (0, 0), (-1, -1), "LEFT"),
            ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("LEADING", (0, 0), (-1, -1), 10),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#D9E2F3")]),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ]))

        story = [
            Paragraph("CSV Data Report", styles["Title"]),
            Spacer(1, 0.2 * inch),
            table,
        ]
        doc.build(story)

    def _pdf_to_csv(self, pdf_file: str, csv_file: str) -> None:
        """Extract PDF text and detected tables into a structured CSV file."""
        try:
            import pdfplumber
        except ImportError as exc:
            raise CSVConversionError(
                "pdfplumber library required for PDF support. "
                "Install it with: pip install pdfplumber"
            ) from exc

        rows: list[list[str]] = []
        found_table = False

        try:
            with pdfplumber.open(pdf_file) as pdf:
                for page_number, page in enumerate(pdf.pages, start=1):
                    tables = page.find_tables()
                    position = 0

                    for table in sorted(tables, key=lambda item: item.bbox[1]):
                        table_top = table.bbox[1]
                        table_bottom = table.bbox[3]

                        if table_top > position:
                            rows.extend(self._pdf_text_rows(page.crop((0, position, page.width, table_top))))

                        extracted = table.extract()
                        if extracted:
                            found_table = True
                            for row in extracted:
                                rows.append(["" if value is None else str(value).replace("\n", " ").strip() for value in row])

                        position = max(position, table_bottom)

                    if position < page.height:
                        rows.extend(self._pdf_text_rows(page.crop((0, position, page.width, page.height))))

                    if page_number < len(pdf.pages):
                        rows.append([])
        except CSVConversionError:
            raise
        except Exception as exc:
            raise CSVConversionError(f"Could not read PDF file: {exc}") from exc

        if not rows:
            raise CSVConversionError("PDF data is empty or contains no extractable text")

        with open(csv_file, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerows(rows)

        if not found_table:
            self._log("No bordered tables detected; extracted PDF text into single-line rows.")

    def _pdf_text_rows(self, region) -> list[list[str]]:
        """Convert text outside detected tables into one CSV field per line."""
        text = region.extract_text(layout=False)
        if not text:
            return []

        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return [[line] for line in lines]
