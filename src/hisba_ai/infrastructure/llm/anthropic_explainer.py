"""``PromotionExplainer`` backed by Claude (official Anthropic SDK). Used when
``HISBA_LLM__PROVIDER=anthropic``; same prompt and input as the Gemini explainer."""

import logging
from dataclasses import dataclass

import anthropic

from hisba_ai.domain.errors import ExplanationError
from hisba_ai.domain.ports import Explanation, ExplanationRequest
from hisba_ai.infrastructure.llm.anthropic_extractor import Effort
from hisba_ai.infrastructure.llm.prompt import (
    EXPLAIN_PROMPT_VERSION,
    explanation_input,
    load_prompt,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class AnthropicExplainerSettings:
    model: str = "claude-haiku-5-5"
    effort: Effort = "low"
    max_tokens: int = 1024
    prompt_version: str = EXPLAIN_PROMPT_VERSION


class AnthropicPromotionExplainer:
    def __init__(
        self,
        client: anthropic.AsyncAnthropic,
        settings: AnthropicExplainerSettings,
    ) -> None:
        self._client = client
        self._settings = settings
        self._system = load_prompt(settings.prompt_version)

    async def explain(self, request: ExplanationRequest) -> Explanation:
        s = self._settings
        try:
            response = await self._client.messages.create(
                model=s.model,
                max_tokens=s.max_tokens,
                system=self._system,
                messages=[{"role": "user", "content": explanation_input(request)}],
                output_config={"effort": s.effort},
            )
        except anthropic.APIStatusError as e:
            logger.warning("explanation model error model=%s status=%s", s.model, e.status_code)
            raise ExplanationError(f"language model error: status {e.status_code}") from e
        except anthropic.APIConnectionError as e:
            logger.warning("explanation model unreachable model=%s", s.model)
            raise ExplanationError("language model is unreachable") from e

        logger.info(
            "explanation done model=%s stop=%s input_tokens=%s output_tokens=%s",
            s.model,
            response.stop_reason,
            response.usage.input_tokens,
            response.usage.output_tokens,
        )
        if response.stop_reason in ("refusal", "max_tokens"):
            raise ExplanationError(f"language model stopped: {response.stop_reason}")
        text = "".join(b.text for b in response.content if b.type == "text").strip()
        if not text:
            raise ExplanationError("language model returned no text")
        return Explanation(text=text, model=s.model, prompt_version=s.prompt_version)
