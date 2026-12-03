"""The facts handed to the language model: the verdict code already reached plus the numbers
behind it, formatted exactly as the user will read them.

Only what is here may appear in the answer (``answer_guard`` enforces it for amounts), so this
is also the single place that decides what the model is allowed to know.
"""

from decimal import Decimal

from hisba_ai.application.legal_basis import legal_basis
from hisba_ai.application.report import CheckReport, ReportWriter
from hisba_ai.domain.money import discount_percent
from hisba_ai.domain.ports import JsonValue
from hisba_ai.domain.promotion import PriceWindowStats, Promotion
from hisba_ai.domain.verdict import RuleStatus


def build_facts(
    promotion: Promotion,
    report: CheckReport,
    writer: ReportWriter,
    *,
    price_raised: bool = False,
) -> dict[str, JsonValue]:
    """``price_raised``: hisba-main saw the price go up right before the promotion."""
    w, p, a = writer, promotion, report.analysis
    first, last = p.first_price, p.last_price
    advertised = first.discount_percent
    if advertised is None and first.old_amount is not None:
        advertised = discount_percent(first.old_amount, first.amount)

    return {
        "verdict": report.verdict.value,
        "verdict_title": report.title,
        "verdict_summary": report.summary,
        "rule_findings": [
            o.message for o in report.rules if o.result.status is not RuleStatus.SKIPPED
        ],
        "product": {
            "name": p.product.name,
            "brand": p.product.brand,
            "model": p.product.model,
            "category": p.product.category,
            "site": p.product.site_name or p.product.site_code,
            "url": p.product.url,
        },
        "promotion": {
            "status": "active" if p.ended_at is None else "ended",
            "started": w.date(p.started_at),
            "ended": w.date(p.ended_at) if p.ended_at else None,
            "shown_old_price_at_start": _money(w, first.old_amount),
            "price_at_start": w.money(first.amount),
            "advertised_discount": _pct(w, advertised),
            "latest_price": w.money(last.amount),
            "latest_price_seen": w.date(last.at),
            "lowest_price_during": _money(w, p.during.min_amount),
            "highest_price_during": _money(w, p.during.max_amount),
            "price_right_before": _money(w, p.last_price_before.amount)
            if p.last_price_before
            else None,
        },
        "before_30_days": _window(w, p.before_30_days),
        "before_120_days": _window(w, p.before_120_days),
        "legal_check": {
            "legal_old_price": _money(w, a.reference_price) if a else None,
            "legal_old_price_seen": w.date(a.reference_at) if a and a.reference_at else None,
            "real_discount": _pct(w, real_discount(report)),
        },
        # The only laws the model may cite, chosen by code with their meaning for this result.
        "legal_basis": [
            {
                "cite_as": item.provision.cite_as,
                "act": item.provision.act,
                "provision": item.provision.provision,
                "requirement": item.provision.requirement,
                "assessment": item.assessment,
            }
            for item in legal_basis(report.verdict, price_raised=price_raised)
        ],
    }


def _window(w: ReportWriter, s: PriceWindowStats) -> dict[str, JsonValue]:
    return {
        "from": w.date(s.start),
        "to": w.date(s.end),
        "price_observations_in_stock": s.in_stock_observations,
        "lowest": _money(w, s.min_amount),
        "highest": _money(w, s.max_amount),
        "average": _money(w, s.average_amount),
    }


def real_discount(report: CheckReport) -> Decimal | None:
    a = report.analysis
    if a is None or a.reference_price is None or a.promo_price is None:
        return None
    return discount_percent(a.reference_price, a.promo_price)


def _money(w: ReportWriter, value: Decimal | None) -> str | None:
    return w.money(value) if value is not None else None


def _pct(w: ReportWriter, value: Decimal | None) -> str | None:
    return w.pct(value) if value is not None else None
