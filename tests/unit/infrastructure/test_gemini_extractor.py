"""The Gemini extractor against a fake SDK client built from real SDK response types."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast

import pytest
from google import genai
from google.genai import errors, types

from hisba_ai.config import Settings
from hisba_ai.domain.errors import ExtractionError, NotAPromotionError
from hisba_ai.domain.ports import PreparedImage
from hisba_ai.entrypoints.container import build_extractor
from hisba_ai.infrastructure.llm.anthropic_extractor import AnthropicClaimExtractor
from hisba_ai.infrastructure.llm.gemini_extractor import (
    GeminiClaimExtractor,
    GeminiExtractorSettings,
)
from hisba_ai.infrastructure.llm.prompt import PROMPT_VERSION, load_prompt
from hisba_ai.infrastructure.llm.schema import ExtractedPromotion
from hisba_ai.infrastructure.llm.unavailable import UnavailableExtractor

IMAGE = PreparedImage(data=b"\xff\xd8jpeg", media_type="image/jpeg", width=800, height=600)

GOOD_JSON = (
    '{"is_promotion_image": true, "store": "IDEA", "site_code": "idea", "brand": "Samsung",'
    ' "model": "WW70T4020EE", "product_name": null, "category": null, "old_price": "5000000",'
    ' "new_price": "3000000", "discount_percent": "40", "currency": "UZS", "confidence": 0.8}'
)


def reply(
    text: str | None, finish: types.FinishReason = types.FinishReason.STOP
) -> types.GenerateContentResponse:
    parts = [types.Part(text=text)] if text is not None else []
    return types.GenerateContentResponse(
        candidates=[
            types.Candidate(content=types.Content(role="model", parts=parts), finish_reason=finish)
        ],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=1300, candidates_token_count=120
        ),
    )


@dataclass
class FakeModels:
    response: Any = None
    error: Exception | None = None
    calls: list[dict[str, Any]] = field(default_factory=list)

    async def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.response


def extractor(models: FakeModels) -> GeminiClaimExtractor:
    client = cast(genai.Client, SimpleNamespace(aio=SimpleNamespace(models=models)))
    return GeminiClaimExtractor(client, GeminiExtractorSettings())


async def test_maps_json_to_claim() -> None:
    result = await extractor(FakeModels(reply(GOOD_JSON))).extract(IMAGE, known_sites=["idea"])

    assert result.claim.site_code == "idea"
    assert result.claim.model == "WW70T4020EE"
    assert (result.claim.old_price, result.claim.new_price) == (
        Decimal(5_000_000),
        Decimal(3_000_000),
    )
    assert result.confidence == 0.8
    assert (result.model, result.prompt_version) == ("gemini-3.5-flash-lite", PROMPT_VERSION)


async def test_usd_prices_keep_their_cents() -> None:
    usd = GOOD_JSON.replace('"5000000"', '"39.99"').replace('"3000000"', '"29.99"')
    usd = usd.replace('"UZS"', '"USD"')
    result = await extractor(FakeModels(reply(usd))).extract(IMAGE, known_sites=["idea"])

    assert result.claim.old_price == Decimal("39.99")
    assert result.claim.new_price == Decimal("29.99")
    assert result.claim.currency == "USD"


@pytest.mark.parametrize(
    ("raw", "expected"), [('"2026-12-01"', date(2026, 12, 1)), ('"01.12"', None), ("null", None)]
)
async def test_promotion_start_date_is_read_or_left_unknown(
    raw: str, expected: date | None
) -> None:
    text = GOOD_JSON.replace('"confidence"', f'"promotion_start_date": {raw}, "confidence"')
    result = await extractor(FakeModels(reply(text))).extract(IMAGE, known_sites=["idea"])

    assert result.claim.promotion_start_date == expected


def test_prompt_and_schema_allow_decimal_prices() -> None:
    prompt = load_prompt()
    assert "Digits only" not in prompt
    assert '"29.99"' in prompt
    schema = ExtractedPromotion.model_json_schema()
    assert "digits only" not in str(schema["properties"]["new_price"])


async def test_request_shape() -> None:
    models = FakeModels(reply(GOOD_JSON))

    await extractor(models).extract(IMAGE, known_sites=["idea", "openshop"])

    call = models.calls[0]
    assert call["model"] == "gemini-3.5-flash-lite"
    config: types.GenerateContentConfig = call["config"]
    assert config.system_instruction == load_prompt()
    assert config.response_mime_type == "application/json"
    assert config.response_schema is ExtractedPromotion
    content: types.Content = call["contents"]
    assert content.parts is not None
    image_part, text_part = content.parts
    assert image_part.inline_data is not None
    assert image_part.inline_data.mime_type == "image/jpeg"
    assert text_part.text == "Known site codes: idea, openshop"


async def test_not_a_promotion() -> None:
    models = FakeModels(reply('{"is_promotion_image": false, "confidence": 0.9}'))
    with pytest.raises(NotAPromotionError):
        await extractor(models).extract(IMAGE, known_sites=[])


@pytest.mark.parametrize(
    "response",
    [
        reply(GOOD_JSON, finish=types.FinishReason.SAFETY),
        reply(GOOD_JSON, finish=types.FinishReason.MAX_TOKENS),
        reply(None),
        reply("not json"),
        reply('{"confidence": 1}'),  # required field missing
    ],
)
async def test_unusable_responses(response: types.GenerateContentResponse) -> None:
    with pytest.raises(ExtractionError):
        await extractor(FakeModels(response)).extract(IMAGE, known_sites=[])


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (errors.ClientError(429, {"error": {"message": "quota"}}), "quota is exhausted"),
        (errors.ClientError(400, {"error": {"message": "bad"}}), "rejected the request"),
        (errors.ServerError(503, {"error": {"message": "down"}}), "returned an error"),
        (ConnectionError("reset"), "unreachable"),
    ],
)
async def test_errors_become_extraction_errors(error: Exception, message: str) -> None:
    with pytest.raises(ExtractionError, match=message):
        await extractor(FakeModels(error=error)).extract(IMAGE, known_sites=[])


# ---------------------------------------------------------------- provider selection
async def test_gemini_is_the_default_provider(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    extractor_, close = build_extractor(settings.llm)
    assert isinstance(extractor_, GeminiClaimExtractor)
    await close()


async def test_missing_gemini_key_disables_photos_only(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    extractor_, close = build_extractor(settings.llm)

    assert isinstance(extractor_, UnavailableExtractor)
    with pytest.raises(ExtractionError, match="GEMINI_API_KEY"):
        await extractor_.extract(IMAGE, known_sites=[])
    await close()


async def test_anthropic_provider(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    settings.llm.provider = "anthropic"
    extractor_, close = build_extractor(settings.llm)
    assert isinstance(extractor_, AnthropicClaimExtractor)
    await close()
