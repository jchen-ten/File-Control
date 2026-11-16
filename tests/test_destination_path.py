import unittest
from pathlib import Path

from filecontrol.processor import default_output_dir, resolve_output_dir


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


if __name__ == "__main__":
    unittest.main()
