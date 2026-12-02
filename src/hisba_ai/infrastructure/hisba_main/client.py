"""httpx adapter for hisba-main. Implements ``ProductCatalog``, ``PriceHistorySource`` and
``PromotionSource``.

One class serves several ports because they live behind the same base URL and connection pool;
the application still depends on each small port separately.
"""

import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import BaseModel, TypeAdapter, ValidationError

from hisba_ai.domain.errors import UpstreamError
from hisba_ai.domain.product import (
    PricePoint,
    ProductCandidate,
    ProductInfo,
    ProductQuery,
    ProductRef,
)
from hisba_ai.domain.promotion import Promotion
from hisba_ai.infrastructure.hisba_main.schemas import (
    PriceHistoryDto,
    ProductDto,
    PromotionDetailsDto,
    SearchHitDto,
    SearchRequestDto,
    iso,
)

logger = logging.getLogger(__name__)

_HITS = TypeAdapter(list[SearchHitDto])


class HisbaMainClient:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    # ------------------------------------------------------------------ ProductCatalog
    async def get(self, product_id: str) -> ProductInfo | None:
        response = await self._request("GET", f"/api/products/{product_id}", allow_404=True)
        if response is None:
            return None
        return self._parse(ProductDto, response).to_domain()

    async def find_by_ref(self, ref: ProductRef) -> ProductInfo | None:
        params = {"siteCode": ref.site_code, "url": ref.url, "externalId": ref.external_id}
        response = await self._request(
            "GET",
            "/api/products/lookup",
            params={k: v for k, v in params.items() if v is not None},
            allow_404=True,
        )
        if response is None:
            return None
        return self._parse(ProductDto, response).to_domain()

    async def search(self, query: ProductQuery, *, limit: int) -> list[ProductCandidate]:
        body = SearchRequestDto.from_query(query, limit).model_dump(mode="json", by_alias=True)
        response = await self._request("POST", "/api/products/search", json=body, allow_404=True)
        if response is None:
            return []
        try:
            hits = _HITS.validate_json(response.content)
        except ValidationError as e:
            raise UpstreamError("hisba-main returned an invalid search response") from e
        return [hit.to_domain() for hit in hits]

    # ------------------------------------------------------------------ PriceHistorySource
    async def history(
        self, product_id: str, *, since: datetime, until: datetime
    ) -> list[PricePoint]:
        response = await self._request(
            "GET",
            f"/api/product-price-history/{product_id}",
            params={"from": iso(since.astimezone(UTC)), "to": iso(until.astimezone(UTC))},
            allow_404=True,
        )
        if response is None:
            return []
        return [p.to_domain() for p in self._parse(PriceHistoryDto, response).points]

    # ------------------------------------------------------------------ PromotionSource
    async def get_promotion(self, promotion_id: str) -> Promotion | None:
        response = await self._request("GET", f"/api/promotions/{promotion_id}", allow_404=True)
        if response is None:
            return None
        return self._parse(PromotionDetailsDto, response).to_domain()

    # ------------------------------------------------------------------ plumbing
    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        json: Any = None,
        allow_404: bool = False,
    ) -> httpx.Response | None:
        try:
            response = await self._http.request(method, path, params=params, json=json)
        except httpx.HTTPError as e:
            logger.warning("hisba-main unreachable method=%s path=%s error=%s", method, path, e)
            raise UpstreamError("hisba-main is unreachable") from e
        if allow_404 and response.status_code == httpx.codes.NOT_FOUND:
            return None
        if response.is_error:
            logger.warning(
                "hisba-main error method=%s path=%s status=%s", method, path, response.status_code
            )
            raise UpstreamError(f"hisba-main answered {response.status_code}")
        return response

    @staticmethod
    def _parse[T: BaseModel](model: type[T], response: httpx.Response) -> T:
        try:
            return model.model_validate_json(response.content)
        except ValidationError as e:
            raise UpstreamError(f"hisba-main returned an invalid {model.__name__}") from e
