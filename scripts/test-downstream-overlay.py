#!/usr/bin/env python3
"""Temp-copy test for examples/downstream/script-overlay.py (path injection + one override)."""
import importlib.util
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
root = Path(__file__).resolve().parent.parent
public_src = root / "scripts/paste-bundle.py"
overlay_src = root / "examples/downstream/script-overlay.py"


@unittest.skipUnless(public_src.exists() and overlay_src.exists(), "public source unavailable")
class OverlayTest(unittest.TestCase):
    def test_override_applies_to_temp_copy(self):
        with tempfile.TemporaryDirectory(prefix="overlay-") as tmp:
            copy = Path(tmp) / "public-copy.py"
            shutil.copy(public_src, copy)
            sys.argv = ["overlay", str(copy)]
            spec = importlib.util.spec_from_file_location("overlay", overlay_src)
            overlay = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(overlay)
            self.assertEqual(Path(overlay.public.__file__).resolve(), copy.resolve())
            name, _ = overlay.public.compress(b"abc" * 1000)
            self.assertEqual(name, "xz")  # overridden
            self.assertIn(overlay.public.decompress("xz", overlay.public.compress(b"x")[1]), (b"x",))


if __name__ == "__main__":
    unittest.main()
