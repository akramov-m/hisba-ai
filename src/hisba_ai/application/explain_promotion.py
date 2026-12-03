"""Use case for the AI chat: explain one promotion hisba-main detected, answering the user's
question if there is one.

Code decides, the model words: the promotion goes through the same ``PromotionEvaluator`` as
every other check, and the language model only explains that result from the facts it is given.
If the model fails, or its answer mentions an amount that is not in the facts, the user gets the
template answer instead; the endpoint never fails because of the model.
"""

from dataclasses import dataclass

from hisba_ai.application.evaluator import PromotionEvaluator
from hisba_ai.application.explanation_facts import build_facts
from hisba_ai.application.grounded import AnswerSource, grounded_text
from hisba_ai.application.legal_basis import legal_basis
from hisba_ai.application.report import CheckReport, ReportWriter
from hisba_ai.domain.errors import PromotionNotFoundError
from hisba_ai.domain.ports import Clock, ExplanationRequest, PromotionExplainer, PromotionSource
from hisba_ai.domain.product import PriceHistory
from hisba_ai.domain.promotion import Promotion
from hisba_ai.domain.verdict import RuleStatus

__all__ = ["AnswerSource", "ExplainPromotion", "PromotionExplanation", "template_answer"]


@dataclass(frozen=True, slots=True)
class PromotionExplanation:
    promotion: Promotion
    report: CheckReport
    answer: str
    answer_source: AnswerSource
    question: str | None = None
    model: str | None = None
    prompt_version: str | None = None


def template_answer(report: CheckReport) -> str:
    """The no-model answer: the verdict summary, one bullet per rule that applied, and the main
    legal provision."""
    lines = [report.summary]
    findings = [f"• {o.message}" for o in report.rules if o.result.status is not RuleStatus.SKIPPED]
    if findings:
        lines += ["", *findings]
    legal = legal_basis(report.verdict)
    if legal:
        main = legal[0]
        lines += [
            "",
            f"Huquqiy asos: {main.provision.cite_as}. {main.assessment}",
        ]
    return "\n".join(lines)


class ExplainPromotion:
    def __init__(
        self,
        *,
        promotions: PromotionSource,
        evaluator: PromotionEvaluator,
        explainer: PromotionExplainer,
        writer: ReportWriter,
        clock: Clock,
    ) -> None:
        self._promotions = promotions
        self._evaluator = evaluator
        self._explainer = explainer
        self._writer = writer
        self._clock = clock

    async def execute(self, promotion_id: str, question: str | None = None) -> PromotionExplanation:
        promotion = await self._promotions.get_promotion(promotion_id)
        if promotion is None:
            raise PromotionNotFoundError(f"promotion {promotion_id} not found")

        history = PriceHistory(product_id=promotion.product.id, points=promotion.history)
        report = self._evaluator.evaluate(
            promotion.claim(),
            promotion.product,
            history,
            self._clock(),
            known_start=promotion.started_at,
        )
        facts = build_facts(promotion, report, self._writer)
        question = question.strip() if question and question.strip() else None

        answer = await grounded_text(
            self._explainer,
            ExplanationRequest(facts, question),
            fallback=template_answer(report),
            subject=f"promotion={promotion.id}",
        )
        return PromotionExplanation(
            promotion=promotion,
            report=report,
            answer=answer.text,
            answer_source=answer.source,
            question=question,
            model=answer.model,
            prompt_version=answer.prompt_version,
        )
