"""Uzbek (Latin) wording of check results. Templates, not an LLM: free, instant, and the text
always says exactly what the numbers say.

Wording is deliberately careful ("ma'lumotlarimizga ko'ra"): the verdict is based on the prices
observed on the site, not a legal ruling.
"""

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, tzinfo
from decimal import Decimal

from hisba_ai.domain.product import ProductInfo
from hisba_ai.domain.verdict import Fact, RuleResult, RuleStatus, Verdict

_CENTS = Decimal("0.01")
# How the currency is written after the amount; any other ISO code is shown as is ("29.99 USD").
_CURRENCY_UNITS: Mapping[str, str] = {"UZS": "so'm"}

_TITLES: Mapping[Verdict, str] = {
    Verdict.COMPLIANT: "Aksiya qoidaga mos",
    Verdict.VIOLATION: "Aksiya qoidaga mos emas",
    Verdict.INSUFFICIENT_DATA: "Ma'lumot yetarli emas",
    Verdict.NOT_REGULATED: "Qoida bu mahsulotga tegishli emas",
    Verdict.NO_PROMOTION: "Chegirma topilmadi",
    Verdict.PRODUCT_NOT_FOUND: "Mahsulot topilmadi",
    Verdict.AMBIGUOUS_PRODUCT: "Mahsulotni tanlang",
}

type _Template = Callable[["UzbekReportWriter", Mapping[str, Fact]], str]


class UzbekReportWriter:
    def __init__(self, display_tz: tzinfo) -> None:
        self._tz = display_tz

    # ------------------------------------------------------------------ ReportWriter
    def title(self, verdict: Verdict) -> str:
        return _TITLES[verdict]

    def summary(
        self, verdict: Verdict, results: Sequence[RuleResult], product: ProductInfo | None
    ) -> str:
        by_code = {r.code: r for r in results}
        source = self._source(product)
        match verdict:
            case Verdict.VIOLATION:
                lowest = by_code.get("lowest_price_30d")
                if lowest is not None and lowest.status is RuleStatus.FAILED:
                    f = lowest.facts
                    return (
                        f"{source} aksiyadan oldingi 30 kunda bu mahsulot "
                        f"{self.amount(f, 'reference_price')}ga sotilgan, ko'rsatilgan oldingi "
                        f"narx esa {self.amount(f, 'shown_old_price')}. Shuning uchun haqiqiy "
                        f"chegirma {self.pct(f['advertised_discount'])} emas, "
                        f"{self.pct(f['real_discount'])}."
                    )
                return f"{source} e'lon qilingan chegirma ko'rsatilgan narxlarga mos kelmaydi."
            case Verdict.COMPLIANT:
                return (
                    f"{source} ko'rsatilgan oldingi narx aksiyadan oldingi 30 kundagi eng past "
                    "narxdan oshmaydi."
                )
            case Verdict.INSUFFICIENT_DATA:
                lowest = by_code.get("lowest_price_30d")
                if lowest is not None and lowest.facts.get("reason") == "promotion_start_unknown":
                    return (
                        "Aksiya qachon boshlangani noma'lum (saytda aksiya narxi kuzatilmagan, "
                        "yorliqda sana yo'q), shuning uchun 30 kunlik eng past narx bilan "
                        "solishtirib bo'lmaydi. Aksiya boshlangan sanani kiriting."
                    )
                return (
                    "Bu mahsulotning aksiyadan oldingi 30 kunlik narx tarixi to'liq emas, "
                    "shuning uchun aniq xulosa berib bo'lmaydi."
                )
            case Verdict.NOT_REGULATED:
                return "Bu mahsulot toifasi 30 kunlik eng past narx qoidasi doirasiga kirmaydi."
            case Verdict.NO_PROMOTION:
                return "Bu mahsulotga chegirma (oldingi narx yoki foiz) ko'rsatilmagan."
            case Verdict.PRODUCT_NOT_FOUND:
                return (
                    "Rasmdagi mahsulot kuzatilayotgan saytlardan topilmadi. Mahsulot nomi va "
                    "modeli aniq ko'ringan rasm yuboring yoki narx yorlig'idagi QR kodni "
                    "skanerlang."
                )
            case Verdict.AMBIGUOUS_PRODUCT:
                return "Bir nechta o'xshash mahsulot topildi. Ro'yxatdan to'g'risini tanlang."

    def rule_message(self, result: RuleResult) -> str:
        template = _RULE_TEMPLATES.get((result.code, result.status))
        if template is None:
            return f"{result.code}: {result.status.value}"
        return template(self, result.facts)

    # ------------------------------------------------------------------ formatting
    def money(self, value: Fact, currency: Fact = "UZS") -> str:
        """``5 000 000 so'm``, ``29.99 USD``: the unit is the claim's real currency, never a
        hard-coded so'm. Fractions are kept (2 decimals), whole amounts are shown without."""
        if not isinstance(value, Decimal):
            return "—"
        integral = value == value.to_integral_value()
        amount = value.quantize(Decimal(1) if integral else _CENTS)
        text = f"{amount:,}".replace(",", " ")
        code = currency.upper() if isinstance(currency, str) and currency else "UZS"
        return f"{text} {_CURRENCY_UNITS.get(code, code)}"

    def amount(self, facts: Mapping[str, Fact], key: str) -> str:
        """A money fact in the currency the rule recorded (``facts["currency"]``)."""
        return self.money(facts.get(key), facts.get("currency"))

    def pct(self, value: Fact) -> str:
        if not isinstance(value, Decimal):
            return "—"
        return f"{value.normalize():f}%"

    def date(self, value: Fact) -> str:
        if not isinstance(value, datetime):
            return "—"
        return value.astimezone(self._tz).strftime("%d.%m.%Y")

    @staticmethod
    def _source(product: ProductInfo | None) -> str:
        site = (product.site_name or product.site_code) if product else None
        return f"{site} saytidagi narxlarga ko'ra," if site else "Ma'lumotlarimizga ko'ra,"


def _lowest_failed(w: UzbekReportWriter, f: Mapping[str, Fact]) -> str:
    return (
        f"Ko'rsatilgan oldingi narx {w.amount(f, 'shown_old_price')}, lekin "
        f"{w.date(f['window_start'])} - {w.date(f['window_end'])} oralig'ida eng past narx "
        f"{w.amount(f, 'reference_price')} bo'lgan ({w.date(f['reference_at'])}). Qoidaga ko'ra "
        f"oldingi narx {w.amount(f, 'reference_price')} deb ko'rsatilishi kerak edi."
    )


def _lowest_passed(w: UzbekReportWriter, f: Mapping[str, Fact]) -> str:
    return (
        f"Ko'rsatilgan oldingi narx {w.amount(f, 'shown_old_price')} "
        f"{w.date(f['window_start'])} - {w.date(f['window_end'])} oralig'idagi eng past narxdan "
        f"({w.amount(f, 'reference_price')}) oshmaydi."
    )


def _coverage(w: UzbekReportWriter, f: Mapping[str, Fact]) -> str:
    return f"{f['lookback_days']} kundan {f['observed_days']} kunida narx kuzatilgan."


def _coverage_short(w: UzbekReportWriter, f: Mapping[str, Fact]) -> str:
    if f.get("reason") == "promotion_start_unknown":
        return "Aksiya boshlanish sanasi noma'lum, narx tarixini baholab bo'lmadi."
    if "observed_days" not in f:
        return "Aksiyadan oldingi davr uchun narx tarixi yo'q."
    return (
        f"Narx tarixi to'liq emas: {f['lookback_days']} kundan faqat {f['observed_days']} "
        f"kunida kuzatuv bor (birinchi kuzatuv: {w.date(f['first_observation'])})."
    )


def _percent_failed(w: UzbekReportWriter, f: Mapping[str, Fact]) -> str:
    return (
        f"E'lon qilingan chegirma {w.pct(f['advertised_percent'])}, lekin ko'rsatilgan narxlar "
        f"bo'yicha u {w.pct(f['computed_percent'])}."
    )


def _percent_passed(w: UzbekReportWriter, f: Mapping[str, Fact]) -> str:
    return (
        f"E'lon qilingan {w.pct(f['advertised_percent'])} chegirma narxlarga mos "
        f"({w.pct(f['computed_percent'])})."
    )


def _current_warning(w: UzbekReportWriter, f: Mapping[str, Fact]) -> str:
    return (
        f"Saytdagi narx {w.amount(f, 'site_price')} ({w.date(f['observed_at'])}), rasmdagi aksiya "
        f"narxi {w.amount(f, 'claimed_price')}. Do'kon va sayt narxi farq qilishi mumkin."
    )


def _current_inconclusive(w: UzbekReportWriter, f: Mapping[str, Fact]) -> str:
    if f.get("reason") == "stale":
        return (
            f"Saytdagi oxirgi narx {w.date(f['observed_at'])} sanasiga tegishli, joriy narx bilan "
            "solishtirib bo'lmadi."
        )
    return "Saytda bu mahsulot narxi hali kuzatilmagan."


_RULE_TEMPLATES: Mapping[tuple[str, RuleStatus], _Template] = {
    ("lowest_price_30d", RuleStatus.FAILED): _lowest_failed,
    ("lowest_price_30d", RuleStatus.PASSED): _lowest_passed,
    ("lowest_price_30d", RuleStatus.INCONCLUSIVE): lambda w, f: (
        "Aksiya qachon boshlangani noma'lum: saytda aksiya narxi kuzatilmagan va yorliqda "
        "boshlanish sanasi ko'rsatilmagan, shuning uchun 30 kunlik davrni aniqlab bo'lmadi."
        if f.get("reason") == "promotion_start_unknown"
        else "Aksiya boshlanishidan oldingi 30 kun uchun narx ma'lumoti yo'q."
    ),
    ("lowest_price_30d", RuleStatus.SKIPPED): lambda w, f: (
        "Oldingi narx ko'rsatilmagan, 30 kunlik qoida tekshirilmadi."
    ),
    ("history_coverage", RuleStatus.PASSED): _coverage,
    ("history_coverage", RuleStatus.INCONCLUSIVE): _coverage_short,
    ("history_coverage", RuleStatus.SKIPPED): lambda w, f: "Chegirma e'lon qilinmagan.",
    ("discount_percent_matches", RuleStatus.PASSED): _percent_passed,
    ("discount_percent_matches", RuleStatus.FAILED): _percent_failed,
    ("discount_percent_matches", RuleStatus.SKIPPED): lambda w, f: (
        "Chegirma foizi yoki narxlardan biri ko'rsatilmagan."
    ),
    ("current_price_matches", RuleStatus.PASSED): lambda w, f: (
        f"Saytdagi joriy narx ({w.amount(f, 'site_price')}) aksiya narxiga teng."
    ),
    ("current_price_matches", RuleStatus.WARNING): _current_warning,
    ("current_price_matches", RuleStatus.INCONCLUSIVE): _current_inconclusive,
    ("current_price_matches", RuleStatus.SKIPPED): lambda w, f: "Narxlar saytning o'zidan olindi.",
    ("category_exemption", RuleStatus.EXEMPT): lambda w, f: (
        f'"{f["category"]}" toifasi bu qoida doirasiga kirmaydi.'
    ),
    ("category_exemption", RuleStatus.PASSED): lambda w, f: (
        f'"{f["category"]}" toifasiga qoida qo\'llaniladi.'
        if f.get("category")
        else "Mahsulot toifasi noma'lum, qoida qo'llanildi."
    ),
}
