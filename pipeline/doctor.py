"""Environment diagnostic checks for RentRight (`python -m pipeline.doctor`, WP-33)."""
import argparse
import importlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str
    fix: str = ""
    severity: str = "blocker"  # "blocker" | "warn" | "info"


def _python_ok() -> tuple[bool, str, str]:
    ok = sys.version_info >= (3, 11)
    ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    if ok:
        return True, f"Python {ver} (>= 3.11 required)", ""
    return False, f"Python {ver} is older than 3.11", "Install Python 3.11+ and recreate .venv"


def _check_packages() -> tuple[bool, str, str]:
    required = [
        ("starlette", "starlette"),
        ("uvicorn", "uvicorn"),
        ("pydantic", "pydantic"),
        ("PIL", "pillow"),
        ("pdfplumber", "pdfplumber"),
        ("pypdfium2", "pypdfium2"),
        ("pytesseract", "pytesseract"),
        ("docx", "python-docx"),
        ("httpx", "httpx"),
    ]
    missing = []
    for mod, pkg in required:
        try:
            importlib.import_module(mod)
        except ImportError:
            missing.append(pkg)
    if missing:
        return False, f"Missing packages: {', '.join(missing)}", "pip install -r requirements.txt"
    return True, "All core Python packages import cleanly", ""


def _check_tesseract() -> tuple[bool, str, str]:
    from ingest.document import OCR_PACKS, find_tesseract, missing_ocr_packs, ocr_languages

    cmd = find_tesseract()
    if not cmd:
        return (
            False,
            "Tesseract OCR binary not found (photos & scanned PDFs disabled)",
            "winget install UB-Mannheim.TesseractOCR  # or apt-get install tesseract-ocr tesseract-ocr-kan",
        )
    langs = ocr_languages()
    missing = missing_ocr_packs()
    if missing:
        miss_str = ", ".join(f"{p} ({OCR_PACKS[p]})" for p in missing)
        return (
            False,
            f"Tesseract found ({cmd}); installed={langs}; missing packs: {miss_str}",
            "Install missing tessdata packs (kan, hin, tel, tam, mal) or apt-get install tesseract-ocr-*",
        )
    return True, f"Tesseract found ({cmd}) with packs: {langs}", ""


def _check_ollama() -> tuple[bool, str, str]:
    url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "").strip()
    try:
        with urllib.request.urlopen(f"{url}/api/tags", timeout=2.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        names = [m.get("name", "") for m in data.get("models", [])]
    except (OSError, urllib.error.URLError, ValueError):
        return False, f"Ollama not reachable at {url} (app can run in degraded mode)", "Start Ollama: ollama serve"
    if model and not any(n == model or n.startswith(f"{model}:") for n in names):
        return False, f"Ollama reachable, but OLLAMA_MODEL={model!r} is not pulled", f"ollama pull {model}"
    return True, f"Ollama reachable at {url} ({len(names)} model(s) installed)", ""


def _check_translator() -> tuple[bool, str, str]:
    mode = os.getenv("TRANSLATOR", "indictrans2").lower()
    if mode == "fake":
        return True, "Translator mode=fake (demo/CI)", ""
    try:
        importlib.import_module("IndicTransToolkit")
        importlib.import_module("transformers")
        return True, "IndicTrans2 translator packages available for kn, hi, te, ta, ml", ""
    except ImportError:
        return (
            False,
            "IndicTrans2 optional translator packages not installed (kn/hi/te/ta/ml reports use English fallback)",
            "pip install -r requirements-translation.txt",
        )


def _check_port(port: int = 8000) -> tuple[bool, str, str]:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        in_use = s.connect_ex(("127.0.0.1", port)) == 0
    if in_use:
        return False, f"Port {port} appears to be in use", f"Stop existing process or set PORT={port + 1} in .env"
    return True, f"Port {port} is available", ""


def _check_writable_dirs() -> tuple[bool, str, str]:
    targets = [Path(tempfile.gettempdir()), ROOT / ".cache"]
    for d in targets:
        try:
            d.mkdir(parents=True, exist_ok=True)
            probe = d / ".rr_write_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except OSError as exc:
            return False, f"Directory not writable ({d}): {exc}", f"Check write permissions on {d}"
    return True, "Temp and .cache directories are writable", ""


def _check_free_disk(min_gb: float = 2.0) -> tuple[bool, str, str]:
    free_gb = shutil.disk_usage(ROOT).free / (1024**3)
    if free_gb < min_gb:
        return False, f"Low free disk space: {free_gb:.2f} GB (< {min_gb:.0f} GB)", "Free at least 2 GB on drive"
    return True, f"Free disk space: {free_gb:.1f} GB", ""


def check_path_safety(root: Path | None = None) -> CheckResult:
    p = str(root or ROOT)
    has_special = any(ch in p for ch in (" ", "(", ")", "[", "]")) or not p.isascii()
    notes = "contains spaces/brackets/non-ASCII (supported via quoted/list args)" if has_special else "clean ASCII path"
    return CheckResult("path", True, f"Install path {notes}: {p}", "", severity="info")


def run_diagnostics(port: int | None = None) -> list[CheckResult]:
    target_port = int(port or os.getenv("PORT", "8000"))
    py_ok, py_msg, py_fix = _python_ok()
    pkg_ok, pkg_msg, pkg_fix = _check_packages()
    tes_ok, tes_msg, tes_fix = _check_tesseract()
    oll_ok, oll_msg, oll_fix = _check_ollama()
    tr_ok, tr_msg, tr_fix = _check_translator()
    prt_ok, prt_msg, prt_fix = _check_port(target_port)
    wri_ok, wri_msg, wri_fix = _check_writable_dirs()
    dsk_ok, dsk_msg, dsk_fix = _check_free_disk()

    return [
        CheckResult("python", py_ok, py_msg, py_fix, severity="blocker"),
        CheckResult("packages", pkg_ok, pkg_msg, pkg_fix, severity="blocker"),
        CheckResult("tesseract", tes_ok, tes_msg, tes_fix, severity="warn"),
        CheckResult("ollama", oll_ok, oll_msg, oll_fix, severity="warn"),
        CheckResult("translator", tr_ok, tr_msg, tr_fix, severity="warn"),
        CheckResult("port", prt_ok, prt_msg, prt_fix, severity="blocker"),
        CheckResult("writable", wri_ok, wri_msg, wri_fix, severity="blocker"),
        CheckResult("disk", dsk_ok, dsk_msg, dsk_fix, severity="warn"),
        check_path_safety(ROOT),
    ]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="RentRight environment diagnostic (doctor)")
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    results = run_diagnostics(port=args.port)
    has_blocker = any((not r.ok) and r.severity == "blocker" for r in results)

    if args.json:
        print(json.dumps({"blocker_failed": has_blocker, "checks": [asdict(r) for r in results]}, indent=2))
        return 1 if has_blocker else 0

    for r in results:
        tag = "OK" if r.ok else ("FAIL" if r.severity == "blocker" else "WARN")
        print(f"[{tag}] {r.name}: {r.detail}")
        if not r.ok and r.fix:
            print(f"       Fix: {r.fix}")
    # Also test list-arg subprocess call cleanly under paths with spaces/brackets
    try:
        subprocess.run([sys.executable, "-c", "pass"], check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"[FAIL] subprocess: {exc}")
        return 1
    return 1 if has_blocker else 0


if __name__ == "__main__":
    raise SystemExit(main())
