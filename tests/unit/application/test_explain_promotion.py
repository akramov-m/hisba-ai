from decimal import Decimal

import pytest

from hisba_ai.application.answer_guard import amounts_in, unknown_amounts
from hisba_ai.application.explain_promotion import AnswerSource
from hisba_ai.config import Settings
from hisba_ai.domain.claim import ClaimSource
from hisba_ai.domain.errors import ExplanationError, PromotionNotFoundError
from hisba_ai.domain.product import PricePoint
from hisba_ai.domain.promotion import PromotionStatus
from hisba_ai.domain.verdict import Verdict
from hisba_ai.entrypoints.container import UseCases, build_use_cases
from tests.conftest import daily, day, make_promotion, series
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

# 40 days at 3.5M, then "5 000 000 -> 3 000 000" for 3 days: the real discount is 14.29%.
INFLATED = series(daily(0, 40, 3_500_000), daily(40, 43, 3_000_000, old=5_000_000))
HONEST = series(daily(0, 40, 5_000_000), daily(40, 43, 3_000_000, old=5_000_000))


class World:
    def __init__(self, settings: Settings) -> None:
        self.promotions = InMemoryPromotions()
        self.explainer = StubExplainer()
        self.use_cases: UseCases = build_use_cases(
            settings,
            catalog=InMemoryCatalog(),
            history=InMemoryHistory(),
            promotions=self.promotions,
            extractor=StubExtractor(),
            explainer=self.explainer,
            analyst=StubExplainer(),
            mailer=RecordingMailer(),
            renderer=StubRenderer(),
            codes=StubCodes(),
            preprocessor=PassThroughPreprocessor(),
            clock=lambda: day(60),
        )

    def add(self, points: list[PricePoint], start: int = 40, end: int | None = None) -> str:
        promotion = make_promotion(points, start, end)
        self.promotions.promotions[promotion.id] = promotion
        return promotion.id


@pytest.fixture
def world(settings: Settings) -> World:
    return World(settings)


async def test_inflated_promotion_is_judged_by_code_and_worded_by_ai(world: World) -> None:
    pid = world.add(INFLATED)

    result = await world.use_cases.explain_promotion.execute(pid, "  Bu chegirma rostmi?  ")

    assert result.report.verdict is Verdict.VIOLATION
    assert result.report.claim.source is ClaimSource.PROMOTION
    assert result.answer_source is AnswerSource.AI
    assert result.answer == world.explainer.text
    assert (result.model, result.prompt_version) == ("stub-model", "explain_test_v1")
    assert result.question == "Bu chegirma rostmi?"

    request = world.explainer.requests[0]
    assert request.question == "Bu chegirma rostmi?"
    facts = request.facts
    assert facts["verdict"] == "violation"
    assert facts["legal_check"] == {
        "legal_old_price": "3 500 000 so'm",
        "legal_old_price_seen": "12.09.2026",
        "real_discount": "14.29%",
    }
    promotion = facts["promotion"]
    assert isinstance(promotion, dict)
    assert promotion["shown_old_price_at_start"] == "5 000 000 so'm"
    assert promotion["advertised_discount"] == "40%"
    legal = facts["legal_basis"]
    assert isinstance(legal, list) and len(legal) == 6
    first = legal[0]
    assert isinstance(first, dict)
    assert "662-son" in str(first["act"])
    assert "talabga mos kelmaydi" in str(first["assessment"])


async def test_honest_promotion_is_compliant(world: World) -> None:
    result = await world.use_cases.explain_promotion.execute(world.add(HONEST))
    assert result.report.verdict is Verdict.COMPLIANT
    assert result.question is None
    assert world.explainer.requests[0].question is None


async def test_ended_promotion_uses_the_start_hisba_main_reports(world: World) -> None:
    # The promotion ran on days 40..42 and the price went back up on day 43. Searching for the
    # "trailing run at the promo price" would find nothing; the known start must be used.
    points = series(INFLATED, daily(43, 50, 3_600_000))
    pid = world.add(points, start=40, end=42)

    result = await world.use_cases.explain_promotion.execute(pid)

    assert world.promotions.promotions[pid].status is PromotionStatus.ENDED
    analysis = result.report.analysis
    assert analysis is not None
    assert analysis.promotion_start == day(40)
    assert analysis.promotion_start_observed
    assert analysis.reference_price == Decimal(3_500_000)
    assert result.report.verdict is Verdict.VIOLATION


async def test_site_price_rule_is_skipped_for_promotions(world: World) -> None:
    result = await world.use_cases.explain_promotion.execute(world.add(INFLATED))
    statuses = {o.result.code: o.result.status.value for o in result.report.rules}
    assert statuses["current_price_matches"] == "skipped"


async def test_model_failure_falls_back_to_template(world: World) -> None:
    world.explainer.error = ExplanationError("quota exhausted")

    result = await world.use_cases.explain_promotion.execute(world.add(INFLATED), "rostmi?")

    assert result.answer_source is AnswerSource.TEMPLATE
    assert result.model is None
    assert result.answer.startswith(result.report.summary)
    assert "• " in result.answer
    assert result.question == "rostmi?"
    assert "Huquqiy asos: Vazirlar Mahkamasining" in result.answer


async def test_invented_amount_is_rejected(world: World) -> None:
    world.explainer.text = "Haqiqiy narx 2 000 000 so'm edi."

    result = await world.use_cases.explain_promotion.execute(world.add(INFLATED))

    assert result.answer_source is AnswerSource.TEMPLATE
    assert "2 000 000" not in result.answer


async def test_blank_model_answer_falls_back(world: World) -> None:
    world.explainer.text = "   "
    result = await world.use_cases.explain_promotion.execute(world.add(INFLATED))
    assert result.answer_source is AnswerSource.TEMPLATE


async def test_unknown_promotion(world: World) -> None:
    with pytest.raises(PromotionNotFoundError):
        await world.use_cases.explain_promotion.execute("missing")


# ---------------------------------------------------------------- answer guard
FACTS = {"a": "3 500 000 so'm", "b": "5000000", "date": "12.09.2026", "pct": "14.29%"}


@pytest.mark.parametrize(
    "answer",
    [
        "Eng past narx 3 500 000 so'm, ko'rsatilgani 5 000 000 so'm.",
        "Narx 3\u00a0500\u00a0000 so'm bo'lgan.",
        "12.09.2026 kuni kuzatilgan, 2026-yil holatiga ko'ra.",
        "Chegirma 14.29%, oyiga 600 so'm.",  # small numbers are not amounts
    ],
)
def test_guard_accepts_known_amounts(answer: str) -> None:
    assert unknown_amounts(answer, FACTS) == set()


@pytest.mark.parametrize(
    ("answer", "unknown"),
    [
        ("Narx 3 450 000 so'm edi.", {3_450_000}),
        ("Taxminan 4000000 so'm.", {4_000_000}),
        ("3,500,000 va 2,000,000", {2_000_000}),
    ],
)
def test_guard_flags_invented_amounts(answer: str, unknown: set[int]) -> None:
    assert unknown_amounts(answer, FACTS) == unknown


def test_amounts_ignore_dates() -> None:
    assert amounts_in("01.12.2026 dan 3 000 000 so'm") == {3_000_000}
