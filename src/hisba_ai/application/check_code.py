"""Entry point: the user scanned a QR code on a shelf label in the store.

No AI is involved: the code points to the product page, and the prices to check are the ones
the site itself shows (taken from the newest observation in the history).
"""

from hisba_ai.application.check_results import CheckRecorder
from hisba_ai.application.report import CheckReport
from hisba_ai.application.verify_promotion import VerifyPromotion
from hisba_ai.domain.claim import ClaimSource, PromotionClaim
from hisba_ai.domain.errors import UnsupportedCodeError
from hisba_ai.domain.ports import LinkResolver


class CheckCode:
    def __init__(
        self, *, links: LinkResolver, verify: VerifyPromotion, recorder: CheckRecorder
    ) -> None:
        self._links = links
        self._verify = verify
        self._recorder = recorder

    async def execute(self, text: str) -> CheckReport:
        ref = self._links.resolve(text)
        if ref is None:
            raise UnsupportedCodeError("the code does not point to a product on a tracked site")
        claim = PromotionClaim(source=ClaimSource.CODE, site_code=ref.site_code)
        report = await self._verify.execute(claim, ref=ref)
        await self._recorder.record(report)
        return report
