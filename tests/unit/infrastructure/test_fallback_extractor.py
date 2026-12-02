"""Gemini first, Claude Haiku second: when the second model is asked and what is returned."""

from decimal import Decimal

import pytest
from google.genai import errors

from hisba_ai.config import Settings
from hisba_ai.domain.claim import ClaimSource, PromotionClaim
from hisba_ai.domain.errors import (
    ExtractionError,
    ExtractionRateLimitedError,
    NotAPromotionError,
)
from hisba_ai.domain.ports import Extraction, PreparedImage
from hisba_ai.entrypoints.container import build_extractor
from hisba_ai.infrastructure.llm.anthropic_extractor import AnthropicClaimExtractor
from hisba_ai.infrastructure.llm.fallback import FallbackClaimExtractor
from hisba_ai.infrastructure.llm.gemini_extractor import GeminiClaimExtractor
from tests.fakes import StubExtractor
from tests.unit.infrastructure.test_gemini_extractor import FakeModels, extractor

IMAGE = PreparedImage(data=b"jpeg", media_type="image/jpeg", width=800, height=600)


def extraction(model: str, confidence: float, price: int = 3_000_000) -> Extraction:
    return Extraction(
        claim=PromotionClaim(source=ClaimSource.PHOTO, new_price=Decimal(price)),
        confidence=confidence,
        model=model,
        prompt_version="test_v1",
    )


def chain(
    primary: StubExtractor, fallback: StubExtractor, min_confidence: float = 0.6
) -> FallbackClaimExtractor:
    return FallbackClaimExtractor(primary, fallback, min_confidence=min_confidence)


async def test_confident_primary_never_calls_the_paid_fallback() -> None:
    primary, fallback = StubExtractor(extraction("gemini", 0.9)), StubExtractor()

    result = await chain(primary, fallback).extract(IMAGE, known_sites=[])

    assert result.model == "gemini" and fallback.calls == 0


@pytest.mark.parametrize("error", [ExtractionRateLimitedError("429"), ExtractionError("down")])
async def test_failed_primary_falls_back(error: ExtractionError) -> None:
    primary = StubExtractor(error=error)
    fallback = StubExtractor(extraction("claude-haiku-5-5", 0.8))

    result = await chain(primary, fallback).extract(IMAGE, known_sites=[])

    assert result.model == "claude-haiku-5-5"  # the report records which model really read it


async def test_low_confidence_asks_the_fallback_and_keeps_the_more_confident_answer() -> None:
    primary = StubExtractor(extraction("gemini", 0.3, price=2999))
    fallback = StubExtractor(extraction("claude-haiku-5-5", 0.85, price=29))

    result = await chain(primary, fallback).extract(IMAGE, known_sites=[])
    assert result.model == "claude-haiku-5-5" and fallback.calls == 1

    worse = StubExtractor(extraction("claude-haiku-5-5", 0.2))
    result = await chain(primary, worse).extract(IMAGE, known_sites=[])
    assert result.model == "gemini"


async def test_unsure_primary_is_kept_when_the_fallback_also_fails() -> None:
    primary = StubExtractor(extraction("gemini", 0.3))
    fallback = StubExtractor(error=ExtractionRateLimitedError("429"))

    result = await chain(primary, fallback).extract(IMAGE, known_sites=[])

    assert result.model == "gemini"


async def test_both_failing_raises_the_fallbacks_error() -> None:
    primary = StubExtractor(error=ExtractionError("a"))
    fallback = StubExtractor(error=ExtractionError("b"))

    with pytest.raises(ExtractionError, match="b"):
        await chain(primary, fallback).extract(IMAGE, known_sites=[])


async def test_not_a_promotion_is_an_answer_not_a_failure() -> None:
    primary = StubExtractor(error=NotAPromotionError("no tag"))
    fallback = StubExtractor(extraction("claude-haiku-5-5", 0.9))

    with pytest.raises(NotAPromotionError):
        await chain(primary, fallback).extract(IMAGE, known_sites=[])
    assert fallback.calls == 0


# ---------------------------------------------------------------- wiring from config
async def test_fallback_is_off_by_default(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")

    extractor, close = build_extractor(settings.llm)

    assert isinstance(extractor, GeminiClaimExtractor)
    await close()


async def test_fallback_provider_from_config(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    settings.llm.fallback_provider = "anthropic"

    extractor, close = build_extractor(settings.llm)

    assert isinstance(extractor, FallbackClaimExtractor)
    assert isinstance(extractor._primary, GeminiClaimExtractor)
    assert isinstance(extractor._fallback, AnthropicClaimExtractor)
    await close()


async def test_fallback_without_a_key_is_skipped(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    settings.llm.fallback_provider = "anthropic"

    extractor, close = build_extractor(settings.llm)

    assert isinstance(extractor, GeminiClaimExtractor)
    await close()


async def test_a_gemini_429_is_a_rate_limit_error() -> None:
    models = FakeModels(error=errors.ClientError(429, {"error": {"message": "quota"}}))

    with pytest.raises(ExtractionRateLimitedError):
        await extractor(models).extract(IMAGE, known_sites=[])
