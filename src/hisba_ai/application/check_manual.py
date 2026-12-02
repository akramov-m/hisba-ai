"""Entry point: the client sends the claim itself.

Used after an "ambiguous product" answer (the user picked one of the candidates, so the
request carries ``product_id``) and for correcting prices the model misread.
"""

from hisba_ai.application.check_results import CheckRecorder
from hisba_ai.application.report import CheckReport
from hisba_ai.application.verify_promotion import VerifyPromotion
from hisba_ai.domain.claim import PromotionClaim


class CheckManual:
    def __init__(self, *, verify: VerifyPromotion, recorder: CheckRecorder) -> None:
        self._verify = verify
        self._recorder = recorder

    async def execute(self, claim: PromotionClaim, *, product_id: str | None) -> CheckReport:
        report = await self._verify.execute(claim, product_id=product_id)
        await self._recorder.record(report)
        return report
