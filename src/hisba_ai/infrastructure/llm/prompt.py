"""Versioned prompts shared by every vision provider.

Never edit a released prompt file in place: copy it to the next version, bump
``PROMPT_VERSION`` and re-run the eval. Every report records the version it was produced with.
"""

from collections.abc import Sequence
from importlib.resources import files

PROMPT_VERSION = "extract_promotion_v2"


def load_prompt(version: str = PROMPT_VERSION) -> str:
    return (files("hisba_ai.infrastructure.llm") / "prompts" / f"{version}.md").read_text("utf-8")


def known_sites_line(known_sites: Sequence[str]) -> str:
    sites = ", ".join(known_sites) if known_sites else "(none)"
    return f"Known site codes: {sites}"
