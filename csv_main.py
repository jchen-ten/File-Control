"""CSV Converter entry point.

Usage:
    python csv_main.py    -> launch the CSV Converter graphical interface
"""

from __future__ import annotations


def main() -> int:
    from filecontrol.csv_gui import launch

    launch()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
