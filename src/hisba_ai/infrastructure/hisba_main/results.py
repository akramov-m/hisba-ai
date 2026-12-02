"""``CheckResultSink`` that POSTs every finished check to hisba-main (``/api/check-results``).

Wire format (camelCase JSON, agreed with hisba-main): money and percents are decimal strings,
times are ISO-8601 UTC instants. Nothing secret is sent: no API keys, and the photo itself is
never uploaded, only its SHA-256.
"""

from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx

from hisba_ai.application.report import CheckReport
from hisba_ai.domain.analysis import PromotionAnalysis, StartSource
from hisba_ai.domain.claim import PromotionClaim
from hisba_ai.domain.money import discount_percent
from hisba_ai.domain.verdict import Fact

PATH = "/api/check-results"


def _instant(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z") if value else None


def _money(value: Decimal | None) -> str | None:
    return format(value, "f") if value is not None else None


def _fact(value: Fact) -> str | int | None:
    match value:
        case Decimal():
            return format(value, "f")
        case datetime():
            return _instant(value)
        case _:
            return value


def _claim(c: PromotionClaim) -> dict[str, Any]:
    return {
        "siteCode": c.site_code,
        "brand": c.brand,
        "model": c.model,
        "productName": c.product_name,
        "oldPrice": _money(c.old_price),
        "newPrice": _money(c.new_price),
        "discountPercent": _money(c.discount_percent),
        "currency": c.currency,
        "source": c.source.value,
    }


def _analysis(a: PromotionAnalysis) -> dict[str, Any]:
    real = (
        discount_percent(a.reference_price, a.promo_price)
        if a.reference_price is not None and a.promo_price is not None
        else None
    )
    return {
        "promotionStart": _instant(a.promotion_start),
        "promotionStartObserved": a.start_source is StartSource.SITE,
        "windowStart": _instant(a.window_start),
        "windowEnd": _instant(a.window_end),
        "referencePrice": _money(a.reference_price),
        "realDiscountPercent": _money(real),
    }


def _rule(code: str, status: str, critical: bool, facts: Mapping[str, Fact]) -> dict[str, Any]:
    return {
        "code": code,
        "status": status,
        "critical": critical,
        "facts": {k: _fact(v) for k, v in facts.items()},
    }


def to_payload(report: CheckReport) -> dict[str, Any]:
    return {
        "source": report.claim.source.value,
        "verdict": report.verdict.value,
        "siteCode": report.product.site_code if report.product else report.claim.site_code,
        "productId": report.product.id if report.product else None,
        "currency": report.claim.currency,
        "claim": _claim(report.claim),
        "analysis": _analysis(report.analysis) if report.analysis else None,
        "rules": [
            _rule(o.result.code, o.result.status.value, o.result.critical, o.result.facts)
            for o in report.rules
        ],
        "extraction": (
            {
                "model": report.extraction.model,
                "promptVersion": report.extraction.prompt_version,
                "confidence": report.extraction.confidence,
            }
            if report.extraction
            else None
        ),
        "needsReview": report.needs_review,
        "imageSha256": report.image_sha256,
        "checkedAt": _instant(report.checked_at),
    }


class HisbaMainCheckResults:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    async def save(self, report: CheckReport) -> None:
        response = await self._http.post(PATH, json=to_payload(report))
        response.raise_for_status()
