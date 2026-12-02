"""``PromotionExplainer`` backed by Gemini (``google-genai``). Plain text, no tools.

Any failure is ``ExplanationError``; the use case then answers with the template text, so a
quota or network problem never breaks the chat.
"""

import logging
from dataclasses import dataclass

from google import genai
from google.genai import errors, types

from hisba_ai.domain.errors import ExplanationError
from hisba_ai.domain.ports import Explanation, ExplanationRequest
from hisba_ai.infrastructure.llm.gemini_common import HTTP_TOO_MANY_REQUESTS, finish_problem
from hisba_ai.infrastructure.llm.prompt import (
    EXPLAIN_PROMPT_VERSION,
    explanation_input,
    load_prompt,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class GeminiExplainerSettings:
    model: str = "gemini-3.5-flash-lite"
    max_output_tokens: int = 1024
    # Which prompt this explainer speaks with: the shopper chat or the inspector's warning report.
    prompt_version: str = EXPLAIN_PROMPT_VERSION


class GeminiPromotionExplainer:
    def __init__(
        self,
        client: genai.Client,
        settings: GeminiExplainerSettings,
    ) -> None:
        self._client = client
        self._settings = settings
        self._config = types.GenerateContentConfig(
            system_instruction=load_prompt(settings.prompt_version),
            max_output_tokens=settings.max_output_tokens,
        )

    async def explain(self, request: ExplanationRequest) -> Explanation:
        model = self._settings.model
        try:
            response = await self._client.aio.models.generate_content(
                model=model, contents=explanation_input(request), config=self._config
            )
        except errors.APIError as e:
            reason = "quota exhausted" if e.code == HTTP_TOO_MANY_REQUESTS else f"status {e.code}"
            logger.warning("explanation model error model=%s reason=%s", model, reason)
            raise ExplanationError(f"language model error: {reason}") from e
        except Exception as e:  # transport errors have no single type (httpx/httpx2/aiohttp)
            logger.exception("explanation model call failed model=%s", model)
            raise ExplanationError("language model is unreachable") from e

        problem = finish_problem(response, model=model, task="explanation")
        if problem is not None:
            raise ExplanationError(f"language model: {problem}")
        text = (response.text or "").strip()
        if not text:
            raise ExplanationError("language model returned no text")
        return Explanation(text=text, model=model, prompt_version=self._settings.prompt_version)
