"""The content of a fake-discount warning report, independent of its file format.

Everything a reader needs is computed and worded here, by code: the key figures, the
hisba-main signals, and the evidence as a time-ordered sequence of steps. The PDF renderer only
lays it out, and the language model only writes the analysis paragraph from ``warning_facts``.
Wording is Uzbek (Latin), like ``report_text_uz``.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from hisba_ai.application.explanation_facts import build_facts, real_discount
from hisba_ai.application.grounded import GroundedText
from hisba_ai.application.legal_basis import LegalAssessment, legal_basis
from hisba_ai.application.report import CheckReport, ReportWriter
from hisba_ai.domain.money import discount_percent, markup_percent
from hisba_ai.domain.ports import JsonValue
from hisba_ai.domain.verdict import RuleStatus, Verdict
from hisba_ai.domain.warning import FakeDiscountType, PromotionWarning


class Tone(StrEnum):
    """How a figure or a step reads: against the shop, in its favour, or plain context."""

    BAD = "bad"
    GOOD = "good"
    NEUTRAL = "neutral"


@dataclass(frozen=True, slots=True)
class KeyFigure:
    label: str
    value: str
    tone: Tone = Tone.NEUTRAL
    note: str | None = None


@dataclass(frozen=True, slots=True)
class EvidenceStep:
    at: datetime | None
    title: str
    detail: str
    tone: Tone = Tone.NEUTRAL


@dataclass(frozen=True, slots=True)
class WarningDossier:
    warning: PromotionWarning
    report: CheckReport  # this service's own check of the same promotion
    analysis: GroundedText  # the AI analysis (or its template fallback)
    figures: tuple[KeyFigure, ...]
    signals: tuple[str, ...]  # hisba-main's detection types, worded
    steps: tuple[EvidenceStep, ...]  # the evidence, oldest first
    legal: tuple[LegalAssessment, ...]  # the provisions this result relates to
    generated_at: datetime


class DossierRenderer(Protocol):
    """Turns a dossier into a document file (PDF)."""

    async def render(self, dossier: WarningDossier) -> bytes: ...


# ---------------------------------------------------------------------------- wording
def price_raised(warning: PromotionWarning) -> bool:
    return FakeDiscountType.PRICE_RAISED_BEFORE_DISCOUNT in warning.fake_discount.types


def warning_legal_basis(
    warning: PromotionWarning, report: CheckReport
) -> tuple[LegalAssessment, ...]:
    return legal_basis(report.verdict, price_raised=price_raised(warning))


def signal_texts(warning: PromotionWarning, w: ReportWriter) -> tuple[str, ...]:
    e = warning.fake_discount.evidence
    texts: list[str] = []
    for kind in warning.fake_discount.types:
        match kind:
            case FakeDiscountType.PRICE_RAISED_BEFORE_DISCOUNT:
                if e.price_before_raise is not None and e.raised_price is not None:
                    texts.append(
                        f"Aksiyadan oldin narx ko'tarilgan: {w.money(e.price_before_raise)} dan "
                        f"{w.money(e.raised_price)} gacha (+{w.pct(e.raise_percent)}, "
                        f"{w.date(e.raised_at)}). Keyin shu ko'tarilgan narxdan chegirma "
                        "e'lon qilingan."
                    )
                else:
                    texts.append(
                        "Aksiyadan oldin narx ko'tarilgan, keyin shu narxdan chegirma e'lon "
                        "qilingan."
                    )
            case FakeDiscountType.INFLATED_OLD_PRICE:
                texts.append(
                    f"Ko'rsatilgan eski narx ({w.money(e.claimed_old_amount)}) aksiyadan oldingi "
                    f"30 kundagi eng yuqori narxdan ({w.money(e.highest_price_before)}) ham "
                    "baland."
                )
    return tuple(texts)


def warning_facts(
    warning: PromotionWarning, report: CheckReport, w: ReportWriter
) -> dict[str, JsonValue]:
    """The facts the AI analysis may use: the shopper-chat facts plus hisba-main's detection."""
    fd, e = warning.fake_discount, warning.fake_discount.evidence
    sender = warning.sent_by
    facts = build_facts(warning.promotion, report, w, price_raised=price_raised(warning))
    signals: list[JsonValue] = list(signal_texts(warning, w))
    a = report.analysis
    if a is not None and a.reference_price is not None and a.promo_price is not None:
        facts["promotion_price_above_lowest"] = (
            _pct(w, markup_percent(a.reference_price, a.promo_price))
            if a.promo_price > a.reference_price
            else None
        )
    facts["hisba_main_detection"] = {
        "signals": signals,
        "detected": w.date(fd.detected_at),
        "detections_count": fd.detections_count,
        "sent": w.date(warning.sent_at),
        "sent_by": sender.full_name if sender else None,
        "evidence": {
            "promotion_price": _money(w, e.promotion_amount),
            "claimed_old_price": _money(w, e.claimed_old_amount),
            "claimed_discount": _pct(w, e.claimed_discount_percent),
            "real_discount": _pct(w, e.real_discount_percent),
            "lowest_price_30_days_before": _money(w, e.lowest_price_before),
            "highest_price_30_days_before": _money(w, e.highest_price_before),
            "price_before_raise": _money(w, e.price_before_raise),
            "raised_price": _money(w, e.raised_price),
            "raise_percent": _pct(w, e.raise_percent),
            "raised_on": w.date(e.raised_at) if e.raised_at else None,
            "in_stock_observations_30_days_before": e.observations_before,
        },
    }
    return facts


def template_analysis(
    report: CheckReport,
    signals: Sequence[str],
    legal: Sequence[LegalAssessment] = (),
) -> str:
    """The analysis section when the model is unavailable: the same facts, no prose."""
    findings = [o.message for o in report.rules if o.result.status is not RuleStatus.SKIPPED]
    lines = [report.summary, "", "Dalillar:"]
    lines += [f"• {s}" for s in [*signals, *findings]]
    if legal:
        lines += ["", "Huquqiy baho:"]
        lines += [f"• {a.provision.cite_as}: {a.assessment}" for a in legal]
    return "\n".join(lines)


def build_dossier(
    warning: PromotionWarning,
    report: CheckReport,
    analysis: GroundedText,
    w: ReportWriter,
    generated_at: datetime,
) -> WarningDossier:
    return WarningDossier(
        warning=warning,
        report=report,
        analysis=analysis,
        figures=_figures(warning, report, w),
        signals=signal_texts(warning, w),
        steps=_steps(warning, report, w),
        legal=warning_legal_basis(warning, report),
        generated_at=generated_at,
    )


# ---------------------------------------------------------------------------- figures
def _figures(
    warning: PromotionWarning, report: CheckReport, w: ReportWriter
) -> tuple[KeyFigure, ...]:
    p, e, a = warning.promotion, warning.fake_discount.evidence, report.analysis
    shown_old = p.first_price.old_amount or e.claimed_old_amount
    promo = p.first_price.amount
    lowest = a.reference_price if a and a.reference_price is not None else e.lowest_price_before
    advertised = _advertised(warning)
    real = real_discount(report)
    if real is None:
        real = e.real_discount_percent
    misleading = report.verdict is Verdict.VIOLATION or bool(warning.fake_discount.types)
    real_is_worse = real is not None and advertised is not None and real < advertised
    above = lowest is not None and promo > lowest
    real_note = (
        f"Aksiya narxi eng past narxdan {w.pct(markup_percent(lowest, promo))} qimmat"
        if above and lowest is not None
        else None
    )
    return (
        KeyFigure(
            "Ko'rsatilgan eski narx",
            _money(w, shown_old) or "—",
            Tone.BAD if misleading else Tone.NEUTRAL,
        ),
        KeyFigure("Aksiya narxi", w.money(promo)),
        KeyFigure("30 kundagi eng past narx", _money(w, lowest) or "—", Tone.GOOD),
        KeyFigure("E'lon qilingan chegirma", _pct(w, advertised) or "—"),
        KeyFigure(
            "Haqiqiy chegirma",
            _pct(w, real) or "—",
            Tone.BAD if real_is_worse else Tone.NEUTRAL,
            real_note,
        ),
    )


def _advertised(warning: PromotionWarning) -> Decimal | None:
    first = warning.promotion.first_price
    if first.discount_percent is not None:
        return first.discount_percent
    if first.old_amount is not None:
        return discount_percent(first.old_amount, first.amount)
    return warning.fake_discount.evidence.claimed_discount_percent


# ---------------------------------------------------------------------------- evidence steps
def _steps(
    warning: PromotionWarning, report: CheckReport, w: ReportWriter
) -> tuple[EvidenceStep, ...]:
    p, fd = warning.promotion, warning.fake_discount
    e, a, win = fd.evidence, report.analysis, p.before_30_days
    steps: list[EvidenceStep] = [
        EvidenceStep(
            win.start,
            "30 kunlik tekshiruv oralig'i",
            f"{w.date(win.start)} - {w.date(win.end)}: {win.in_stock_observations} ta kuzatuv "
            f"(mahsulot sotuvda bo'lgan). Narxlar {w.money(win.min_amount)} - "
            f"{w.money(win.max_amount)}, o'rtacha {w.money(win.average_amount)}.",
        )
    ]
    if a is not None and a.reference_price is not None:
        steps.append(
            EvidenceStep(
                a.reference_at,
                "30 kundagi eng past narx",
                f"Mahsulot {w.money(a.reference_price)}ga sotilgan. Aksiyada ko'rsatiladigan "
                "eski narx shundan oshmasligi kerak.",
                Tone.GOOD,
            )
        )
    if e.raised_at is not None and e.raised_price is not None:
        steps.append(
            EvidenceStep(
                e.raised_at,
                "Narx ko'tarildi",
                f"{w.money(e.price_before_raise)} dan {w.money(e.raised_price)} gacha "
                f"(+{w.pct(e.raise_percent)}), aksiyadan "
                f"{_days(e.raised_at, p.started_at)} kun oldin.",
                Tone.BAD,
            )
        )
    elif p.last_price_before is not None:
        steps.append(
            EvidenceStep(
                p.last_price_before.at,
                "Aksiyadan oldingi oxirgi narx",
                f"{w.money(p.last_price_before.amount)}.",
            )
        )

    first = p.first_price
    advertised = _advertised(warning)
    steps.append(
        EvidenceStep(
            p.started_at,
            "Aksiya boshlandi",
            f"Saytda eski narx {w.money(first.old_amount or e.claimed_old_amount)} deb "
            f"ko'rsatildi, aksiya narxi {w.money(first.amount)}, chegirma "
            f"{w.pct(advertised)}.",
            Tone.BAD if fd.types else Tone.NEUTRAL,
        )
    )
    real = real_discount(report)
    if a is not None and a.reference_price is not None and real is not None:
        if first.amount > a.reference_price:
            detail = (
                f"Aksiya narxi ({w.money(first.amount)}) 30 kundagi eng past narxdan "
                f"({w.money(a.reference_price)}) "
                f"{w.pct(markup_percent(a.reference_price, first.amount))} qimmat. "
                f"Haqiqiy chegirma {w.pct(real)}, "
                f"e'lon qilingani {w.pct(advertised)}."
            )
        else:
            detail = (
                f"30 kundagi eng past narxga ({w.money(a.reference_price)}) nisbatan haqiqiy "
                f"chegirma {w.pct(real)}, e'lon qilingani {w.pct(advertised)}."
            )
        is_worse = advertised is not None and real < advertised
        steps.append(
            EvidenceStep(
                p.started_at,
                "Haqiqiy chegirma",
                detail,
                Tone.BAD if is_worse else Tone.GOOD,
            )
        )

    d = p.during
    during = (
        f"Aksiya davomida {d.observations} ta kuzatuv, narx {w.money(d.min_amount)} - "
        f"{w.money(d.max_amount)}."
    )
    if p.ended_at is not None:
        steps.append(EvidenceStep(p.ended_at, "Aksiya tugadi", during))
    else:
        steps.append(EvidenceStep(p.last_price.at, "Oxirgi kuzatuv (aksiya davom etmoqda)", during))

    if fd.detected_at is not None:
        steps.append(
            EvidenceStep(
                fd.detected_at,
                "hisba-main aniqladi",
                f"Avtomatik tekshiruv soxta chegirma belgilarini topdi "
                f"(aniqlashlar soni: {fd.detections_count}).",
            )
        )
    sender = warning.sent_by
    who = (sender.full_name or sender.email) if sender else None
    steps.append(
        EvidenceStep(
            warning.sent_at,
            "Ogohlantirish yuborildi",
            f"Yuboruvchi: {who}." if who else "Ogohlantirish yuborildi.",
        )
    )
    return tuple(sorted(steps, key=lambda s: (s.at is None, s.at or warning.sent_at)))


def _days(earlier: datetime, later: datetime) -> int:
    return max(0, round((later - earlier).total_seconds() / 86400))


def _money(w: ReportWriter, value: Decimal | None) -> str | None:
    return w.money(value) if value is not None else None


def _pct(w: ReportWriter, value: Decimal | None) -> str | None:
    return w.pct(value) if value is not None else None
