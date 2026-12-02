"""Ports: what the application needs from the outside world. Adapters live in
``infrastructure/``; each port is small so a fake for tests is a few lines (ISP)."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from hisba_ai.domain.claim import PromotionClaim
from hisba_ai.domain.product import (
    PricePoint,
    ProductCandidate,
    ProductInfo,
    ProductQuery,
    ProductRef,
)
from hisba_ai.domain.promotion import Promotion

type Clock = Callable[[], datetime]
type JsonValue = str | int | float | bool | list["JsonValue"] | dict[str, "JsonValue"] | None


@dataclass(frozen=True, slots=True)
class PreparedImage:
    """An image normalised for the model: upright, RGB, size-limited JPEG."""

    data: bytes
    media_type: str
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class Extraction:
    """A claim read from a photo plus how it was produced (for audits and evals)."""

    claim: PromotionClaim
    confidence: float
    model: str
    prompt_version: str


class ImagePreprocessor(Protocol):
    async def prepare(self, data: bytes) -> PreparedImage: ...


class CodeReader(Protocol):
    """Reads QR / DataMatrix / barcodes from the original upload; returns the decoded texts.

    It gets the full-resolution bytes, not the ``PreparedImage``: a small QR on a shelf label
    can become unreadable after downscaling for the model.
    """

    async def read(self, data: bytes) -> list[str]: ...


class LinkResolver(Protocol):
    """Maps a decoded code to a product on a tracked site, or ``None``."""

    def resolve(self, text: str) -> ProductRef | None: ...


class ClaimExtractor(Protocol):
    """Reads the promotion from a photo (vision model)."""

    async def extract(self, image: PreparedImage, *, known_sites: Sequence[str]) -> Extraction: ...


class ProductCatalog(Protocol):
    async def get(self, product_id: str) -> ProductInfo | None: ...

    async def find_by_ref(self, ref: ProductRef) -> ProductInfo | None: ...

    async def search(self, query: ProductQuery, *, limit: int) -> list[ProductCandidate]: ...


class PriceHistorySource(Protocol):
    async def history(
        self, product_id: str, *, since: datetime, until: datetime
    ) -> list[PricePoint]: ...


class PromotionSource(Protocol):
    """Promotions detected by hisba-main (``None`` when the id is unknown)."""

    async def get_promotion(self, promotion_id: str) -> Promotion | None: ...


@dataclass(frozen=True, slots=True)
class ExplanationRequest:
    """Everything the language model may use. It must not add facts of its own.

    ``facts`` is JSON-ready and already formatted for people (money as "3 500 000 so'm"), so the
    model copies numbers instead of computing them.
    """

    facts: Mapping[str, JsonValue]
    question: str | None = None


@dataclass(frozen=True, slots=True)
class Explanation:
    text: str
    model: str
    prompt_version: str


class PromotionExplainer(Protocol):
    """Words a verdict that code has already reached. Raises ``ExplanationError`` on failure."""

    async def explain(self, request: ExplanationRequest) -> Explanation: ...


@dataclass(frozen=True, slots=True)
class Attachment:
    filename: str
    content: bytes
    media_type: str  # e.g. "application/pdf"


@dataclass(frozen=True, slots=True)
class OutgoingMail:
    to: tuple[str, ...]
    subject: str
    text: str
    attachments: tuple[Attachment, ...] = ()


class Mailer(Protocol):
    """Delivers a finished report. Raises ``DeliveryError`` when it cannot."""

    async def send(self, mail: OutgoingMail) -> None: ...
