#!/usr/bin/env python3
"""Round-trip and failure cases for scripts/paste-bundle.py with synthetic data."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile

sys.dont_write_bytecode = True
root = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("paste_bundle", root / "scripts/paste-bundle.py")
bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bundle)


def fails(call, text):
    try:
        call()
    except SystemExit as error:
        assert text in str(error), (text, error)
        return
    raise AssertionError(f"expected failure containing {text!r}")


with tempfile.TemporaryDirectory(prefix="paste-bundle-") as tmp:
    base = Path(tmp)
    src = base / "src"
    (src / "sub").mkdir(parents=True)
    (src / "a.txt").write_text("plain ascii\n" * 50)
    (src / "sub/cjk.md").write_text("示例文本，用于往返测试。\n" * 40, encoding="utf-8")
    (src / "blob.bin").write_bytes(os.urandom(6000) + bytes(range(256)))
    os.chdir(base)
    expected = {name: (src / name).read_bytes() for name in ("a.txt", "sub/cjk.md", "blob.bin")}
    for enc in ("cjk14", "base64"):
        parts = bundle.encode(["src"], 2000, enc)
        assert len(parts) > 1 and all(len(part) <= 2000 for part in parts), [len(p) for p in parts]
        assert "Decode:" in parts[0] and "Decode:" not in parts[1]
        dest = base / f"out-{enc}"
        names = bundle.decode(list(reversed(parts)), dest, False)
        assert sorted(names) == sorted(f"src/{name}" for name in expected), names
        for name, data in expected.items():
            assert (dest / "src" / name).read_bytes() == data
        # Single part, default size.
        assert len(bundle.encode(["src/a.txt"], 20000, enc)) == 1
        fails(lambda: bundle.decode(parts, dest, False), "refusing to overwrite")
        bundle.decode(parts, dest, True)
        fails(lambda: bundle.decode(parts[:1] + parts[2:], base / "x", False), "missing parts")
        fails(lambda: bundle.decode(parts + parts[:1], base / "x", False), "duplicate part")
        bad = list(parts)
        flip = bad[1].splitlines()[1]
        bad[1] = bad[1].replace(flip[:5], "AAAAA" if enc == "base64" else "一一一一一", 1)
        fails(lambda: bundle.decode(bad, base / "x", False), "corrupt")
        assert not (base / "x").exists()
    # Empty file and path safety.
    (base / "empty").write_text("")
    assert bundle.decode(bundle.encode(["empty"], 20000, "cjk14"), base / "out-empty", False) == ["empty"]
    fails(lambda: bundle.encode(["../x"], 20000, "cjk14"), "refusing absolute or parent")
    fails(lambda: bundle.encode(["src"], 10, "cjk14"), "too small")
    import io, tarfile
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        info = tarfile.TarInfo("../escape.txt")
        info.size = 1
        tar.addfile(info, io.BytesIO(b"x"))
    fails(lambda: bundle.safe_extract(raw.getvalue(), base / "safe", True), "unsafe archive member")
    assert not (base / "escape.txt").exists()
print("paste-bundle: ascii, CJK, binary round trips and corruption/missing/duplicate/escape cases passed")
