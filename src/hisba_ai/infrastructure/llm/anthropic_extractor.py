"""``ClaimExtractor`` backed by Claude vision through the official Anthropic SDK.

Another provider (Gemini, a self-hosted Qwen-VL) is another class implementing the same port,
selected in the composition root; nothing else changes.
"""

import base64
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import anthropic
from anthropic.types import MessageParam

from hisba_ai.domain.errors import ExtractionError, ExtractionRateLimitedError
from hisba_ai.domain.ports import Extraction, PreparedImage
from hisba_ai.infrastructure.llm.prompt import known_sites_line, load_prompt
from hisba_ai.infrastructure.llm.schema import ExtractedPromotion

logger = logging.getLogger(__name__)

type Effort = Literal["low", "medium", "high", "xhigh", "max"]


@dataclass(frozen=True, slots=True)
class AnthropicExtractorSettings:
    # Cheapest current Claude model; transcription of a price tag does not need a bigger one.
    model: str = "claude-haiku-5-5"
    effort: Effort = "low"
    max_tokens: int = 2048


class AnthropicClaimExtractor:
    def __init__(
        self,
        client: anthropic.AsyncAnthropic,
        settings: AnthropicExtractorSettings,
        prompt: str | None = None,
    ) -> None:
        self._client = client
        self._settings = settings
        self._system = prompt if prompt is not None else load_prompt()

    async def extract(self, image: PreparedImage, *, known_sites: Sequence[str]) -> Extraction:
        s = self._settings
        try:
            response = await self._client.messages.parse(
                model=s.model,
                max_tokens=s.max_tokens,
                system=self._system,
                messages=[self._message(image, known_sites)],
                output_format=ExtractedPromotion,
                output_config={"effort": s.effort},
            )
        except anthropic.RateLimitError as e:
            logger.warning("vision model rate limited model=%s", s.model)
            raise ExtractionRateLimitedError("vision model is rate limited, try again later") from e
        except anthropic.APIStatusError as e:
            logger.warning("vision model error model=%s status=%s", s.model, e.status_code)
            raise ExtractionError("vision model returned an error") from e
        except anthropic.APIConnectionError as e:
            logger.warning("vision model unreachable model=%s", s.model)
            raise ExtractionError("vision model is unreachable") from e

        logger.info(
            "extraction done model=%s stop=%s input_tokens=%s output_tokens=%s",
            s.model,
            response.stop_reason,
            response.usage.input_tokens,
            response.usage.output_tokens,
        )
        if response.stop_reason == "refusal":
            raise ExtractionError("vision model declined to read the image")
        if response.stop_reason == "max_tokens":
            raise ExtractionError("vision model output was truncated")
        parsed = response.parsed_output
        if parsed is None:
            raise ExtractionError("vision model returned no structured output")
        return parsed.to_extraction(known_sites, model=s.model)

    @staticmethod
    def _message(image: PreparedImage, known_sites: Sequence[str]) -> MessageParam:
        return {
            "role": "user",
            "content": [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/jpeg",
                        "data": base64.standard_b64encode(image.data).decode("ascii"),
                    },
                },
                {"type": "text", "text": known_sites_line(known_sites)},
            ],
        }
