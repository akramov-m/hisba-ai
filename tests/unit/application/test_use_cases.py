from datetime import datetime
from decimal import Decimal

import pytest

from hisba_ai.config import Settings
from hisba_ai.domain.claim import ClaimSource, PromotionClaim
from hisba_ai.domain.errors import ExtractionError, NotAPromotionError, UnsupportedCodeError
from hisba_ai.domain.ports import Extraction
from hisba_ai.domain.product import ProductCandidate, ProductQuery
from hisba_ai.domain.verdict import Verdict
from hisba_ai.entrypoints.container import UseCases, build_use_cases
from tests.conftest import daily, day, make_product, series
from tests.fakes import (
    InMemoryCatalog,
    InMemoryHistory,
    InMemoryPromotions,
    PassThroughPreprocessor,
    RecordingMailer,
    StubCodes,
    StubExplainer,
    StubExtractor,
    StubRenderer,
)

NOW = day(43)
PRODUCT = make_product()
INFLATED = series(daily(0, 40, 3_500_000), daily(40, 43, 3_000_000, old=5_000_000))


def photo_extraction(confidence: float = 0.9, **overrides: object) -> Extraction:
    values: dict[str, object] = {
        "source": ClaimSource.PHOTO,
        "site_code": "idea",
        "brand": "Samsung",
        "model": "WW70T4020EE",
        "old_price": Decimal(5_000_000),
        "new_price": Decimal(3_000_000),
        "discount_percent": Decimal(40),
    }
    values.update(overrides)
    return Extraction(
        claim=PromotionClaim(**values),  # type: ignore[arg-type]
        confidence=confidence,
        model="test-model",
        prompt_version="test_v1",
    )


class World:
    def __init__(self, settings: Settings) -> None:
        self.catalog = InMemoryCatalog()
        self.history = InMemoryHistory()
        self.extractor = StubExtractor()
        self.codes = StubCodes()
        self.catalog.add(PRODUCT, url="https://idea.uz/product/ww70t4020ee")
        self.history.points[PRODUCT.id] = INFLATED
        self.use_cases: UseCases = build_use_cases(
            settings,
            catalog=self.catalog,
            history=self.history,
            promotions=InMemoryPromotions(),
            extractor=self.extractor,
            explainer=StubExplainer(),
            analyst=StubExplainer(),
            mailer=RecordingMailer(),
            renderer=StubRenderer(),
            codes=self.codes,
            preprocessor=PassThroughPreprocessor(),
            clock=lambda: NOW,
        )

    def hit(self, score: float, product_id: str = PRODUCT.id) -> None:
        product = self.catalog.products.get(product_id) or make_product(id=product_id)
        self.catalog.hits.append(ProductCandidate(product=product, score=score))


@pytest.fixture
def world(settings: Settings) -> World:
    return World(settings)


# ---------------------------------------------------------------- photo
async def test_photo_found_by_search_is_checked(world: World) -> None:
    world.extractor.result = photo_extraction()
    world.hit(0.95)

    report = await world.use_cases.check_photo.execute(b"jpeg")

    assert report.verdict is Verdict.VIOLATION
    assert report.product == PRODUCT
    assert report.extraction is not None and report.extraction.model == "test-model"
    assert not report.needs_review
    assert world.catalog.searches == [
        ProductQuery(site_code="idea", brand="Samsung", model="WW70T4020EE", name=None)
    ]
    assert "3 500 000 so'm" in report.summary
    assert "14.29%" in report.summary


async def test_history_window_covers_promotion_and_lookback(world: World) -> None:
    world.extractor.result = photo_extraction()
    world.hit(0.95)

    await world.use_cases.check_photo.execute(b"jpeg")

    (_, since, until) = world.history.calls[0]
    assert until == NOW
    assert (until - since).days == 120


async def test_qr_on_label_wins_over_search(world: World) -> None:
    world.codes.texts = ["not a url", "https://www.idea.uz/product/ww70t4020ee"]
    world.extractor.result = photo_extraction(site_code=None, model="WRONG")

    report = await world.use_cases.check_photo.execute(b"jpeg")

    assert report.product == PRODUCT
    assert report.claim.site_code == "idea"
    assert world.catalog.searches == []


async def test_extraction_failure_falls_back_to_qr(world: World) -> None:
    world.codes.texts = ["https://idea.uz/product/ww70t4020ee"]
    world.extractor.error = ExtractionError("model down")

    report = await world.use_cases.check_photo.execute(b"jpeg")

    assert report.claim.source is ClaimSource.CODE
    assert report.claim.old_price == Decimal(5_000_000)  # taken from the site
    assert report.verdict is Verdict.VIOLATION
    assert report.extraction is None


@pytest.mark.parametrize("error", [ExtractionError("down"), NotAPromotionError("cat photo")])
async def test_extraction_failure_without_qr_is_raised(world: World, error: Exception) -> None:
    world.extractor.error = error
    with pytest.raises(type(error)):
        await world.use_cases.check_photo.execute(b"jpeg")


async def test_low_confidence_needs_review(world: World) -> None:
    world.extractor.result = photo_extraction(confidence=0.3)
    world.hit(0.95)

    report = await world.use_cases.check_photo.execute(b"jpeg")

    assert report.needs_review


async def test_two_close_candidates_are_ambiguous(world: World) -> None:
    world.extractor.result = photo_extraction()
    world.hit(0.91)
    world.hit(0.88, product_id="p-2")

    report = await world.use_cases.check_photo.execute(b"jpeg")

    assert report.verdict is Verdict.AMBIGUOUS_PRODUCT
    assert [c.product.id for c in report.candidates] == ["p-1", "p-2"]
    assert report.rules == ()
    assert world.history.calls == []


async def test_weak_single_candidate_is_ambiguous(world: World) -> None:
    world.extractor.result = photo_extraction()
    world.hit(0.5)

    report = await world.use_cases.check_photo.execute(b"jpeg")

    assert report.verdict is Verdict.AMBIGUOUS_PRODUCT


async def test_nothing_found(world: World) -> None:
    world.extractor.result = photo_extraction()

    report = await world.use_cases.check_photo.execute(b"jpeg")

    assert report.verdict is Verdict.PRODUCT_NOT_FOUND
    assert report.product is None


async def test_photo_without_product_identity_does_not_search(world: World) -> None:
    world.extractor.result = photo_extraction(brand=None, model=None, product_name=None)

    report = await world.use_cases.check_photo.execute(b"jpeg")

    assert report.verdict is Verdict.PRODUCT_NOT_FOUND
    assert world.catalog.searches == []


# ---------------------------------------------------------------- code
async def test_code_uses_site_prices(world: World) -> None:
    report = await world.use_cases.check_code.execute("https://idea.uz/product/ww70t4020ee")

    assert report.claim.source is ClaimSource.CODE
    assert report.claim.new_price == Decimal(3_000_000)
    assert report.claim.old_price == Decimal(5_000_000)
    assert report.verdict is Verdict.VIOLATION
    assert world.extractor.calls == 0
    statuses = {o.result.code: o.result.status.value for o in report.rules}
    assert statuses["current_price_matches"] == "skipped"


async def test_code_for_unknown_site_is_rejected(world: World) -> None:
    with pytest.raises(UnsupportedCodeError):
        await world.use_cases.check_code.execute("https://example.com/item/1")


async def test_code_for_product_without_discount(world: World) -> None:
    world.history.points[PRODUCT.id] = daily(0, 43, 5_000_000)

    report = await world.use_cases.check_code.execute("https://idea.uz/product/ww70t4020ee")

    assert report.verdict is Verdict.NO_PROMOTION


# ---------------------------------------------------------------- manual
async def test_manual_with_chosen_product(world: World) -> None:
    claim = PromotionClaim(
        source=ClaimSource.MANUAL, old_price=Decimal(5_000_000), new_price=Decimal(3_000_000)
    )
    report = await world.use_cases.check_manual.execute(claim, product_id=PRODUCT.id)

    assert report.verdict is Verdict.VIOLATION
    assert report.checked_at == NOW
    assert isinstance(report.history[0].at, datetime)


async def test_manual_with_unknown_product_id(world: World) -> None:
    claim = PromotionClaim(source=ClaimSource.MANUAL, new_price=Decimal(1))
    report = await world.use_cases.check_manual.execute(claim, product_id="missing")

    assert report.verdict is Verdict.PRODUCT_NOT_FOUND
