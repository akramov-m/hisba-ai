import json
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from hisba_ai.domain.errors import UpstreamError
from hisba_ai.domain.product import Availability, ProductQuery, ProductRef
from hisba_ai.infrastructure.hisba_main.client import HisbaMainClient

PRODUCT = {
    "id": "0193-abc",
    "siteCode": "idea",
    "siteName": "Idea",
    "name": "Samsung WW70T4020EE",
    "brand": "Samsung",
    "model": "WW70T4020EE",
    "category": "Kir yuvish mashinalari",
    "url": "https://idea.uz/product/ww70t4020ee",
    "imageUrl": None,
    "someFutureField": 1,
}

type Handler = Callable[[httpx.Request], httpx.Response]


def client(handler: Handler) -> HisbaMainClient:
    transport = httpx.MockTransport(handler)
    return HisbaMainClient(httpx.AsyncClient(transport=transport, base_url="http://main"))


async def test_get_product() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/products/0193-abc"
        return httpx.Response(200, json=PRODUCT)

    product = await client(handler).get("0193-abc")
    assert product is not None
    assert (product.site_code, product.model) == ("idea", "WW70T4020EE")


async def test_missing_product_is_none() -> None:
    assert await client(lambda r: httpx.Response(404)).get("x") is None


async def test_lookup_by_ref_sends_only_known_params() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.url.params)
        return httpx.Response(200, json=PRODUCT)

    await client(handler).find_by_ref(ProductRef("idea", url="https://idea.uz/p/1"))
    assert seen == {"siteCode": "idea", "url": "https://idea.uz/p/1"}


async def test_search_posts_query_and_parses_scores() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert json.loads(request.content) == {
            "siteCode": "idea",
            "brand": "Samsung",
            "model": "WW70T4020EE",
            "name": None,
            "limit": 5,
        }
        return httpx.Response(200, json=[{"product": PRODUCT, "score": 0.97}])

    query = ProductQuery(site_code="idea", brand="Samsung", model="WW70T4020EE")
    hits = await client(handler).search(query, limit=5)
    assert [(h.product.id, h.score) for h in hits] == [("0193-abc", 0.97)]


async def test_history_keeps_money_exact() -> None:
    body = (
        '{"productId": "0193-abc", "points": ['
        '{"scrapedAt": "2026-11-01T22:00:00Z", "amount": 1126000.55, "oldAmount": "1500000",'
        ' "discountPercent": 24.93, "currency": "uzs", "availability": "IN_STOCK"},'
        '{"scrapedAt": "2026-11-02T22:00:00Z", "amount": 1126000, "currency": "UZS",'
        ' "availability": "WEIRD"}]}'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["from"] == "2026-10-01T00:00:00Z"
        return httpx.Response(200, content=body, headers={"content-type": "application/json"})

    points = await client(handler).history(
        "0193-abc",
        since=datetime(2026, 10, 1, tzinfo=UTC),
        until=datetime(2026, 11, 3, tzinfo=UTC),
    )
    assert points[0].amount == Decimal("1126000.55")
    assert points[0].old_amount == Decimal("1500000")
    assert points[0].currency == "UZS"
    assert points[0].availability is Availability.IN_STOCK
    assert points[1].availability is Availability.UNKNOWN


@pytest.mark.parametrize(
    "handler",
    [
        lambda r: httpx.Response(500),
        lambda r: httpx.Response(200, json={"unexpected": True}),
    ],
)
async def test_upstream_failures_raise(handler: Handler) -> None:
    with pytest.raises(UpstreamError):
        await client(handler).get("x")


async def test_connection_error_raises_upstream_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(UpstreamError):
        await client(handler).search(ProductQuery(name="x"), limit=1)
