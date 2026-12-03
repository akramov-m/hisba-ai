"""Versioned prompts shared by every model provider.

Never edit a released prompt file in place: copy it to the next version, bump the version
constant and re-run the eval. Every result records the version it was produced with.
"""

import json
from collections.abc import Sequence
from importlib.resources import files

from hisba_ai.domain.ports import ExplanationRequest

PROMPT_VERSION = "extract_promotion_v1"  # photo -> claim (vision)
EXPLAIN_PROMPT_VERSION = "explain_promotion_v2"  # verdict + facts -> answer for the shopper
WARNING_PROMPT_VERSION = "warning_report_v2"  # fake-discount warning -> analysis for the PDF


def load_prompt(version: str = PROMPT_VERSION) -> str:
    return (files("hisba_ai.infrastructure.llm") / "prompts" / f"{version}.md").read_text("utf-8")


def known_sites_line(known_sites: Sequence[str]) -> str:
    sites = ", ".join(known_sites) if known_sites else "(none)"
    return f"Known site codes: {sites}"


def explanation_input(request: ExplanationRequest) -> str:
    """The user turn: the facts as JSON, then the shopper's question (if any) clearly delimited
    so it is read as data."""
    facts = json.dumps(request.facts, ensure_ascii=False, indent=2)
    question = request.question or "(no question: explain the result)"
    return f"<facts>\n{facts}\n</facts>\n\n<shopper_question>\n{question}\n</shopper_question>"
