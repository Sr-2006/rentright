"""OCR character error rate: eval/ocr_truth/<name>.jpg|png with hand-typed <name>.txt."""
from pathlib import Path

from ingest import read_document

TRUTH = Path(__file__).resolve().parent / "ocr_truth"


def cer(ref: str, hyp: str) -> float:
    ref, hyp = " ".join(ref.split()), " ".join(hyp.split())
    prev = list(range(len(hyp) + 1))
    for i, rc in enumerate(ref, 1):
        cur = [i] + [0] * len(hyp)
        for j, hc in enumerate(hyp, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (rc != hc))
        prev = cur
    return prev[-1] / max(len(ref), 1)


def main():
    rows = []
    for img in sorted(p for p in TRUTH.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")):
        txt = img.with_suffix(".txt")
        if txt.exists():
            rows.append((img.name, cer(txt.read_text(encoding="utf-8"), read_document([img]).text)))
    if not rows:
        print("Add page photos and their typed text to eval/ocr_truth/.")
        return 1
    for name, c in rows:
        print(f"{name}: CER {c:.1%}")
    print(f"Mean CER: {sum(c for _, c in rows) / len(rows):.1%} (target 5% or less)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
