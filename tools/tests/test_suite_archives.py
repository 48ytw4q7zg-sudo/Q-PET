"""Regression tests for the installer archive boundary; no network or account access."""
from __future__ import annotations

import importlib.util
import io
from pathlib import Path
import tarfile
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "suite" / "extract_archive.py"
SPEC = importlib.util.spec_from_file_location("qpet_extract_archive", SOURCE)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class ArchiveTests(unittest.TestCase):
    def build(self, path: Path, name: str, kind: bytes = tarfile.REGTYPE) -> None:
        with tarfile.open(path, "w:gz") as archive:
            entry = tarfile.TarInfo(name)
            entry.type = kind
            if kind == tarfile.REGTYPE:
                content = b'{"name":"fixture"}'
                entry.size = len(content)
                archive.addfile(entry, io.BytesIO(content))
            else:
                entry.linkname = "../../outside"
                archive.addfile(entry)

    def test_normal_package(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.build(root / "package.tgz", "package/package.json")
            MODULE.extract(root / "package.tgz", root / "result")
            self.assertEqual((root / "result/package/package.json").read_text(), '{"name":"fixture"}')

    def test_traversal_absolute_windows_and_links_rejected(self) -> None:
        for name, kind in [
            ("../outside", tarfile.REGTYPE),
            ("package/../../outside", tarfile.REGTYPE),
            ("package\\..\\..\\outside", tarfile.REGTYPE),
            ("/absolute", tarfile.REGTYPE),
            ("C:/outside", tarfile.REGTYPE),
            ("package/link", tarfile.SYMTYPE),
            ("package/hardlink", tarfile.LNKTYPE),
        ]:
            with self.subTest(name=name, kind=kind), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                self.build(root / "package.tgz", name, kind)
                with self.assertRaises(ValueError):
                    MODULE.extract(root / "package.tgz", root / "result")
                self.assertFalse((root / "outside").exists())
                self.assertEqual(list((root / "result").rglob("*")), [])


if __name__ == "__main__":
    unittest.main()
