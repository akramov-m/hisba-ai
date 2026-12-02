"""Response checks shared by every Gemini adapter (vision extraction and explanations)."""

import logging

from google.genai import types

logger = logging.getLogger(__name__)

HTTP_TOO_MANY_REQUESTS = 429

_BLOCKED = {
    types.FinishReason.SAFETY,
    types.FinishReason.PROHIBITED_CONTENT,
    types.FinishReason.BLOCKLIST,
    types.FinishReason.IMAGE_SAFETY,
    types.FinishReason.IMAGE_PROHIBITED_CONTENT,
    types.FinishReason.RECITATION,
}


def finish_problem(response: types.GenerateContentResponse, *, model: str, task: str) -> str | None:
    """Logs usage and returns why the response is unusable, or ``None`` if it is fine."""
    usage = response.usage_metadata
    finish = response.candidates[0].finish_reason if response.candidates else None
    logger.info(
        "%s done model=%s finish=%s input_tokens=%s output_tokens=%s",
        task,
        model,
        finish,
        usage.prompt_token_count if usage else None,
        usage.candidates_token_count if usage else None,
    )
    if response.prompt_feedback is not None and response.prompt_feedback.block_reason:
        return "the model declined the request"
    if finish in _BLOCKED:
        return "the model declined the request"
    if finish == types.FinishReason.MAX_TOKENS:
        return "the model output was truncated"
    return None
