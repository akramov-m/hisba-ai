from datetime import UTC, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from hisba_ai.application.report_text_uz import UzbekReportWriter
from hisba_ai.domain.verdict import RuleResult, RuleStatus, Verdict
from tests.conftest import make_product

W = UzbekReportWriter(ZoneInfo("Asia/Tashkent"))


def test_money_and_percent_formatting() -> None:
    assert W.money(Decimal("4999000.00")) == "4 999 000 so'm"
    assert W.money(Decimal("1250.50")) == "1 250.50 so'm"
    assert W.money(None) == "—"
    assert W.money(Decimal("29.99"), "USD") == "29.99 USD"
    assert W.money(Decimal("29.9"), "usd") == "29.90 USD"
    assert W.money(Decimal("1500"), "UZS") == "1 500 so'm"
    assert W.money(Decimal("1500"), None) == "1 500 so'm"
    assert W.pct(Decimal("40.00")) == "40%"
    assert W.pct(Decimal("14.29")) == "14.29%"


def test_dates_are_shown_in_local_time() -> None:
    # 22:00 UTC on Sep 1 is already Sep 2 in Tashkent (UTC+5).
    assert W.date(datetime(2026, 9, 1, 22, 0, tzinfo=UTC)) == "02.09.2026"


def test_violation_summary_names_the_real_discount() -> None:
    lowest = RuleResult(
        code="lowest_price_30d",
        status=RuleStatus.FAILED,
        critical=True,
        facts={
            "reference_price": Decimal(3_500_000),
            "shown_old_price": Decimal(5_000_000),
            "advertised_discount": Decimal("40.00"),
            "real_discount": Decimal("14.29"),
        },
    )
    text = W.summary(Verdict.VIOLATION, [lowest], make_product())
    assert text.startswith("Idea saytidagi narxlarga ko'ra,")
    assert "haqiqiy chegirma 40% emas, 14.29%" in text


@pytest.mark.parametrize("verdict", list(Verdict))
def test_every_verdict_has_a_title_and_summary(verdict: Verdict) -> None:
    assert W.title(verdict)
    assert W.summary(verdict, [], None)


def test_unknown_rule_falls_back_to_code() -> None:
    result = RuleResult(code="new_rule", status=RuleStatus.PASSED, critical=False)
    assert W.rule_message(result) == "new_rule: passed"


def test_usd_violation_is_worded_in_dollars_not_soum() -> None:
    lowest = RuleResult(
        code="lowest_price_30d",
        status=RuleStatus.FAILED,
        critical=True,
        facts={
            "reference_price": Decimal("24.99"),
            "shown_old_price": Decimal("39.99"),
            "advertised_discount": Decimal("25.01"),
            "real_discount": Decimal("0.00"),
            "promo_price": Decimal("29.99"),
            "window_start": datetime(2026, 9, 1, 19, 0, tzinfo=UTC),
            "window_end": datetime(2026, 10, 1, 19, 0, tzinfo=UTC),
            "reference_at": datetime(2026, 9, 10, 19, 0, tzinfo=UTC),
            "currency": "USD",
        },
    )
    summary = W.summary(Verdict.VIOLATION, [lowest], make_product())
    message = W.rule_message(lowest)

    for text in (summary, message):
        assert "so'm" not in text
    assert "24.99 USD" in summary and "39.99 USD" in summary
    assert "39.99 USD" in message
