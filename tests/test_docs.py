"""Tests for WP-32 documentation accuracy (`tests/test_docs.py`)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_readme_links_resolve():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    # Every markdown link pointing to a local file must resolve on disk
    for match in re.finditer(r"\[[^\]]+\]\(([^)#]+)(?:#[^)]*)?\)", readme):
        target = match.group(1).strip()
        if target.startswith(("http://", "https://", "mailto:", "tel:")):
            continue
        assert (ROOT / target).exists(), f"Broken link in README.md: {target}"

    for doc_name in (
        "docs/ARCHITECTURE.md",
        "docs/DEMO_SCRIPT.md",
        "docs/PRIVACY.md",
        "docs/LAWYER_REVIEW.md",
        "docs/NATIVE_REVIEW.md",
        "docs/EVAL_PROTOCOL.md",
        "docs/AGENT_DECISIONS.md",
        "docs/BLOCKED.md",
        "docs/TROUBLESHOOTING.md",
    ):
        assert (ROOT / doc_name).exists(), f"Missing doc {doc_name}"
        assert doc_name in readme, f"README.md should reference {doc_name}"

    assert "Not proven" in readme or "not proven" in readme.lower()


def test_demo_script_mentions_every_screen_route():
    demo_p = ROOT / "docs" / "DEMO_SCRIPT.md"
    assert demo_p.exists(), "docs/DEMO_SCRIPT.md must exist"
    txt = demo_p.read_text(encoding="utf-8").lower()
    for required in (
        "preflight",
        "sample",
        "eta",
        "which law protects me",
        "confirm",
        "priority",
        "provenance",
        "not addressed",
        "what does this cost me",
        ".ics",
        "kannada",
        "myth",
        "receipt",
        "/evidence",
        "/help",
        "degraded",
    ):
        assert required in txt, f"DEMO_SCRIPT.md missing walkthrough step for {required!r}"


def test_privacy_doc_matches_config_defaults():
    priv = (ROOT / "docs" / "PRIVACY.md").read_text(encoding="utf-8")
    env_ex = (ROOT / ".env.example").read_text(encoding="utf-8")
    main_py = (ROOT / "api" / "main.py").read_text(encoding="utf-8")

    assert "LLM_CACHE=off" in priv
    assert "LLM_CACHE=off" in env_ex
    assert "RETENTION_HOURS=24" in priv
    assert "RETENTION_HOURS=24" in env_ex
    assert "RENTRIGHT_STRICT_LOCAL=1" in priv
    assert "RENTRIGHT_STRICT_LOCAL=1" in env_ex
    assert "CACHE_TTL_HOURS=24" in priv
    assert "CACHE_TTL_HOURS=24" in env_ex
    assert "RATE_LIMIT_PER_HOUR" in main_py
    assert (ROOT / "docs" / "ARCHITECTURE.md").exists()
