from fastapi import APIRouter, Request

from hisba_ai.config import Settings
from hisba_ai.domain.verdict import Verdict
from hisba_ai.entrypoints.api.schemas import MetaOut, Tone, VerdictInfoOut
from hisba_ai.entrypoints.container import build_report_writer, build_rules

router = APIRouter(prefix="/v1", tags=["meta"])

ACCEPTED_IMAGE_TYPES = ["image/jpeg", "image/png", "image/webp"]

_TONES: dict[Verdict, Tone] = {
    Verdict.COMPLIANT: "success",
    Verdict.VIOLATION: "danger",
    Verdict.INSUFFICIENT_DATA: "warning",
    Verdict.NOT_REGULATED: "neutral",
    Verdict.NO_PROMOTION: "neutral",
    Verdict.PRODUCT_NOT_FOUND: "warning",
    Verdict.AMBIGUOUS_PRODUCT: "info",
}


def build_meta(settings: Settings) -> MetaOut:
    writer = build_report_writer(settings)
    return MetaOut(
        verdicts=[VerdictInfoOut(code=v, title=writer.title(v), tone=_TONES[v]) for v in Verdict],
        rule_codes=[rule.code for rule in build_rules(settings)],
        sites=sorted(set(settings.site_hosts.values())),
        max_upload_mb=settings.api.max_upload_mb,
        accepted_image_types=ACCEPTED_IMAGE_TYPES,
        vision_provider=settings.llm.provider,
    )


@router.get("/meta", response_model=MetaOut, summary="Reference data for the UI")
async def meta(request: Request) -> MetaOut:
    """Verdict labels and badge colours, rule codes, recognised marketplaces and upload limits.
    Static for a running service: load once."""
    result: MetaOut = request.app.state.meta
    return result
