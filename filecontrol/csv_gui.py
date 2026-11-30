"""Standalone Tkinter interface for the CSV Converter."""

from __future__ import annotations

import queue
import threading
from tkinter import (
    Button,
    StringVar,
    Tk,
    filedialog,
    messagebox,
)
from tkinter import ttk
from tkinter.font import Font
from tkinter.scrolledtext import ScrolledText

from .csv_converter import CSVConverter, CSVConversionError


class CSVConverterApp:
    """CSV Converter application window."""

    def __init__(self, root: Tk, parent: ttk.Frame) -> None:
        self.root = root
        self.container = ttk.Frame(parent)

        self.log_queue: "queue.Queue[str]" = queue.Queue()
        self.worker: threading.Thread | None = None
        self.converter: CSVConverter | None = None

        self.input_var = StringVar(value="")
        self.output_format_var = StringVar(value=".csv")
        self.conversion_type_var = StringVar(value="to_csv")

        self._build_ui()
        self.root.after(100, self._drain_log)

    def _build_ui(self) -> None:
        pad = {"padx": 8, "pady": 4}
        main = self.container
        main.configure(padding=10)
        main.pack(fill="both", expand=True)
        main.columnconfigure(1, weight=1)

        row = 0

        title_font = Font(family="Segoe UI", size=14, weight="bold")
        ttk.Label(main, text="CSV File Converter", font=title_font).grid(
            row=row, column=0, columnspan=3, sticky="w", **pad
        )
        row += 1

        ttk.Label(main, text="Conversion type:").grid(row=row, column=0, sticky="w", **pad)
        type_frame = ttk.Frame(main)
        type_frame.grid(row=row, column=1, columnspan=2, sticky="ew", **pad)

        ttk.Radiobutton(
            type_frame,
            text="Convert to CSV",
            variable=self.conversion_type_var,
            value="to_csv",
            command=self._on_type_changed,
        ).pack(side="left", padx=5)

        ttk.Radiobutton(
            type_frame,
            text="Convert from CSV",
            variable=self.conversion_type_var,
            value="from_csv",
            command=self._on_type_changed,
        ).pack(side="left", padx=5)
        row += 1

        ttk.Label(main, text="Input file:").grid(row=row, column=0, sticky="w", **pad)
        ttk.Entry(main, textvariable=self.input_var).grid(row=row, column=1, sticky="ew", **pad)
        ttk.Button(main, text="Browse…", command=self._pick_file).grid(row=row, column=2, sticky="e", **pad)
        row += 1

        self.format_label = ttk.Label(main, text="Output format:")
        self.format_label.grid(row=row, column=0, sticky="w", **pad)

        self.format_frame = ttk.Frame(main)
        self.format_frame.grid(row=row, column=1, columnspan=2, sticky="ew", **pad)

        self.format_combobox = ttk.Combobox(
            self.format_frame,
            textvariable=self.output_format_var,
            state="readonly",
            width=20,
        )
        self.format_combobox.pack(side="left", fill="x", expand=True)

        self.info_label = ttk.Label(main, text="", foreground="gray", wraplength=600)
        self.info_label.grid(row=row, column=0, columnspan=3, sticky="w", **pad)

        self._update_format_options()
        row += 1

        actions = ttk.Frame(main)
        actions.grid(row=row, column=0, columnspan=3, sticky="ew", **pad)

        bold_font = Font(family="Segoe UI", size=11, weight="bold")
        self.convert_button = Button(
            actions,
            text="Convert",
            command=self._convert,
            font=bold_font,
            bg="#0078D4",
            fg="white",
            padx=16,
            pady=8,
            relief="raised",
            bd=2,
            cursor="hand2",
            activebackground="#005A9E",
            activeforeground="white",
        )
        self.convert_button.pack(side="left")

        self.progress = ttk.Progressbar(actions, mode="indeterminate")
        self.progress.pack(side="left", fill="x", expand=True, padx=10)
        row += 1

        ttk.Label(main, text="Log:").grid(row=row, column=0, sticky="w", padx=8)
        row += 1

        self.log_widget = ScrolledText(main, height=12, state="disabled", wrap="word")
        self.log_widget.grid(row=row, column=0, columnspan=3, sticky="nsew", padx=8, pady=(0, 8))
        main.rowconfigure(row, weight=1)

    def _on_type_changed(self) -> None:
        self._update_format_options()
        self._clear_log()
        self.input_var.set("")

    def _update_format_options(self) -> None:
        if self.conversion_type_var.get() == "to_csv":
            self.format_label.grid_remove()
            self.format_frame.grid_remove()
            supported = ", ".join(CSVConverter.SUPPORTED_INPUT_FORMATS.keys())
            self.info_label.config(text=f"Supported input formats: {supported}")
        else:
            self.format_label.grid()
            self.format_frame.grid()
            self.format_combobox["values"] = tuple(CSVConverter.SUPPORTED_OUTPUT_FORMATS.keys())
            self.output_format_var.set(".xlsx")
            self.info_label.config(text="Input must be a CSV file")

    def _pick_file(self) -> None:
        if self.conversion_type_var.get() == "to_csv":
            filetypes = [
                (
                    "All supported",
                    (
                        "*.csv", "*.xlsx", "*.xls", "*.xlsm", "*.xlsb",
                        "*.xltx", "*.xltm", "*.xlt", "*.ods", "*.tsv",
                        "*.txt", "*.json", "*.pdf",
                    ),
                ),
                ("CSV files", "*.csv"),
                (
                    "Spreadsheet files",
                    ("*.xlsx", "*.xls", "*.xlsm", "*.xlsb", "*.xltx", "*.xltm", "*.xlt", "*.ods", "*.tsv", "*.txt"),
                ),
                ("PDF files", "*.pdf"),
                ("JSON files", "*.json"),
                ("Text files", ("*.txt", "*.tsv")),
                ("All files", "*.*"),
            ]
            title = "Choose a file to convert to CSV"
        else:
            filetypes = [("CSV files", "*.csv"), ("All files", "*.*")]
            title = "Choose a CSV file to convert"

        path = filedialog.askopenfilename(title=title, filetypes=filetypes)
        if path:
            self.input_var.set(path)

    def _convert(self) -> None:
        if self.worker and self.worker.is_alive():
            return

        input_file = self.input_var.get().strip()
        if not input_file:
            messagebox.showwarning("Missing input", "Select a file to convert.")
            return

        self._clear_log()
        self.convert_button.config(state="disabled")
        self.progress.start(12)

        if self.conversion_type_var.get() == "to_csv":
            self.worker = threading.Thread(
                target=self._worker_to_csv,
                args=(input_file,),
                daemon=True,
            )
        else:
            output_format = self.output_format_var.get()
            self.worker = threading.Thread(
                target=self._worker_from_csv,
                args=(input_file, output_format),
                daemon=True,
            )

        self.worker.start()

    def _worker_to_csv(self, input_file: str) -> None:
        try:
            self.converter = CSVConverter(log=self.log_queue.put)
            output_file = self.converter.convert_to_csv(input_file)
            self.log_queue.put("\nConversion successful!")
            self.log_queue.put(f"Output file: {output_file}")
        except CSVConversionError as exc:
            self.log_queue.put(f"ERROR: {exc}")
        except Exception as exc:  # noqa: BLE001
            self.log_queue.put(f"ERROR: Unexpected error: {exc}")
        finally:
            self.log_queue.put("__DONE__")

    def _worker_from_csv(self, csv_file: str, output_format: str) -> None:
        try:
            self.converter = CSVConverter(log=self.log_queue.put)
            output_file = self.converter.convert_csv_to_format(csv_file, output_format)
            self.log_queue.put("\nConversion successful!")
            self.log_queue.put(f"Output file: {output_file}")
        except CSVConversionError as exc:
            self.log_queue.put(f"ERROR: {exc}")
        except Exception as exc:  # noqa: BLE001
            self.log_queue.put(f"ERROR: Unexpected error: {exc}")
        finally:
            self.log_queue.put("__DONE__")

    def _drain_log(self) -> None:
        try:
            while True:
                message = self.log_queue.get_nowait()
                if message == "__DONE__":
                    self._close_conversion()
                else:
                    self._log(message)
        except queue.Empty:
            pass
        self.root.after(100, self._drain_log)

    def _log(self, message: str) -> None:
        self.log_widget.config(state="normal")
        self.log_widget.insert("end", message + "\n")
        self.log_widget.see("end")
        self.log_widget.config(state="disabled")

    def _clear_log(self) -> None:
        self.log_widget.config(state="normal")
        self.log_widget.delete("1.0", "end")
        self.log_widget.config(state="disabled")

    def _close_conversion(self) -> None:
        self.progress.stop()
        self.convert_button.config(state="normal")
        self.converter = None


def launch(initial_path: str | None = None) -> None:
    """Launch the standalone CSV Converter application."""
    root = Tk()
    root.title("CSV Converter")
    root.geometry("820x680")
    root.minsize(720, 560)

    app = CSVConverterApp(root, root)
    app.container.pack(fill="both", expand=True)

    root.mainloop()
