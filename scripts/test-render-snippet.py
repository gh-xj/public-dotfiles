#!/usr/bin/env python3
"""Synthetic-fixture tests for render-snippet.py; PNG output only when Pillow exists."""
import importlib.util
from pathlib import Path
import tempfile

spec = importlib.util.spec_from_file_location("render_snippet", Path(__file__).with_name("render-snippet.py"))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

assert module.parse_lines("2,4-5", 6) == {2, 4, 5}
for bad in ("0", "7", "3-2"):
    try:
        module.parse_lines(bad, 6)
    except ValueError:
        pass
    else:
        raise AssertionError(f"accepted bad highlight {bad}")

rows = module.wrap("abcdefghij\nxy", 4)
assert rows == [(1, "abcd"), (None, "efgh"), (None, "ij"), (2, "xy")], rows
cjk = module.wrap("你好世界", 4)  # two columns per character
assert cjk == [(1, "你好"), (None, "世界")], cjk

try:
    import PIL  # noqa: F401
except ImportError:
    print("render-snippet pure tests passed (Pillow absent: PNG render skipped)")
else:
    font = "/System/Library/Fonts/Menlo.ttc"
    if Path(font).exists():
        with tempfile.TemporaryDirectory() as tmp:
            source, out = Path(tmp, "s.txt"), Path(tmp, "o.png")
            source.write_text("alpha\nbeta 你好\n", encoding="utf-8")
            module.main([str(source), str(out), "--title", "demo", "--highlight", "2"])
            assert out.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    print("render-snippet tests passed")
