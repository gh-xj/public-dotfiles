#!/usr/bin/env python3
"""Scan Git-visible working-tree files without opening ignored or symlinked content."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def main():
    repo = Path.cwd()
    listed = subprocess.check_output(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"])
    with tempfile.TemporaryDirectory(prefix="public-tree-scan-") as directory:
        copy = Path(directory).resolve()
        for name in sorted(set(listed.split(b"\0")) - {b""}):
            relative = Path(os.fsdecode(name))
            source = repo / relative
            try:
                resolved = source.resolve(strict=True)
            except FileNotFoundError:
                continue  # Tracked files may have been removed in the working tree.
            if resolved != source or not resolved.is_relative_to(repo) or not resolved.is_file():
                continue
            target = copy / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        raise SystemExit(subprocess.run(["gitleaks", "dir", "--redact=100", "--no-banner", copy]).returncode)


if __name__ == "__main__":
    main()
