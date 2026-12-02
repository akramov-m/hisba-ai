"""Asking a language model for text that must stay inside the given facts.

Shared by every place a model words a result (the AI chat, the warning report): the model is
called once, and its answer is used only if it is non-blank and mentions no amount missing from
the facts. Otherwise the caller's template text is used. A model problem never fails the caller.
"""

import logging
from dataclasses import dataclass
from enum import StrEnum

from hisba_ai.application.answer_guard import unknown_amounts
from hisba_ai.domain.errors import ExplanationError
from hisba_ai.domain.ports import ExplanationRequest, PromotionExplainer

logger = logging.getLogger(__name__)


class AnswerSource(StrEnum):
    AI = "ai"  # worded by the language model (and checked by the answer guard)
    TEMPLATE = "template"  # the model was unavailable or its answer was rejected


@dataclass(frozen=True, slots=True)
class GroundedText:
    text: str
    source: AnswerSource
    model: str | None = None
    prompt_version: str | None = None


async def grounded_text(
    explainer: PromotionExplainer,
    request: ExplanationRequest,
    *,
    fallback: str,
    subject: str,
) -> GroundedText:
    """The model's text for ``request``, or ``fallback``. ``subject`` names it in the logs."""
    template = GroundedText(text=fallback, source=AnswerSource.TEMPLATE)
    try:
        explanation = await explainer.explain(request)
    except ExplanationError as e:
        logger.warning("model text fell back to template subject=%s reason=%s", subject, e)
        return template

    text = explanation.text.strip()
    if not text:
        logger.warning("model text fell back to template subject=%s reason=blank", subject)
        return template
    unknown = unknown_amounts(text, request.facts)
    if unknown:
        logger.warning(
            "model text rejected: amounts not in facts subject=%s amounts=%s",
            subject,
            sorted(unknown),
        )
        return template
    return GroundedText(
        text=text,
        source=AnswerSource.AI,
        model=explanation.model,
        prompt_version=explanation.prompt_version,
    )
