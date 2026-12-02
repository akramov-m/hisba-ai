from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Path

from hisba_ai.entrypoints.api.deps import UseCasesDep
from hisba_ai.entrypoints.api.docs import error_responses, explanation_response
from hisba_ai.entrypoints.api.schemas import ExplainIn, PromotionExplanationOut

router = APIRouter(prefix="/v1/promotions", tags=["promotions"])


@router.post(
    "/{promotionId}/explain",
    response_model=PromotionExplanationOut,
    summary="AI chat: explain a promotion and answer the shopper's question",
    responses={**explanation_response(), **error_responses(404, 422, 502)},
)
async def explain_promotion(
    promotion_id: Annotated[
        UUID,
        Path(alias="promotionId", description="`id` from hisba-main `/api/promotions`"),
    ],
    use_cases: UseCasesDep,
    body: Annotated[ExplainIn | None, Body()] = None,
) -> PromotionExplanationOut:
    """Loads the promotion from hisba-main, checks it with the same rules as every other check
    (code decides the verdict), then the language model words the answer from those facts only.

    The body is optional: without `question` the answer explains the result. If the model is
    unavailable (quota, no key) or its answer mentions a number that is not in the facts, a
    fixed-text answer is returned with `answerSource = template`; the request does not fail.
    Takes 1-4 seconds (one model call)."""
    question = body.question if body else None
    result = await use_cases.explain_promotion.execute(str(promotion_id), question)
    return PromotionExplanationOut.of(result)
