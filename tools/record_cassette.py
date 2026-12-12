"""Record real-model prompt/response pairs under tests/cassettes/ for offline CI replay (WP-30).

Usage:
    python tools/record_cassette.py --provider ollama --split test
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.common import agreements, read_text
from pipeline.llm import BaseLLM, get_client
from pipeline.llm.cassette import DEFAULT_CASSETTE_DIR, save_cassette_entry
from pipeline.run import Answers, analyse


class RecordingLLM(BaseLLM):
    """Delegates every structured call to an inner LLM and stores masked prompt/response cassettes."""

    def __init__(self, inner: BaseLLM, out_dir: Path, source: str = "ollama_live"):
        super().__init__(inner.model, cache=None, timeout_s=inner.timeout_s, retry_budget_s=inner.retry_budget_s)
        self.inner = inner
        self.provider = inner.provider
        self.out_dir = out_dir
        self.source = source
        self.recorded = 0

    def generate_json(self, prompt_id: str, prompt_version: str, system: str, user: str, schema):
        result = self.inner.generate_json(prompt_id, prompt_version, system, user, schema)
        save_cassette_entry(
            self.out_dir,
            prompt_id=prompt_id,
            prompt_version=prompt_version,
            user=user,
            response=json.loads(result.model_dump_json()),
            model=self.inner.model,
            provider=self.inner.provider,
            source=self.source,
        )
        self.recorded += 1
        return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Record prompt/response cassettes from a local LLM.")
    ap.add_argument("--provider", default="ollama", help="LLM provider to record from (default: ollama)")
    ap.add_argument("--split", default="test", choices=["test", "dev", "all"])
    ap.add_argument("--out", default=str(DEFAULT_CASSETTE_DIR))
    ap.add_argument("--limit", type=int, default=0, help="Optional max agreements to record")
    args = ap.parse_args(argv)

    inner = get_client(args.provider)
    rec = RecordingLLM(inner, Path(args.out), source=f"{args.provider}_recorded")
    split = None if args.split == "all" else args.split
    count = 0
    for aid, doc, labels in agreements(split=split, include_synthetic=True):
        if doc.suffix.lower() not in (".txt", ".pdf", ".docx"):
            continue
        gi = labels.get("gate_input", {})
        analyse(
            read_text(doc),
            Answers(
                area=gi.get("area", "bengaluru"),
                monthly_rent=gi.get("monthly_rent"),
                completion_year=gi.get("completion_year"),
                use=gi.get("use", "residential"),
            ),
            rec,
        )
        count += 1
        print(f"Recorded {aid} ({rec.recorded} total calls)")
        if args.limit and count >= args.limit:
            break
    print(f"Saved {rec.recorded} cassette entries in {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
