"""The legal check end to end at domain level: analyzer -> rules -> verdict policy."""

from dataclasses import replace
from datetime import UTC, datetime, time
from decimal import Decimal

from hisba_ai.config import Settings
from hisba_ai.domain.analysis import AnalysisSettings, PromotionAnalyzer
from hisba_ai.domain.claim import ClaimSource, PromotionClaim
from hisba_ai.domain.policy import VerdictPolicy
from hisba_ai.domain.product import Availability, PriceHistory, PricePoint, ProductInfo
from hisba_ai.domain.rules import (
    CategoryExemptionRule,
    CoverageSettings,
    CurrentPriceRule,
    CurrentPriceSettings,
    DiscountPercentRule,
    HistoryCoverageRule,
    LowestPriceRule,
    PercentSettings,
    RuleContext,
)
from hisba_ai.domain.verdict import RuleResult, RuleStatus, Verdict
from tests.conftest import daily, day, make_product, point, series

RULES = [
    CategoryExemptionRule(["oziq-ovqat"]),
    LowestPriceRule(),
    HistoryCoverageRule(CoverageSettings()),
    DiscountPercentRule(PercentSettings()),
    CurrentPriceRule(CurrentPriceSettings()),
]


def photo_claim(old: int | None, new: int, percent: int | None = None) -> PromotionClaim:
    return PromotionClaim(
        source=ClaimSource.PHOTO,
        site_code="idea",
        old_price=Decimal(old) if old is not None else None,
        new_price=Decimal(new),
        discount_percent=Decimal(percent) if percent is not None else None,
    )


def run(
    claim: PromotionClaim,
    points: list[PricePoint],
    now: datetime,
    product: ProductInfo | None = None,
) -> tuple[Verdict, dict[str, RuleResult]]:
    history = PriceHistory(product_id="p-1", points=tuple(points))
    analysis = PromotionAnalyzer(AnalysisSettings()).analyze(claim, history, now)
    ctx = RuleContext(
        claim=claim, product=product or make_product(), history=history, analysis=analysis
    )
    results = [r.evaluate(ctx) for r in RULES]
    return VerdictPolicy().decide(claim, results), {r.code: r for r in results}


def test_inflated_old_price_is_a_violation() -> None:
    # 40 days at 3.5M, then "-40%: 5 000 000 -> 3 000 000". The real discount is 14.29%.
    points = series(daily(0, 40, 3_500_000), daily(40, 43, 3_000_000, old=5_000_000))
    verdict, r = run(photo_claim(5_000_000, 3_000_000, 40), points, now=day(43))

    assert verdict is Verdict.VIOLATION
    lowest = r["lowest_price_30d"]
    assert lowest.status is RuleStatus.FAILED
    assert lowest.facts["reference_price"] == Decimal("3500000")
    assert lowest.facts["real_discount"] == Decimal("14.29")
    assert lowest.facts["window_start"] == day(10)
    assert lowest.facts["window_end"] == day(40)


def test_honest_promotion_is_compliant() -> None:
    points = series(daily(0, 40, 5_000_000), daily(40, 43, 3_000_000, old=5_000_000))
    verdict, r = run(photo_claim(5_000_000, 3_000_000, 40), points, now=day(43))

    assert verdict is Verdict.COMPLIANT
    assert r["lowest_price_30d"].status is RuleStatus.PASSED
    assert r["history_coverage"].status is RuleStatus.PASSED
    assert r["discount_percent_matches"].status is RuleStatus.PASSED
    assert r["current_price_matches"].status is RuleStatus.PASSED


def test_price_raised_just_before_the_promotion_is_a_violation() -> None:
    # 3.5M for weeks, raised to 5M ten days before the "sale": the lowest of 30 days is 3.5M.
    points = series(
        daily(0, 30, 3_500_000), daily(30, 40, 5_000_000), daily(40, 42, 3_000_000, 5_000_000)
    )
    verdict, r = run(photo_claim(5_000_000, 3_000_000), points, now=day(42))

    assert verdict is Verdict.VIOLATION
    assert r["lowest_price_30d"].facts["reference_price"] == Decimal("3500000")


def test_lower_price_older_than_30_days_does_not_count() -> None:
    points = series(daily(0, 9, 2_000_000), daily(9, 40, 5_000_000), daily(40, 41, 3_000_000))
    verdict, r = run(photo_claim(5_000_000, 3_000_000), points, now=day(41))

    assert verdict is Verdict.COMPLIANT
    assert r["lowest_price_30d"].facts["reference_price"] == Decimal("5000000")


def test_out_of_stock_price_is_not_the_lowest_price() -> None:
    points = series(
        daily(0, 20, 5_000_000),
        [point(20, 1_000_000, availability=Availability.OUT_OF_STOCK)],
        daily(21, 40, 5_000_000),
        daily(40, 41, 3_000_000),
    )
    verdict, _ = run(photo_claim(5_000_000, 3_000_000), points, now=day(41))

    assert verdict is Verdict.COMPLIANT


def test_short_history_gives_insufficient_data_not_compliant() -> None:
    # Only 5 days of history before the promotion: a lower price may have been missed.
    points = series(daily(35, 40, 5_000_000), daily(40, 41, 3_000_000))
    verdict, r = run(photo_claim(5_000_000, 3_000_000), points, now=day(41))

    assert r["lowest_price_30d"].status is RuleStatus.PASSED
    assert r["history_coverage"].status is RuleStatus.INCONCLUSIVE
    assert verdict is Verdict.INSUFFICIENT_DATA


def test_short_history_still_proves_a_violation() -> None:
    points = series(daily(35, 40, 3_500_000), daily(40, 41, 3_000_000))
    verdict, _ = run(photo_claim(5_000_000, 3_000_000), points, now=day(41))

    assert verdict is Verdict.VIOLATION


def test_promotion_older_than_history_is_insufficient_data() -> None:
    points = daily(0, 20, 3_000_000, old=5_000_000)
    verdict, r = run(photo_claim(5_000_000, 3_000_000), points, now=day(20))

    assert r["lowest_price_30d"].status is RuleStatus.INCONCLUSIVE
    assert verdict is Verdict.INSUFFICIENT_DATA


def test_wrong_advertised_percent_is_a_violation() -> None:
    points = series(daily(0, 40, 5_000_000), daily(40, 41, 3_000_000))
    verdict, r = run(photo_claim(5_000_000, 3_000_000, 50), points, now=day(41))

    assert r["discount_percent_matches"].status is RuleStatus.FAILED
    assert r["discount_percent_matches"].facts["computed_percent"] == Decimal("40.00")
    assert verdict is Verdict.VIOLATION


def test_rounded_percent_is_accepted() -> None:
    points = series(daily(0, 40, 4_999_000), daily(40, 41, 3_019_000))
    verdict, r = run(photo_claim(4_999_000, 3_019_000, 40), points, now=day(41))  # 39.61%

    assert r["discount_percent_matches"].status is RuleStatus.PASSED
    assert verdict is Verdict.COMPLIANT


def test_offline_promotion_without_a_start_date_is_insufficient_data() -> None:
    # The store label says 3M, but the site still sells at 5M (offline-only promotion) and the
    # label shows no start date: the 30-day window cannot be placed, so no "today" guess.
    points = daily(0, 41, 5_000_000)
    verdict, r = run(photo_claim(5_000_000, 3_000_000), points, now=day(41))

    assert r["current_price_matches"].status is RuleStatus.WARNING
    assert r["lowest_price_30d"].status is RuleStatus.INCONCLUSIVE
    assert r["lowest_price_30d"].facts["reason"] == "promotion_start_unknown"
    assert r["history_coverage"].status is RuleStatus.INCONCLUSIVE
    assert verdict is Verdict.INSUFFICIENT_DATA


def test_offline_promotion_uses_the_start_date_printed_on_the_label() -> None:
    # Same offline promotion, but the label says it started on day 35 (local date). The window
    # is days 5..34, all at 5M, so the shown 5M is the legal "before" price.
    points = daily(0, 41, 5_000_000)
    claim = replace(photo_claim(5_000_000, 3_000_000), promotion_start_date=day(35).date())
    verdict, r = run(claim, points, now=day(41))

    lowest = r["lowest_price_30d"]
    assert lowest.status is RuleStatus.PASSED
    assert lowest.facts["start_source"] == "label"
    assert lowest.facts["window_end"] == datetime.combine(day(35).date(), time(), tzinfo=UTC)
    assert verdict is Verdict.COMPLIANT


def test_label_start_date_catches_a_lower_price_before_it() -> None:
    # 4M until day 30, then back to 5M; the label claims "-40% from day 35: 5M -> 3M". The
    # window before day 35 contains 4M, so 5M is not the legal "before" price.
    points = series(daily(0, 30, 4_000_000), daily(30, 41, 5_000_000))
    claim = replace(photo_claim(5_000_000, 3_000_000), promotion_start_date=day(35).date())
    verdict, r = run(claim, points, now=day(41))

    assert r["lowest_price_30d"].facts["reference_price"] == Decimal(4_000_000)
    assert verdict is Verdict.VIOLATION


def test_site_start_wins_when_earlier_than_the_label_date() -> None:
    points = series(daily(0, 40, 3_500_000), daily(40, 43, 3_000_000, old=5_000_000))
    claim = replace(photo_claim(5_000_000, 3_000_000), promotion_start_date=day(42).date())
    _, r = run(claim, points, now=day(43))

    assert r["lowest_price_30d"].facts["start_source"] == "site"
    assert r["lowest_price_30d"].facts["window_end"] == day(40)


def test_agricultural_products_are_exempt_by_default() -> None:
    rule = CategoryExemptionRule(Settings(_env_file=None).rules.exempt_categories)
    points = series(daily(0, 40, 3_500_000), daily(40, 41, 3_000_000))
    for category in ("Qishloq xo\u2018jaligi mahsulotlari", "Сельскохозяйственная техника"):
        history = PriceHistory(product_id="p-1", points=tuple(points))
        claim = photo_claim(5_000_000, 3_000_000)
        analysis = PromotionAnalyzer(AnalysisSettings()).analyze(claim, history, day(41))
        ctx = RuleContext(
            claim=claim,
            product=make_product(category=category),
            history=history,
            analysis=analysis,
        )
        assert rule.evaluate(ctx).status is RuleStatus.EXEMPT, category


def test_exempt_category_is_not_regulated() -> None:
    points = series(daily(0, 40, 3_500_000), daily(40, 41, 3_000_000))
    product = make_product(category="Oziq-ovqat mahsulotlari")
    verdict, r = run(photo_claim(5_000_000, 3_000_000), points, now=day(41), product=product)

    assert r["category_exemption"].status is RuleStatus.EXEMPT
    assert verdict is Verdict.NOT_REGULATED


def test_no_old_price_and_no_percent_is_no_promotion() -> None:
    points = daily(0, 41, 5_000_000)
    claim = PromotionClaim(source=ClaimSource.CODE, new_price=Decimal(5_000_000))
    verdict, r = run(claim, points, now=day(41))

    assert r["lowest_price_30d"].status is RuleStatus.SKIPPED
    assert verdict is Verdict.NO_PROMOTION


def test_staged_discount_uses_start_of_current_price() -> None:
    # 5M, then 4M for 10 days, then 3M: the current promo price started on day 50, so the
    # 30-day window is days 20..49 and its lowest price is 4M.
    points = series(daily(0, 40, 5_000_000), daily(40, 50, 4_000_000), daily(50, 52, 3_000_000))
    verdict, r = run(photo_claim(5_000_000, 3_000_000), points, now=day(52))

    assert r["lowest_price_30d"].facts["reference_price"] == Decimal("4000000")
    assert verdict is Verdict.VIOLATION
