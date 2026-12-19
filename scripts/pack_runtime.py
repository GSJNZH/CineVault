#!/usr/bin/env python3
"""Pack the PyInstaller onedir output into a single deflate ZIP for the Rust launcher.

Usage: python scripts/pack_runtime.py <source_dir> <output_zip>

The archive stores paths relative to <source_dir> (e.g. CineVault.exe,
_internal/...). Entries are sorted and use a fixed timestamp so repeated builds
of identical inputs produce identical bytes.
"""

from __future__ import annotations

import os
import sys
import zipfile
from pathlib import Path


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: pack_runtime.py <source_dir> <output_zip>", file=sys.stderr)
        return 2
    src = Path(argv[1]).resolve()
    dst = Path(argv[2]).resolve()
    if not (src / "CineVault.exe").is_file():
        print(f"error: {src / 'CineVault.exe'} not found (PyInstaller --onedir output missing)", file=sys.stderr)
        return 1
    files: list[tuple[str, Path]] = []
    for root, dirs, names in os.walk(src):
        dirs.sort()
        for name in sorted(names):
            p = Path(root) / name
            rel = p.relative_to(src).as_posix()
            files.append((rel, p))
    files.sort(key=lambda item: item[0])
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".tmp")
    total = 0
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rel, p in files:
            zi = zipfile.ZipInfo(rel, date_time=(2024, 1, 1, 0, 0, 0))
            zi.external_attr = 0o644 << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            data = p.read_bytes()
            total += len(data)
            zf.writestr(zi, data)
    os.replace(tmp, dst)
    print(f"packed {len(files)} files, {total / 1048576:.1f} MB raw -> {dst.stat().st_size / 1048576:.1f} MB zip")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
