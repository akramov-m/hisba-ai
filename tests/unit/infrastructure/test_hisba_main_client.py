import json
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from hisba_ai.domain.errors import UpstreamError
from hisba_ai.domain.product import Availability, ProductQuery, ProductRef
from hisba_ai.domain.promotion import PromotionStatus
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


PROMOTION = {
    "id": "01a2f3c4-7b8d-4e9f-a0b1-c2d3e4f5a6b7",
    "status": "ENDED",
    "product": PRODUCT,
    "site": {"id": "01a222be-5cf5", "name": "Idea", "logoUrl": None},
    "startedAt": "2026-11-10T22:00:00Z",
    "endedAt": "2026-11-20T22:00:00Z",
    "firstPrice": {
        "scrapedAt": "2026-11-10T22:00:00Z",
        "amount": 3000000.00,
        "oldAmount": 5000000.00,
        "discountPercent": 40.00,
        "currency": "UZS",
        "availability": "IN_STOCK",
    },
    "lastPrice": {
        "scrapedAt": "2026-11-19T22:00:00Z",
        "amount": 3100000,
        "oldAmount": 5000000,
        "discountPercent": 38,
        "currency": "UZS",
        "availability": "IN_STOCK",
    },
    "duringPromotion": {
        "observations": 10,
        "minAmount": 3000000,
        "maxAmount": 3100000,
        "minDiscountPercent": 38,
        "maxDiscountPercent": 40,
    },
    "lastPriceBeforePromotion": {
        "scrapedAt": "2026-11-09T22:00:00Z",
        "amount": 3500000,
        "oldAmount": None,
        "discountPercent": None,
        "currency": "UZS",
        "availability": "IN_STOCK",
    },
    "before30Days": {
        "from": "2026-10-11T22:00:00Z",
        "to": "2026-11-10T22:00:00Z",
        "observations": 30,
        "inStockObservations": 29,
        "minAmount": 3450000.55,
        "maxAmount": 3600000,
        "averageAmount": 3512345.67,
    },
    "before120Days": {
        "from": "2026-07-13T22:00:00Z",
        "to": "2026-11-10T22:00:00Z",
        "observations": 40,
        "inStockObservations": 39,
        "minAmount": 3400000,
        "maxAmount": 3600000,
        "averageAmount": 3500000,
    },
    "history": [
        {
            "scrapedAt": "2026-11-09T22:00:00Z",
            "amount": 3500000,
            "oldAmount": None,
            "discountPercent": None,
            "currency": "UZS",
            "availability": "IN_STOCK",
        }
    ],
}


async def test_get_promotion_maps_every_block() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/promotions/01a2f3c4-7b8d-4e9f-a0b1-c2d3e4f5a6b7"
        return httpx.Response(200, json=PROMOTION)

    promo = await client(handler).get_promotion("01a2f3c4-7b8d-4e9f-a0b1-c2d3e4f5a6b7")

    assert promo is not None
    assert promo.status is PromotionStatus.ENDED
    assert promo.started_at == datetime(2026, 11, 10, 22, tzinfo=UTC)
    assert promo.ended_at == datetime(2026, 11, 20, 22, tzinfo=UTC)
    assert promo.first_price.old_amount == Decimal("5000000.00")
    assert promo.during.max_amount == Decimal(3100000)
    assert promo.last_price_before is not None and promo.last_price_before.amount == 3500000
    assert promo.before_30_days.min_amount == Decimal("3450000.55")
    assert promo.before_30_days.in_stock_observations == 29
    assert promo.before_120_days.start == datetime(2026, 7, 13, 22, tzinfo=UTC)
    assert len(promo.history) == 1
    claim = promo.claim()
    assert (claim.old_price, claim.new_price) == (Decimal("5000000.00"), Decimal("3000000.00"))


async def test_active_promotion_without_previous_price() -> None:
    body = {**PROMOTION, "status": "ACTIVE", "endedAt": None, "lastPriceBeforePromotion": None}
    promo = await client(lambda r: httpx.Response(200, json=body)).get_promotion("x")
    assert promo is not None
    assert promo.status is PromotionStatus.ACTIVE
    assert promo.ended_at is None
    assert promo.last_price_before is None


async def test_unknown_promotion_is_none() -> None:
    assert await client(lambda r: httpx.Response(404)).get_promotion("x") is None


async def test_malformed_promotion_is_upstream_error() -> None:
    with pytest.raises(UpstreamError):
        await client(lambda r: httpx.Response(200, json={"id": "x"})).get_promotion("x")
