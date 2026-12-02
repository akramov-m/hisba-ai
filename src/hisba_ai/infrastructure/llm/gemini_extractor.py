"""``ClaimExtractor`` backed by Gemini vision through the official ``google-genai`` SDK.

Default model is a Flash-Lite model because it has a free tier (Google AI Studio key). Free-tier
quotas are small and change often; a 429 is reported as ``ExtractionError`` ("rate limited").
Note: on the free tier Google may use the requests to improve its products. Price-tag photos
are not sensitive, but do not send anything personal through this provider.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from google import genai
from google.genai import errors, types
from pydantic import ValidationError

from hisba_ai.domain.errors import ExtractionError
from hisba_ai.domain.ports import Extraction, PreparedImage
from hisba_ai.infrastructure.llm.gemini_common import HTTP_TOO_MANY_REQUESTS, finish_problem
from hisba_ai.infrastructure.llm.prompt import known_sites_line, load_prompt
from hisba_ai.infrastructure.llm.schema import ExtractedPromotion

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class GeminiExtractorSettings:
    model: str = "gemini-3.5-flash-lite"
    max_output_tokens: int = 2048


class GeminiClaimExtractor:
    def __init__(
        self,
        client: genai.Client,
        settings: GeminiExtractorSettings,
        prompt: str | None = None,
    ) -> None:
        self._client = client
        self._settings = settings
        self._config = types.GenerateContentConfig(
            system_instruction=prompt if prompt is not None else load_prompt(),
            response_mime_type="application/json",
            response_schema=ExtractedPromotion,
            max_output_tokens=settings.max_output_tokens,
        )

    async def extract(self, image: PreparedImage, *, known_sites: Sequence[str]) -> Extraction:
        s = self._settings
        content = types.Content(
            role="user",
            parts=[
                types.Part.from_bytes(data=image.data, mime_type=image.media_type),
                types.Part.from_text(text=known_sites_line(known_sites)),
            ],
        )
        try:
            response = await self._client.aio.models.generate_content(
                model=s.model, contents=content, config=self._config
            )
        except errors.ClientError as e:
            if e.code == HTTP_TOO_MANY_REQUESTS:
                logger.warning("vision model quota exhausted model=%s", s.model)
                raise ExtractionError("vision model quota is exhausted, try again later") from e
            logger.warning("vision model rejected request model=%s status=%s", s.model, e.code)
            raise ExtractionError("vision model rejected the request") from e
        except errors.APIError as e:
            logger.warning("vision model error model=%s status=%s", s.model, e.code)
            raise ExtractionError("vision model returned an error") from e
        except Exception as e:
            # The SDK uses httpx, httpx2 or aiohttp depending on the environment, so transport
            # errors have no single type. Any failure here must become ExtractionError so the
            # photo flow can fall back to a QR code; the traceback is kept in the log.
            logger.exception("vision model call failed model=%s", s.model)
            raise ExtractionError("vision model is unreachable") from e

        problem = finish_problem(response, model=s.model, task="extraction")
        if problem is not None:
            raise ExtractionError(f"vision model: {problem}")

        text = response.text
        if not text:
            raise ExtractionError("vision model returned no structured output")
        try:
            parsed = ExtractedPromotion.model_validate_json(text)
        except ValidationError as e:
            raise ExtractionError("vision model returned invalid structured output") from e
        return parsed.to_extraction(known_sites, model=s.model)
