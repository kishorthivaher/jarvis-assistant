
"""Tests for JARVIS safe local file operations."""

import unittest
import tempfile

from pathlib import Path

from tools.files import (
    list_files,
    read_file,
    _get_safe_path,
)


class FileToolsTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.allowed_directory = Path(self.temp_dir.name)

        (self.allowed_directory / "hello.txt").write_text(
            "Hello Boss!",
            encoding="utf-8"
        )

        (self.allowed_directory / "folder").mkdir()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_list_files_success(self):
        result = list_files(".", self.allowed_directory)

        self.assertTrue(result["success"])

        names = {item["name"] for item in result["files"]}

        self.assertIn("hello.txt", names)
        self.assertIn("folder", names)

    def test_list_files_missing_directory(self):
        result = list_files(
            "missing",
            self.allowed_directory
        )

        self.assertFalse(result["success"])

    def test_read_file_success(self):
        result = read_file(
            "hello.txt",
            self.allowed_directory
        )

        self.assertTrue(result["success"])
        self.assertEqual(result["content"], "Hello Boss!")

    def test_read_missing_file(self):
        result = read_file(
            "missing.txt",
            self.allowed_directory
        )

        self.assertFalse(result["success"])

    def test_block_path_traversal(self):
        with self.assertRaises(ValueError):
            _get_safe_path(
                "../outside.txt",
                self.allowed_directory
            )

    def test_read_file_too_large(self):
        large_file = self.allowed_directory / "large.txt"

        large_file.write_bytes(b"x" * 1_000_001)

        result = read_file(
            "large.txt",
            self.allowed_directory
        )

        self.assertFalse(result["success"])
        self.assertEqual(result["message"], "File is too large.")

    def test_unsupported_file_encoding(self):
        invalid_file = self.allowed_directory / "invalid.txt"

        invalid_file.write_bytes(b"\xff\xfe\xff")

        result = read_file(
            "invalid.txt",
            self.allowed_directory
        )

        self.assertFalse(result["success"])
        self.assertEqual(
            result["message"],
            "Unsupported file encoding."
        )

    def test_block_absolute_path_outside_directory(self):
        with self.assertRaises(ValueError):
            _get_safe_path(
                str(Path(self.temp_dir.name).parent / "outside.txt"),
                self.allowed_directory
            )


if __name__ == "__main__":
    unittest.main()
