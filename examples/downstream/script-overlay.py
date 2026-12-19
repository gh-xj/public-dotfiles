"""Synthetic extension layer: load a public script from an injected path and
override one function, without forking it. A documented pattern, not a stable API."""
import importlib.util
import lzma
import os
import sys


def load(path):
    spec = importlib.util.spec_from_file_location("public_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


public = load(sys.argv[1] if len(sys.argv) > 1 else os.environ["PUBLIC_SCRIPT"])
_public_compress = public.compress


def compress(data):  # downstream-only behavior: always pick xz
    _public_compress(data)  # public behavior still runs; downstream result wins
    return "xz", lzma.compress(data)


public.compress = compress
if __name__ == "__main__":
    sys.exit(public.main(sys.argv[2:]))
