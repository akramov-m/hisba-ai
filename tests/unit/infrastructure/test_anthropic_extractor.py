"""The extractor against a fake SDK client: request shape and response handling, no network."""

from dataclasses import dataclass, field
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast

import anthropic
import httpx2
import pytest

from hisba_ai.domain.claim import ClaimSource
from hisba_ai.domain.errors import ExtractionError, NotAPromotionError
from hisba_ai.domain.ports import PreparedImage
from hisba_ai.infrastructure.llm.anthropic_extractor import (
    AnthropicClaimExtractor,
    AnthropicExtractorSettings,
)
from hisba_ai.infrastructure.llm.prompt import PROMPT_VERSION, load_prompt
from hisba_ai.infrastructure.llm.schema import ExtractedPromotion

IMAGE = PreparedImage(data=b"\xff\xd8jpeg", media_type="image/jpeg", width=800, height=600)


@dataclass
class FakeMessages:
    response: Any = None
    error: Exception | None = None
    calls: list[dict[str, Any]] = field(default_factory=list)

    async def parse(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.response


def extractor(messages: FakeMessages) -> AnthropicClaimExtractor:
    fake = cast(anthropic.AsyncAnthropic, SimpleNamespace(messages=messages))
    return AnthropicClaimExtractor(fake, AnthropicExtractorSettings())


def response(parsed: ExtractedPromotion | None, stop_reason: str = "end_turn") -> Any:
    return SimpleNamespace(
        parsed_output=parsed,
        stop_reason=stop_reason,
        usage=SimpleNamespace(input_tokens=1200, output_tokens=150),
    )


GOOD = ExtractedPromotion(
    is_promotion_image=True,
    store="IDEA",
    site_code="IDEA",
    brand="Samsung",
    model=" WW70T4020EE ",
    product_name="Kir yuvish mashinasi   Samsung",
    old_price="5 000 000",
    new_price="3000000",
    discount_percent="-40%",
    currency="so'm",
    confidence=1.4,
)


async def test_maps_structured_output_to_claim() -> None:
    messages = FakeMessages(response=response(GOOD))

    result = await extractor(messages).extract(IMAGE, known_sites=["idea", "openshop"])

    claim = result.claim
    assert claim.source is ClaimSource.PHOTO
    assert claim.site_code == "idea"
    assert claim.model == "WW70T4020EE"
    assert claim.product_name == "Kir yuvish mashinasi Samsung"
    assert (claim.old_price, claim.new_price) == (Decimal(5_000_000), Decimal(3_000_000))
    assert claim.discount_percent == Decimal(40)
    assert claim.currency == "UZS"  # "so'm" is not an ISO code -> default
    assert result.confidence == 1.0
    assert (result.model, result.prompt_version) == ("claude-haiku-5-5", PROMPT_VERSION)


async def test_request_shape() -> None:
    messages = FakeMessages(response=response(GOOD))

    await extractor(messages).extract(IMAGE, known_sites=["idea"])

    call = messages.calls[0]
    assert call["model"] == "claude-haiku-5-5"
    assert call["output_format"] is ExtractedPromotion
    assert call["output_config"] == {"effort": "low"}
    assert "temperature" not in call
    assert call["system"] == load_prompt()
    content = call["messages"][0]["content"]
    assert content[0]["type"] == "image"
    assert content[0]["source"]["media_type"] == "image/jpeg"
    assert content[1] == {"type": "text", "text": "Known site codes: idea"}


async def test_unknown_site_code_is_dropped() -> None:
    parsed = GOOD.model_copy(update={"site_code": "texnomart"})
    result = await extractor(FakeMessages(response=response(parsed))).extract(
        IMAGE, known_sites=["idea"]
    )
    assert result.claim.site_code is None
    assert result.claim.store_name == "IDEA"


async def test_not_a_promotion() -> None:
    parsed = ExtractedPromotion(is_promotion_image=False)
    with pytest.raises(NotAPromotionError):
        await extractor(FakeMessages(response=response(parsed))).extract(IMAGE, known_sites=[])


@pytest.mark.parametrize(
    "resp",
    [
        response(GOOD, stop_reason="refusal"),
        response(GOOD, stop_reason="max_tokens"),
        response(None),
    ],
)
async def test_unusable_responses(resp: Any) -> None:
    with pytest.raises(ExtractionError):
        await extractor(FakeMessages(response=resp)).extract(IMAGE, known_sites=[])


async def test_api_errors_become_extraction_errors() -> None:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    error = anthropic.APIConnectionError(request=request)
    with pytest.raises(ExtractionError):
        await extractor(FakeMessages(error=error)).extract(IMAGE, known_sites=[])


def test_prompt_is_packaged() -> None:
    assert "old_price" in load_prompt()
