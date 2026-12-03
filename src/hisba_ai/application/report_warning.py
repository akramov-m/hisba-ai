"""Use case: a fake-discount warning from hisba-main -> PDF report with AI analysis -> e-mail.

Steps: re-check the promotion with this service's rules (same ``PromotionEvaluator`` as every
check, with hisba-main's start), let the language model write the analysis from the facts
(guarded, template fallback), lay out the dossier as a PDF, and mail it to the recipients.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from hisba_ai.application.evaluator import PromotionEvaluator
from hisba_ai.application.grounded import grounded_text
from hisba_ai.application.report import ReportWriter
from hisba_ai.application.warning_dossier import (
    DossierRenderer,
    WarningDossier,
    build_dossier,
    signal_texts,
    template_analysis,
    warning_facts,
    warning_legal_basis,
)
from hisba_ai.domain.ports import (
    Attachment,
    Clock,
    ExplanationRequest,
    Mailer,
    OutgoingMail,
    PromotionExplainer,
)
from hisba_ai.domain.product import PriceHistory
from hisba_ai.domain.warning import PromotionWarning

logger = logging.getLogger(__name__)

PDF = "application/pdf"


@dataclass(frozen=True, slots=True)
class WarningDocument:
    dossier: WarningDossier
    pdf: bytes
    filename: str


@dataclass(frozen=True, slots=True)
class WarningDelivery:
    document: WarningDocument
    recipients: tuple[str, ...]


class ReportPromotionWarning:
    def __init__(
        self,
        *,
        evaluator: PromotionEvaluator,
        analyst: PromotionExplainer,
        renderer: DossierRenderer,
        mailer: Mailer,
        writer: ReportWriter,
        clock: Clock,
        recipients: Sequence[str],
    ) -> None:
        self._evaluator = evaluator
        self._analyst = analyst
        self._renderer = renderer
        self._mailer = mailer
        self._writer = writer
        self._clock = clock
        self._recipients = tuple(recipients)

    async def prepare(self, warning: PromotionWarning) -> WarningDocument:
        """The PDF only, nothing is sent (CLI preview, tests)."""
        promotion = warning.promotion
        now = self._clock()
        report = self._evaluator.evaluate(
            promotion.claim(),
            promotion.product,
            PriceHistory(product_id=promotion.product.id, points=promotion.history),
            now,
            known_start=promotion.started_at,
        )
        analysis = await grounded_text(
            self._analyst,
            ExplanationRequest(warning_facts(warning, report, self._writer)),
            fallback=template_analysis(
                report,
                signal_texts(warning, self._writer),
                warning_legal_basis(warning, report),
            ),
            subject=f"warning={warning.fake_discount.id}",
        )
        dossier = build_dossier(warning, report, analysis, self._writer, now)
        pdf = await self._renderer.render(dossier)
        logger.info(
            "warning report ready fake_discount=%s verdict=%s analysis=%s size=%d",
            warning.fake_discount.id,
            report.verdict.value,
            dossier.analysis.source.value,
            len(pdf),
        )
        return WarningDocument(dossier=dossier, pdf=pdf, filename=_filename(dossier))

    async def execute(self, warning: PromotionWarning) -> WarningDelivery:
        document = await self.prepare(warning)
        await self._mailer.send(
            OutgoingMail(
                to=self._recipients,
                subject=_subject(document.dossier),
                text=_body(document.dossier),
                attachments=(Attachment(document.filename, document.pdf, PDF),),
            )
        )
        logger.info(
            "warning report sent fake_discount=%s message=%s recipients=%d",
            warning.fake_discount.id,
            warning.message_id,
            len(self._recipients),
        )
        return WarningDelivery(document=document, recipients=self._recipients)


def _filename(dossier: WarningDossier) -> str:
    fd = dossier.warning.fake_discount
    return f"hisba-ogohlantirish-{dossier.generated_at:%Y%m%d}-{fd.id[:8]}.pdf"


def _subject(dossier: WarningDossier) -> str:
    product = dossier.warning.promotion.product
    site = product.site_name or product.site_code
    return f"Hisba: soxta chegirma ogohlantirishi - {product.name} ({site})"


def _body(dossier: WarningDossier) -> str:
    product = dossier.warning.promotion.product
    lines = [
        "Assalomu alaykum.",
        "",
        "Hisba tizimi quyidagi aksiyada soxta chegirma belgilarini aniqladi:",
        "",
        f"Mahsulot: {product.name}",
        f"Sayt: {product.site_name or product.site_code}",
    ]
    if product.url:
        lines.append(f"Havola: {product.url}")
    lines += ["", f"Xulosa: {dossier.report.title}. {dossier.report.summary}", ""]
    lines += [f"- {f.label}: {f.value}" for f in dossier.figures]
    lines += [
        "",
        "AI tahlili, dalillar ketma-ketligi, narx diagrammalari va to'liq narx tarixi ilova "
        "qilingan PDF faylda.",
        "",
        "Xulosa saytda kuzatilgan narxlarga asoslangan va huquqiy qaror hisoblanmaydi.",
        "",
        "Hisba",
    ]
    return "\n".join(lines)
