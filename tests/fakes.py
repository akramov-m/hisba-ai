"""In-memory implementations of the ports, for unit tests."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

from hisba_ai.application.report import CheckReport
from hisba_ai.domain.errors import ExtractionError
from hisba_ai.domain.ports import Extraction, PreparedImage
from hisba_ai.domain.product import (
    PricePoint,
    ProductCandidate,
    ProductInfo,
    ProductQuery,
    ProductRef,
)


@dataclass
class InMemoryCatalog:
    products: dict[str, ProductInfo] = field(default_factory=dict)
    by_url: dict[str, str] = field(default_factory=dict)
    hits: list[ProductCandidate] = field(default_factory=list)
    searches: list[ProductQuery] = field(default_factory=list)

    def add(self, product: ProductInfo, *, url: str | None = None) -> None:
        self.products[product.id] = product
        if url is not None:
            self.by_url[url] = product.id

    async def get(self, product_id: str) -> ProductInfo | None:
        return self.products.get(product_id)

    async def find_by_ref(self, ref: ProductRef) -> ProductInfo | None:
        pid = self.by_url.get(ref.url or "")
        return self.products.get(pid) if pid else None

    async def search(self, query: ProductQuery, *, limit: int) -> list[ProductCandidate]:
        self.searches.append(query)
        return self.hits[:limit]


@dataclass
class InMemoryHistory:
    points: dict[str, list[PricePoint]] = field(default_factory=dict)
    calls: list[tuple[str, datetime, datetime]] = field(default_factory=list)

    async def history(
        self, product_id: str, *, since: datetime, until: datetime
    ) -> list[PricePoint]:
        self.calls.append((product_id, since, until))
        return [p for p in self.points.get(product_id, []) if since <= p.at <= until]


@dataclass
class StubExtractor:
    result: Extraction | None = None
    error: Exception | None = None
    calls: int = 0

    async def extract(self, image: PreparedImage, *, known_sites: Sequence[str]) -> Extraction:
        self.calls += 1
        if self.error is not None:
            raise self.error
        if self.result is None:
            raise ExtractionError("no stub result")
        return self.result


@dataclass
class StubCodes:
    texts: list[str] = field(default_factory=list)

    async def read(self, data: bytes) -> list[str]:
        return list(self.texts)


class PassThroughPreprocessor:
    async def prepare(self, data: bytes) -> PreparedImage:
        return PreparedImage(data=data, media_type="image/jpeg", width=1000, height=1000)


@dataclass
class RecordingSink:
    """Collects saved reports; ``error`` makes every save fail, ``delay`` makes it slow."""

    saved: list[CheckReport] = field(default_factory=list)
    error: Exception | None = None
    delay: float = 0.0

    async def save(self, report: CheckReport) -> None:
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        self.saved.append(report)
