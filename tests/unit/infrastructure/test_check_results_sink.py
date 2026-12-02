"""Wire format of POST /api/check-results and the optional X-API-Key header."""

import json

import httpx
import pytest

from hisba_ai.application.check_results import CheckRecorder
from hisba_ai.application.report import CheckReport
from hisba_ai.config import Settings
from hisba_ai.domain.claim import ClaimSource
from hisba_ai.entrypoints.container import Container
from hisba_ai.infrastructure.hisba_main.results import HisbaMainCheckResults, to_payload
from tests.conftest import make_product
from tests.unit.application.test_use_cases import World, photo_extraction


async def violation(settings: Settings) -> CheckReport:
    world = World(settings)
    world.extractor.result = photo_extraction()
    world.hit(0.95)
    return await world.use_cases.check_photo.execute(b"jpeg")


async def test_payload_follows_the_agreed_contract(settings: Settings) -> None:
    payload = to_payload(await violation(settings))

    assert set(payload) == {
        "source", "verdict", "siteCode", "productId", "currency", "claim", "analysis",
        "rules", "extraction", "needsReview", "imageSha256", "checkedAt",
    }  # fmt: skip
    assert payload["verdict"] == "violation"
    assert payload["source"] == ClaimSource.PHOTO.value
    assert payload["siteCode"] == make_product().site_code
    assert payload["claim"]["oldPrice"] == "5000000"  # money is a decimal string
    assert payload["analysis"]["referencePrice"] == "3500000"
    assert payload["analysis"]["realDiscountPercent"] == "14.29"
    assert payload["extraction"]["promptVersion"] == "test_v1"
    assert payload["checkedAt"].endswith("Z")
    lowest = next(r for r in payload["rules"] if r["code"] == "lowest_price_30d")
    assert lowest["status"] == "failed" and lowest["critical"] is True
    assert lowest["facts"]["reference_price"] == "3500000"
    json.dumps(payload)  # everything is JSON-serialisable (no Decimal / datetime left)


async def test_unresolved_check_has_no_analysis(settings: Settings) -> None:
    world = World(settings)
    world.extractor.result = photo_extraction()  # no catalog hit -> product_not_found
    payload = to_payload(await world.use_cases.check_photo.execute(b"jpeg"))

    assert payload["verdict"] == "product_not_found"
    assert payload["analysis"] is None and payload["productId"] is None
    assert payload["rules"] == []


async def test_sink_posts_json_and_raises_on_http_error(settings: Settings) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(404 if len(seen) > 1 else 201)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://main")
    sink = HisbaMainCheckResults(http)
    report = await violation(settings)

    await sink.save(report)
    assert seen[0].method == "POST" and seen[0].url.path == "/api/check-results"
    assert json.loads(seen[0].content)["verdict"] == "violation"

    with pytest.raises(httpx.HTTPStatusError):  # endpoint missing -> the recorder swallows this
        await sink.save(report)
    await CheckRecorder(sink, timeout_seconds=1).record(report)


async def test_api_key_header_is_sent_only_when_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("INTERNAL_API_KEY", raising=False)
    off = Container(Settings(_env_file=None))
    await off.start()
    assert "x-api-key" not in off._http.headers  # type: ignore[union-attr]
    await off.stop()

    monkeypatch.setenv("INTERNAL_API_KEY", "dummy-test-key")
    on = Container(Settings(_env_file=None))
    await on.start()
    assert on._http.headers["x-api-key"] == "dummy-test-key"  # type: ignore[union-attr]
    await on.stop()
