#!/usr/bin/env python3
"""Pack files into paste-sized text parts for chat transport, and unpack them."""
import argparse
import base64
import bz2
import hashlib
import io
import lzma
from pathlib import Path, PurePosixPath
import re
import sys
import tarfile

CJK_BASE, BITS = 0x4E00, 14  # 2**14 code points inside CJK Unified Ideographs
HEADER = "BEGIN PASTE-BUNDLE part={i}/{n} enc={enc} comp={comp} bytes={size} sha256={digest}"
FOOTER = "END PASTE-BUNDLE part={i}/{n}"
INSTRUCTIONS = "Decode: save every part to a file, then run: paste-bundle.py decode PART_FILES... --dest DIR"
BLOCK = re.compile(r"BEGIN PASTE-BUNDLE part=(\d+)/(\d+) enc=(\w+) comp=(\w+) bytes=(\d+) sha256=([0-9a-f]{64})\n"
                   r"(?:Decode:[^\n]*\n)?(.*?)\nEND PASTE-BUNDLE part=(\d+)/(\d+)", re.S)


def pack(paths):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name in paths:
            path = Path(name)
            if path.is_absolute() or ".." in path.parts:
                raise SystemExit(f"refusing absolute or parent path: {name}")
            for item in sorted([path, *path.rglob("*")] if path.is_dir() else [path]):
                if item.is_dir() or not item.is_file():
                    continue
                info = tar.gettarinfo(str(item), arcname=PurePosixPath(*item.parts).as_posix())
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                info.mtime = 0
                with item.open("rb") as handle:
                    tar.addfile(info, handle)
    return buffer.getvalue()


def compress(data):
    options = {"bzip2": bz2.compress(data, 9), "xz": lzma.compress(data, preset=9 | lzma.PRESET_EXTREME)}
    name = min(options, key=lambda key: len(options[key]))
    return name, options[name]


def decompress(name, data):
    try:
        return {"bzip2": bz2.decompress, "xz": lzma.decompress}[name](data)
    except KeyError:
        raise SystemExit(f"unknown compression: {name}")


def to_cjk(data):
    value, bits, out = 0, 0, []
    for byte in data:
        value, bits = (value << 8) | byte, bits + 8
        while bits >= BITS:
            bits -= BITS
            out.append(chr(CJK_BASE + (value >> bits)))
            value &= (1 << bits) - 1
    if bits:
        out.append(chr(CJK_BASE + (value << (BITS - bits))))
    return "".join(out)


def from_cjk(text, size):
    value, bits, out = 0, 0, bytearray()
    for char in text:
        code = ord(char) - CJK_BASE
        if not 0 <= code < 1 << BITS:
            raise SystemExit(f"character outside the cjk14 alphabet: {char!r}")
        value, bits = (value << BITS) | code, bits + BITS
        while bits >= 8:
            bits -= 8
            out.append(value >> bits)
            value &= (1 << bits) - 1
    return bytes(out[:size])


def encode(paths, max_chars, enc):
    comp, payload = compress(pack(paths))
    digest = hashlib.sha256(payload).hexdigest()
    body = to_cjk(payload) if enc == "cjk14" else base64.b64encode(payload).decode()
    fields = dict(enc=enc, comp=comp, size=len(payload), digest=digest)
    # Reserve room for the widest header/footer and the first-part instructions.
    overhead = len(HEADER.format(i=9999, n=9999, **fields)) + len(FOOTER.format(i=9999, n=9999)) + len(INSTRUCTIONS) + 4
    room = max_chars - overhead
    if room < 1:
        raise SystemExit("--max-chars is too small for the part header")
    chunks = [body[start:start + room] for start in range(0, len(body), room)] or [""]
    parts = []
    for index, chunk in enumerate(chunks, 1):
        lines = [HEADER.format(i=index, n=len(chunks), **fields)]
        if index == 1:
            lines.append(INSTRUCTIONS)
        lines += [chunk, FOOTER.format(i=index, n=len(chunks))]
        parts.append("\n".join(lines) + "\n")
    return parts


def safe_extract(payload, dest, force):
    dest = dest.resolve()
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:") as tar:
        members = tar.getmembers()
        for member in members:
            target = (dest / member.name).resolve()
            if not (member.isfile() or member.isdir()) or not target.is_relative_to(dest):
                raise SystemExit(f"refusing unsafe archive member: {member.name}")
            if member.isfile() and target.exists() and not force:
                raise SystemExit(f"refusing to overwrite {target} (use --force)")
        dest.mkdir(parents=True, exist_ok=True)
        if hasattr(tarfile, "data_filter"):
            tar.extractall(dest, members=members, filter="data")
        else:
            tar.extractall(dest, members=members)
    return [member.name for member in members if member.isfile()]


def decode(texts, dest, force):
    found = {}
    for text in texts:
        for match in BLOCK.finditer(text):
            index, total, enc, comp, size, digest, body, end_index, end_total = match.groups()
            if (index, total) != (end_index, end_total):
                raise SystemExit(f"part {index}/{total} footer does not match its header")
            key = (int(index), (int(total), enc, comp, int(size), digest))
            if int(index) in {seen[0] for seen in found}:
                raise SystemExit(f"duplicate part {index}/{total}")
            found[key] = "".join(body.split())
    if not found:
        raise SystemExit("no paste-bundle parts found")
    metas = {meta for _, meta in found}
    if len(metas) != 1:
        raise SystemExit("parts belong to different bundles")
    total, enc, comp, size, digest = metas.pop()
    indexes = sorted(index for index, _ in found)
    if indexes != list(range(1, total + 1)):
        missing = sorted(set(range(1, total + 1)) - set(indexes))
        raise SystemExit(f"missing parts: {missing}")
    body = "".join(found[key] for key in sorted(found))
    payload = from_cjk(body, size) if enc == "cjk14" else base64.b64decode(body, validate=True)
    if len(payload) != size or hashlib.sha256(payload).hexdigest() != digest:
        raise SystemExit("bundle is corrupt: size or sha256 mismatch")
    return safe_extract(decompress(comp, payload), dest, force)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    enc = sub.add_parser("encode", help="print paste-sized parts for files or directories")
    enc.add_argument("paths", nargs="+")
    enc.add_argument("--max-chars", type=int, default=20000)
    enc.add_argument("--encoding", choices=("cjk14", "base64"), default="cjk14")
    enc.add_argument("--out-dir", type=Path, help="write part-N.txt files instead of printing")
    dec = sub.add_parser("decode", help="verify and extract parts (files, or stdin when none)")
    dec.add_argument("parts", nargs="*", type=Path)
    dec.add_argument("--dest", type=Path, required=True)
    dec.add_argument("--force", action="store_true", help="overwrite existing files inside --dest")
    args = parser.parse_args(argv)
    if args.command == "encode":
        parts = encode(args.paths, args.max_chars, args.encoding)
        if args.out_dir:
            args.out_dir.mkdir(parents=True, exist_ok=True)
            for index, part in enumerate(parts, 1):
                (args.out_dir / f"part-{index}.txt").write_text(part, encoding="utf-8")
            print(f"wrote {len(parts)} part(s) to {args.out_dir}", file=sys.stderr)
        else:
            sys.stdout.write("\n".join(parts))
        return 0
    texts = [path.read_text(encoding="utf-8") for path in args.parts] or [sys.stdin.read()]
    for name in decode(texts, args.dest, args.force):
        print(name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
