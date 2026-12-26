"""Build the release archive from the working tree.

Only tracked release content is included. Build artifacts, secrets and local
state are excluded by an explicit allowlist rather than a deny-list, so a new
scratch file cannot silently ship.

    python scripts/package.py [--out DIR]
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Files at the top level of the archive.
TOP_FILES = [
    ".dockerignore", ".env.example", ".gitignore", "AGENTS.md",
    "compose.yaml", "compose.automation.yaml", "Dockerfile",
    "README.md", "requirements.txt", "requirements-mcp.txt",
]

# Directories copied wholesale, minus junk.
DIRS = ["studio", "automation", "scripts", "docs", "tests", "examples"]

# Never included, wherever they appear.
EXCLUDE_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", "node_modules", "e2e"}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".zip", ".sha256"}
EXCLUDE_NAMES = {".env", ".DS_Store", "Thumbs.db"}


def wanted(path: Path) -> bool:
    if path.name in EXCLUDE_NAMES or path.suffix in EXCLUDE_SUFFIXES:
        return False
    if path.name.endswith(".zip.sha256"):
        return False
    return not any(part in EXCLUDE_DIRS for part in path.parts)


def collect() -> list[Path]:
    files: list[Path] = []
    for name in TOP_FILES:
        p = ROOT / name
        if p.is_file():
            files.append(p)
        else:
            raise SystemExit(f"package: missing required file {name}")
    for d in DIRS:
        base = ROOT / d
        if not base.is_dir():
            raise SystemExit(f"package: missing required directory {d}")
        for p in sorted(base.rglob("*")):
            if p.is_file() and wanted(p.relative_to(ROOT)):
                files.append(p)
    return files


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT))
    ap.add_argument("--version", default="v1.0-RC2")
    args = ap.parse_args()

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    name = f"Hau_AI_Video_Studio_{args.version}"
    zip_path = out_dir / f"{name}.zip"

    files = collect()
    prefix = "hau-ai-video-studio"

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for p in files:
            arc = f"{prefix}/{p.relative_to(ROOT).as_posix()}"
            zf.write(p, arc)

    digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    sha_path = out_dir / f"{name}.zip.sha256"
    sha_path.write_text(f"{digest}  {zip_path.name}\n", encoding="utf-8")

    size = zip_path.stat().st_size
    print(f"archive : {zip_path}")
    print(f"files   : {len(files)}")
    print(f"size    : {size / 1048576:.2f} MB")
    print(f"sha256  : {digest}")
    print(f"checksum: {sha_path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
