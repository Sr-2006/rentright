"""Prompt files: first line 'version: N', then '## system' and '## user' sections.
The user section is a string.Template ($name placeholders), so JSON braces need no escaping."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from string import Template

DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Prompt:
    id: str
    version: str
    system: str
    user: Template


@lru_cache(maxsize=None)
def load(prompt_id: str) -> Prompt:
    raw = (DIR / f"{prompt_id}.md").read_text(encoding="utf-8")
    head, rest = raw.split("\n", 1)
    if not head.startswith("version:"):
        raise ValueError(f"{prompt_id}.md must start with 'version: N'")
    _, system_part = rest.split("## system", 1)
    system, user = system_part.split("## user", 1)
    return Prompt(prompt_id, head.split(":", 1)[1].strip(), system.strip(), Template(user.strip()))


def render(prompt_id: str, **values) -> tuple[str, str, str]:
    p = load(prompt_id)
    return p.version, p.system, p.user.substitute(**values)
