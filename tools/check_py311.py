"""Find backslashes inside f-string expression parts.

On Python 3.11 and earlier this is a SyntaxError ("f-string expression part cannot
include a backslash"); 3.12 lifted the restriction (PEP 701). The project targets
3.11+, so this must stay clean. Run: python tools/check_py311.py
"""
import ast
import pathlib
import sys

SKIP = {".venv", "__pycache__", "node_modules"}


def main() -> int:
    bad = []
    for p in sorted(pathlib.Path(".").rglob("*.py")):
        if SKIP & set(p.parts):
            continue
        src = p.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(p))
        for node in ast.walk(tree):
            if not isinstance(node, ast.JoinedStr):
                continue
            for part in node.values:
                if not isinstance(part, ast.FormattedValue):
                    continue
                for sub in (part.value, part.format_spec):
                    if sub is None:
                        continue
                    seg = ast.get_source_segment(src, sub) or ""
                    if "\\" in seg:
                        bad.append((p, getattr(sub, "lineno", node.lineno), seg.strip()[:80]))
    for p, ln, seg in bad:
        print(f"{p}:{ln}  backslash inside f-string expression -> {seg}")
    print(f"{len(bad)} occurrence(s) that break on Python 3.11")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
