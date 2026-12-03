"""``DossierRenderer`` producing the warning report as an A4 PDF (reportlab + matplotlib charts).

Layout only: every number and sentence comes from the dossier (code) or its AI analysis.
Order follows how a person checks a case: conclusion and key numbers, the AI analysis, the
evidence in time order, the charts, the rule-by-rule check, the product, and the full price
history as an appendix.
"""

import asyncio
import threading
from collections.abc import Sequence
from datetime import datetime, tzinfo
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import matplotlib
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    CondPageBreak,
    Flowable,
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from hisba_ai.application.grounded import AnswerSource
from hisba_ai.application.report import ReportWriter
from hisba_ai.application.warning_dossier import Tone, WarningDossier
from hisba_ai.domain.product import Availability, PricePoint
from hisba_ai.domain.verdict import RuleStatus, Verdict
from hisba_ai.infrastructure.pdf.charts import comparison_chart, price_history_chart

# ---------------------------------------------------------------------------- look
TEXT = colors.HexColor("#191919")
TEXT_2 = colors.HexColor("#666666")
RULE = colors.HexColor("#d9d9d9")
PANEL = colors.HexColor("#f6f6f6")
CRITICAL = colors.HexColor("#dc3c3d")
CRITICAL_BG = colors.HexColor("#fdeeee")
GOOD = colors.HexColor("#0aac23")
GOOD_BG = colors.HexColor("#ebf7ed")
WARNING = colors.HexColor("#fbb315")
WARNING_BG = colors.HexColor("#fff6e0")
WINDOW_BG = colors.HexColor("#f2f2f2")

_TONE = {
    Tone.BAD: (CRITICAL, CRITICAL_BG),
    Tone.GOOD: (GOOD, GOOD_BG),
    Tone.NEUTRAL: (RULE, colors.white),
}
_VERDICT_TONE = {
    Verdict.VIOLATION: (CRITICAL, CRITICAL_BG),
    Verdict.COMPLIANT: (GOOD, GOOD_BG),
}

# ---------------------------------------------------------------------------- wording
_RULE_NAMES = {
    "category_exemption": "Toifa istisnosi",
    "lowest_price_30d": "30 kunlik eng past narx",
    "history_coverage": "Narx tarixining to'liqligi",
    "discount_percent_matches": "Chegirma foizining to'g'riligi",
    "current_price_matches": "Saytdagi joriy narx",
}
_STATUS = {
    RuleStatus.PASSED: "Bajarildi",
    RuleStatus.FAILED: "Buzilgan",
    RuleStatus.WARNING: "Shubhali",
    RuleStatus.INCONCLUSIVE: "Aniqlab bo'lmadi",
    RuleStatus.SKIPPED: "Qo'llanilmadi",
    RuleStatus.EXEMPT: "Istisno",
}
_AVAILABILITY = {
    Availability.IN_STOCK: "Sotuvda",
    Availability.OUT_OF_STOCK: "Sotuvda yo'q",
    Availability.PRE_ORDER: "Oldindan buyurtma",
    Availability.UNKNOWN: "Noma'lum",
}
_DISCLAIMER = "Xulosa saytda kuzatilgan narxlarga asoslangan va huquqiy qaror hisoblanmaydi."

# ---------------------------------------------------------------------------- fonts
FONT = "HisbaSans"
FONT_BOLD = "HisbaSans-Bold"
_fonts_lock = threading.Lock()


def _register_fonts() -> None:
    """DejaVu Sans ships with matplotlib, so Uzbek and Cyrillic text render without system
    fonts (the Docker image has none)."""
    with _fonts_lock:
        if FONT in pdfmetrics.getRegisteredFontNames():
            return
        ttf = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
        pdfmetrics.registerFont(TTFont(FONT, str(ttf / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont(FONT_BOLD, str(ttf / "DejaVuSans-Bold.ttf")))
        pdfmetrics.registerFontFamily(FONT, normal=FONT, bold=FONT_BOLD)


def _style(name: str, **kw: object) -> ParagraphStyle:
    base: dict[str, object] = {
        "fontName": FONT,
        "fontSize": 9,
        "leading": 12.6,
        "textColor": TEXT,
        "alignment": TA_LEFT,
    }
    base.update(kw)
    return ParagraphStyle(name, **base)  # type: ignore[arg-type]


class _Styles:
    def __init__(self) -> None:
        self.body = _style("body")
        self.small = _style("small", fontSize=7.6, leading=10, textColor=TEXT_2)
        self.cell = _style("cell", fontSize=8, leading=10.4)
        self.cell_bold = _style("cell_bold", fontName=FONT_BOLD, fontSize=8, leading=10.4)
        self.title = _style("title", fontName=FONT_BOLD, fontSize=17, leading=21)
        self.subtitle = _style("subtitle", fontSize=10.5, leading=14, textColor=TEXT_2)
        self.h2 = _style(
            "h2", fontName=FONT_BOLD, fontSize=12, leading=15, spaceBefore=10, spaceAfter=5
        )
        self.verdict = _style("verdict", fontName=FONT_BOLD, fontSize=12, leading=15)
        self.figure_label = _style("figure_label", fontSize=7.2, leading=9, textColor=TEXT_2)
        self.figure_value = _style("figure_value", fontName=FONT_BOLD, fontSize=9.6, leading=12)
        self.figure_note = _style("figure_note", fontSize=6.8, leading=8.4, textColor=TEXT)
        self.bullet = _style("bullet", leftIndent=10, bulletIndent=0, spaceBefore=1)


def _p(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(text).replace("\n", "<br/>"), style)


# ---------------------------------------------------------------------------- renderer
class PdfDossierRenderer:
    def __init__(self, writer: ReportWriter, display_tz: tzinfo) -> None:
        self._w = writer
        self._tz = display_tz
        self._lock = threading.Lock()  # matplotlib and reportlab fonts are not thread-safe

    async def render(self, dossier: WarningDossier) -> bytes:
        return await asyncio.to_thread(self._render_locked, dossier)

    def _render_locked(self, dossier: WarningDossier) -> bytes:
        with self._lock:
            return self.render_sync(dossier)

    def render_sync(self, dossier: WarningDossier) -> bytes:
        _register_fonts()
        s = _Styles()
        out = BytesIO()
        product = dossier.warning.promotion.product
        doc = SimpleDocTemplate(
            out,
            pagesize=A4,
            leftMargin=16 * mm,
            rightMargin=16 * mm,
            topMargin=19 * mm,
            bottomMargin=17 * mm,
            title=f"Soxta chegirma ogohlantirishi - {product.name}",
            author="Hisba",
            subject="Soxta chegirma bo'yicha ogohlantirish",
            creator="hisba-ai",
        )
        width = doc.width
        story: list[Flowable] = []
        story += self._header(dossier, s, width)
        story += self._analysis(dossier, s, width)
        story += self._steps(dossier, s, width)
        story += self._charts(dossier, s, width)
        story += self._rules(dossier, s, width)
        story += self._legal(dossier, s, width)
        story += self._product(dossier, s, width)
        story += self._history(dossier, s, width)
        story += self._method(s)

        def decorate(canvas: Canvas, _doc: SimpleDocTemplate) -> None:
            self._page_frame(canvas, dossier)

        doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
        return out.getvalue()

    # ------------------------------------------------------------------ page frame
    def _page_frame(self, canvas: Canvas, dossier: WarningDossier) -> None:
        width, height = A4
        left, right = 16 * mm, width - 16 * mm
        canvas.saveState()
        canvas.setFont(FONT_BOLD, 8)
        canvas.setFillColor(TEXT)
        canvas.drawString(left, height - 11 * mm, "HISBA")
        canvas.setFont(FONT, 8)
        canvas.setFillColor(TEXT_2)
        canvas.drawString(left + 12 * mm, height - 11 * mm, "Soxta chegirma ogohlantirishi")
        canvas.drawRightString(
            right, height - 11 * mm, f"No {dossier.warning.fake_discount.id[:8]}"
        )
        canvas.setStrokeColor(RULE)
        canvas.setLineWidth(0.6)
        canvas.line(left, height - 13 * mm, right, height - 13 * mm)
        canvas.line(left, 12 * mm, right, 12 * mm)
        canvas.setFont(FONT, 7)
        canvas.drawString(left, 8 * mm, _DISCLAIMER)
        canvas.drawRightString(right, 8 * mm, f"Sahifa {canvas.getPageNumber()}")
        canvas.restoreState()

    # ------------------------------------------------------------------ sections
    def _header(self, d: WarningDossier, s: _Styles, width: float) -> list[Flowable]:
        fd, p = d.warning.fake_discount, d.warning.promotion
        product = p.product
        site = product.site_name or product.site_code
        sender = d.warning.sent_by
        who = (sender.full_name or sender.email) if sender else None
        meta_rows = [
            ("Ogohlantirish ID", fd.id),
            ("Aksiya ID", p.id),
            ("Yuborilgan", self._when(d.warning.sent_at) + (f", {who}" if who else "")),
            ("hisba-main aniqlagan", self._when(fd.detected_at)),
            ("Hisobot tayyorlangan", self._when(d.generated_at)),
        ]
        meta = Table(
            [[_p(k, s.small), _p(v, s.cell)] for k, v in meta_rows],
            colWidths=[38 * mm, width - 38 * mm],
        )
        meta.setStyle(_plain_table(padding=1.5))

        border, background = _VERDICT_TONE.get(d.report.verdict, (WARNING, WARNING_BG))
        banner_body: list[Flowable] = [
            _p(d.report.title, s.verdict),
            Spacer(1, 2),
            _p(d.report.summary, s.body),
        ]
        if d.signals:
            banner_body += [Spacer(1, 5), _p("hisba-main aniqlagan belgilar:", s.cell_bold)]
            banner_body += [Paragraph(escape(t), s.bullet, bulletText="•") for t in d.signals]
        banner = Table([[banner_body]], colWidths=[width])
        banner.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), background),
                    ("LINEBEFORE", (0, 0), (0, -1), 3, border),
                    ("LEFTPADDING", (0, 0), (-1, -1), 9),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                    ("TOPPADDING", (0, 0), (-1, -1), 7),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
        return [
            _p("Soxta chegirma bo'yicha ogohlantirish", s.title),
            Spacer(1, 3),
            _p(f"{product.name} · {site}", s.subtitle),
            Spacer(1, 8),
            meta,
            Spacer(1, 9),
            banner,
            Spacer(1, 9),
            self._figures(d, s, width),
        ]

    def _figures(self, d: WarningDossier, s: _Styles, width: float) -> Table:
        cells: list[list[Flowable]] = []
        for f in d.figures:
            cell: list[Flowable] = [
                _p(f.label, s.figure_label),
                Spacer(1, 2),
                _p(f.value, s.figure_value),
            ]
            if f.note:
                cell += [Spacer(1, 2), _p(f.note, s.figure_note)]
            cells.append(cell)
        n = max(1, len(cells))
        table = Table([cells], colWidths=[width / n] * n)
        commands: list[Any] = [
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ]
        for i, f in enumerate(d.figures):
            line, background = _TONE[f.tone]
            commands += [
                ("BACKGROUND", (i, 0), (i, 0), background if f.tone is not Tone.NEUTRAL else PANEL),
                ("LINEABOVE", (i, 0), (i, 0), 2.5, line if f.tone is not Tone.NEUTRAL else RULE),
            ]
        table.setStyle(TableStyle(commands))
        return table

    def _analysis(self, d: WarningDossier, s: _Styles, width: float) -> list[Flowable]:
        a = d.analysis
        if a.source is AnswerSource.AI:
            note = (
                f"Sun'iy intellekt ({a.model}, {a.prompt_version}) faqat ushbu hisobotdagi "
                "faktlar asosida yozgan; matndagi summalar avtomatik tekshirilgan. Xulosani "
                "model emas, qoidalar asosidagi dastur chiqargan."
            )
        else:
            note = (
                "AI tahlili bu safar mavjud bo'lmadi; matn qoidalar natijalaridan avtomatik "
                "tuzilgan."
            )
        # One table row per paragraph / bullet, so a long analysis splits across pages instead
        # of jumping whole to the next one.
        rows: list[list[Flowable]] = []
        commands: list[Any] = [
            ("BACKGROUND", (0, 0), (-1, -1), PANEL),
            ("LEFTPADDING", (0, 0), (-1, -1), 9),
            ("RIGHTPADDING", (0, 0), (-1, -1), 9),
            ("TOPPADDING", (0, 0), (-1, -1), 1),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
            ("TOPPADDING", (0, 0), (-1, 0), 7),
            ("BOTTOMPADDING", (0, -1), (-1, -1), 7),
        ]
        for i, block in enumerate(_blocks(a.text) or ["—"]):
            if block.startswith(("•", "- ")):
                rows.append([Paragraph(escape(block[1:].strip()), s.bullet, bulletText="•")])
                continue
            if i > 0:
                commands.append(("TOPPADDING", (0, i), (-1, i), 6))
            rows.append([Paragraph(escape(block), s.body)])
        panel = Table(rows, colWidths=[width])
        panel.setStyle(TableStyle(commands))
        return [
            CondPageBreak(60 * mm),
            _p("1. AI tahlili", s.h2),
            _p(note, s.small),
            Spacer(1, 4),
            panel,
        ]

    def _steps(self, d: WarningDossier, s: _Styles, width: float) -> list[Flowable]:
        rows: list[list[object]] = [
            [_p("No", s.small), _p("Sana", s.small), _p("Hodisa", s.small), _p("Tafsilot", s.small)]
        ]
        for i, step in enumerate(d.steps, start=1):
            rows.append(
                [
                    _p(str(i), s.cell_bold),
                    _p(self._w.date(step.at) if step.at else "—", s.cell),
                    _p(step.title, s.cell_bold),
                    _p(step.detail, s.cell),
                ]
            )
        table = Table(
            rows,
            colWidths=[9 * mm, 21 * mm, 40 * mm, width - 70 * mm],
            repeatRows=1,
        )
        commands = _grid_table()
        for i, step in enumerate(d.steps, start=1):
            if step.tone is not Tone.NEUTRAL:
                line, background = _TONE[step.tone]
                commands += [
                    ("BACKGROUND", (0, i), (0, i), background),
                    ("LINEBEFORE", (0, i), (0, i), 2.5, line),
                ]
        table.setStyle(TableStyle(commands))
        return [
            CondPageBreak(50 * mm),
            _p("2. Dalillar ketma-ketligi", s.h2),
            _p(
                "Voqealar vaqt bo'yicha. Qizil belgi aksiyaga qarshi dalil, yashil esa "
                "qonuniy eski narx bo'lishi kerak bo'lgan qiymat.",
                s.small,
            ),
            Spacer(1, 4),
            table,
        ]

    def _charts(self, d: WarningDossier, s: _Styles, width: float) -> list[Flowable]:
        def money(value: Decimal) -> str:
            return self._w.money(value)

        history = _image(price_history_chart(d, self._tz, money), width)
        comparison = _image(comparison_chart(d, money), width)
        return [
            KeepTogether(
                [
                    _p("3. Narx dinamikasi", s.h2),
                    _p(
                        "Ko'k chiziq saytdagi narx. Kulrang fon aksiyadan oldingi 30 kunlik "
                        "tekshiruv oralig'i, qizil fon aksiya davri. Qizil punktir saytda "
                        "ko'rsatilgan eski narx, yashil punktir shu 30 kundagi eng past narx "
                        "(qonuniy eski narx).",
                        s.small,
                    ),
                    Spacer(1, 4),
                    history,
                ]
            ),
            KeepTogether(
                [
                    _p("4. Narxlar taqqoslanishi", s.h2),
                    _p(
                        "Aksiyada ko'rsatilgan eski narx aksiyadan oldingi 30 kundagi narxlar "
                        "bilan. Qonunga ko'ra eski narx yashil ustundan oshmasligi kerak.",
                        s.small,
                    ),
                    Spacer(1, 4),
                    comparison,
                ]
            ),
        ]

    def _rules(self, d: WarningDossier, s: _Styles, width: float) -> list[Flowable]:
        rows: list[list[object]] = [
            [_p("Qoida", s.small), _p("Holat", s.small), _p("Natija", s.small)]
        ]
        commands = _grid_table()
        for i, outcome in enumerate(d.report.rules, start=1):
            r = outcome.result
            rows.append(
                [
                    _p(_RULE_NAMES.get(r.code, r.code) + (" *" if r.critical else ""), s.cell),
                    _p(_STATUS[r.status], s.cell_bold),
                    _p(outcome.message, s.cell),
                ]
            )
            if r.status is RuleStatus.FAILED:
                commands.append(("BACKGROUND", (1, i), (1, i), CRITICAL_BG))
            elif r.status is RuleStatus.PASSED:
                commands.append(("BACKGROUND", (1, i), (1, i), GOOD_BG))
            elif r.status in (RuleStatus.WARNING, RuleStatus.INCONCLUSIVE):
                commands.append(("BACKGROUND", (1, i), (1, i), WARNING_BG))
        table = Table(rows, colWidths=[45 * mm, 26 * mm, width - 71 * mm], repeatRows=1)
        table.setStyle(TableStyle(commands))
        return [
            CondPageBreak(45 * mm),
            _p("5. Qoidalar bo'yicha mustaqil tekshiruv", s.h2),
            _p(
                "hisba-ai aksiyani hisba-main'dan alohida, o'z qoidalari bilan qayta tekshirdi. "
                "* belgili qoidalar hal qiluvchi.",
                s.small,
            ),
            Spacer(1, 4),
            table,
        ]

    def _legal(self, d: WarningDossier, s: _Styles, width: float) -> list[Flowable]:
        if not d.legal:
            return []
        rows: list[list[object]] = [
            [
                _p("Hujjat va modda", s.small),
                _p("Talab", s.small),
                _p("Bu holatga nisbatan", s.small),
            ]
        ]
        for item in d.legal:
            p = item.provision
            source = Paragraph(
                f"<b>{escape(p.provision)}</b><br/>{escape(p.act)}<br/>"
                f'<link href="{escape(p.url)}" color="#1b64be">lex.uz</link>',
                s.cell,
            )
            rows.append([source, _p(p.requirement, s.cell), _p(item.assessment, s.cell)])
        table = Table(rows, colWidths=[52 * mm, 62 * mm, width - 114 * mm], repeatRows=1)
        table.setStyle(TableStyle(_grid_table()))
        return [
            CondPageBreak(60 * mm),
            _p("6. Huquqiy asos", s.h2),
            _p(
                "Aksiyaga tegishli qonunchilik talablari va kuzatilgan narxlarning ularga "
                "munosabati. Bu huquqiy qaror emas: yakuniy bahoni vakolatli organ beradi.",
                s.small,
            ),
            Spacer(1, 4),
            table,
        ]

    def _product(self, d: WarningDossier, s: _Styles, width: float) -> list[Flowable]:
        product = d.warning.promotion.product
        link = (
            Paragraph(
                f'<link href="{escape(product.url)}" color="#1b64be">{escape(product.url)}</link>',
                s.cell,
            )
            if product.url
            else _p("—", s.cell)
        )
        rows = [
            [_p("Nomi", s.small), _p(product.name, s.cell)],
            [
                _p("Brend / model", s.small),
                _p(f"{product.brand or '—'} / {product.model or '—'}", s.cell),
            ],
            [_p("Toifa", s.small), _p(product.category or "—", s.cell)],
            [_p("Sayt", s.small), _p(product.site_name or product.site_code, s.cell)],
            [_p("Havola", s.small), link],
            [_p("Mahsulot ID", s.small), _p(product.id, s.cell)],
        ]
        table = Table(rows, colWidths=[38 * mm, width - 38 * mm])
        table.setStyle(_plain_table(padding=2))
        return [CondPageBreak(40 * mm), _p("7. Mahsulot", s.h2), table]

    def _history(self, d: WarningDossier, s: _Styles, width: float) -> list[Flowable]:
        p = d.warning.promotion
        points: Sequence[PricePoint] = sorted(p.history, key=lambda pt: pt.at)
        win = p.before_30_days
        end = p.ended_at
        header = ["Sana", "Narx", "Eski narx", "Chegirma", "Holati", "Davr"]
        rows: list[list[object]] = [[_p(h, s.small) for h in header]]
        commands = _grid_table()
        for i, pt in enumerate(points, start=1):
            if pt.at >= p.started_at and (end is None or pt.at < end):
                period, background = "Aksiya", CRITICAL_BG
            elif win.start <= pt.at < win.end:
                period, background = "30 kunlik oyna", WINDOW_BG
            elif pt.at < win.start:
                period, background = "Oldinroq", None
            else:
                period, background = "Aksiyadan keyin", None
            rows.append(
                [
                    _p(self._w.date(pt.at), s.cell),
                    _p(self._w.money(pt.amount), s.cell),
                    _p(self._w.money(pt.old_amount) if pt.old_amount else "—", s.cell),
                    _p(self._w.pct(pt.discount_percent) if pt.discount_percent else "—", s.cell),
                    _p(_AVAILABILITY[pt.availability], s.cell),
                    _p(period, s.cell),
                ]
            )
            if background is not None:
                commands.append(("BACKGROUND", (0, i), (-1, i), background))
        table = Table(
            rows,
            colWidths=[22 * mm, 31 * mm, 31 * mm, 20 * mm, 30 * mm, width - 134 * mm],
            repeatRows=1,
        )
        table.setStyle(TableStyle(commands))
        return [
            CondPageBreak(60 * mm),
            _p("Ilova. To'liq narx tarixi", s.h2),
            _p(
                f"{len(points)} ta kuzatuv (hisba-crawler, kuniga bir marta). Sotuvda yo'q "
                "kunlardagi narx hisobga olinmaydi.",
                s.small,
            ),
            Spacer(1, 4),
            table,
        ]

    def _method(self, s: _Styles) -> list[Flowable]:
        return [
            Spacer(1, 10),
            _p("Qanday tekshirildi", s.h2),
            _p(
                "Qoida (Vazirlar Mahkamasining 2025-yil 21-oktabrdagi 662-son qarori, Chakana "
                "savdo qoidalari): aksiyada ko'rsatilgan eski narx chegirma e'lon qilinishidan "
                "oldingi 30 kundagi eng past narxdan oshmasligi kerak. Huquqiy moddalarni kod "
                "tanlaydi; sun'iy intellekt faqat shu ro'yxatdagi moddalarga tayanadi. "
                "Narxlar hisba-crawler tomonidan saytdan "
                "har kuni yig'iladi va hisba-main'da saqlanadi. hisba-main soxta chegirma "
                "belgilarini avtomatik aniqlaydi, hisba-ai esa shu aksiyani o'z qoidalari bilan "
                "qayta tekshiradi. Sun'iy intellekt faqat tayyor natijani tushuntiradi, qaror "
                "chiqarmaydi. " + _DISCLAIMER,
                s.small,
            ),
        ]

    # ------------------------------------------------------------------ helpers
    def _when(self, value: datetime | None) -> str:
        if value is None:
            return "—"
        return value.astimezone(self._tz).strftime("%d.%m.%Y %H:%M")


def _blocks(text: str) -> list[str]:
    """Paragraphs and bullet lines of the analysis text, in order."""
    blocks: list[str] = []
    paragraph: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("•", "- ")):
            if paragraph:
                blocks.append(" ".join(paragraph))
                paragraph = []
            if line:
                blocks.append(line)
            continue
        paragraph.append(line)
    if paragraph:
        blocks.append(" ".join(paragraph))
    return blocks


def _image(png: bytes, width: float) -> Image:
    image = Image(BytesIO(png))
    scale = width / image.imageWidth
    image.drawWidth = width
    image.drawHeight = image.imageHeight * scale
    return image


def _plain_table(padding: float) -> TableStyle:
    return TableStyle(
        [
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), padding),
            ("BOTTOMPADDING", (0, 0), (-1, -1), padding),
        ]
    )


def _grid_table() -> list[Any]:
    """TableStyle commands (reportlab's command tuples are heterogeneous)."""
    return [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, TEXT_2),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, RULE),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
