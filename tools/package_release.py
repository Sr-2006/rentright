"""Build a clean deliverable zip excluding .venv, .cache, .env, .git, __pycache__, and scratch artifacts.

Usage:
    python tools/package_release.py
"""
import hashlib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "dist" / "rentright-deliverable.zip"

EXCLUDED_DIRS = {
    ".venv", "venv", ".cache", ".git", "__pycache__", ".pytest_cache",
    ".ruff_cache", ".mypy_cache", "dist", "build", "scratch",
}
EXCLUDED_FILES = {".env"}


def build_release_zip(out_path: Path | None = None) -> tuple[Path, str]:
    target = out_path or DEFAULT_OUT
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(ROOT.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(ROOT)
            parts = rel.parts
            if any(p in EXCLUDED_DIRS for p in parts):
                continue
            if rel.name in EXCLUDED_FILES or rel.suffix == ".pyc":
                continue
            zf.write(path, arcname=rel.as_posix())
    md5_hex = hashlib.md5(target.read_bytes()).hexdigest()
    return target, md5_hex


if __name__ == "__main__":
    zip_file, digest = build_release_zip()
    print(f"ZIP: {zip_file}")
    print(f"MD5: {digest}")
