from typing import Annotated

from fastapi import APIRouter, File, Request, UploadFile

from hisba_ai.entrypoints.api.deps import UseCasesDep
from hisba_ai.entrypoints.api.docs import error_responses, report_response
from hisba_ai.entrypoints.api.errors import UploadTooLargeError
from hisba_ai.entrypoints.api.schemas import CheckReportOut, CodeCheckIn, ManualCheckIn

router = APIRouter(prefix="/v1/checks", tags=["checks"])


@router.post(
    "/photo",
    response_model=CheckReportOut,
    summary="Check a photo of a price tag, banner or product page",
    responses={**report_response(), **error_responses(413, 422, 502)},
)
async def check_photo(
    request: Request,
    use_cases: UseCasesDep,
    image: Annotated[
        UploadFile,
        File(description="JPEG / PNG / WebP photo, up to `maxUploadMb` (see /v1/meta)"),
    ],
) -> CheckReportOut:
    """A QR on the label (if any) identifies the product for free; the AI reads the prices.
    Takes 2-5 seconds (one AI call). Show a loader."""
    limit: int = request.app.state.max_upload_bytes
    data = await image.read(limit + 1)
    if len(data) > limit:
        raise UploadTooLargeError(f"image is larger than {limit // (1024 * 1024)} MB")
    return CheckReportOut.of(await use_cases.check_photo.execute(data))


@router.post(
    "/code",
    response_model=CheckReportOut,
    summary="Check a scanned shelf-label QR code (no AI, instant)",
    responses={**report_response(), **error_responses(422, 502)},
)
async def check_code(body: CodeCheckIn, use_cases: UseCasesDep) -> CheckReportOut:
    """The app scans the QR itself and sends the decoded text. The promotion checked is the one
    the site shows (its own old price), so `claim.source` is `code`."""
    return CheckReportOut.of(await use_cases.check_code.execute(body.text))


@router.post(
    "/manual",
    response_model=CheckReportOut,
    summary="Check after choosing a candidate or correcting the prices",
    responses={**report_response(), **error_responses(422, 502)},
)
async def check_manual(body: ManualCheckIn, use_cases: UseCasesDep) -> CheckReportOut:
    """Use after `ambiguous_product` (send the chosen `productId`) or after the user corrected
    prices of a `needsReview` result. No AI call."""
    return CheckReportOut.of(
        await use_cases.check_manual.execute(body.to_claim(), product_id=body.product_id)
    )
