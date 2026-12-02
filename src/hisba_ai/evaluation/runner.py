"""Runs a labeled dataset through the photo pipeline (preprocess -> vision model) and scores it.

Scoring rules, in line with "never guess":
- a field is scored only if the case's expected file has it;
- expected ``null`` means the model must not report a value: reporting one is a *hallucination*;
- prices are compared as ``Decimal`` (``29.99`` != ``2999``); text ignores case, spaces and
  dashes (``ww70t-4020ee`` == ``WW70T4020EE``).
"""

import asyncio
import re
import statistics
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from decimal import Decimal

from hisba_ai.domain.claim import PromotionClaim
from hisba_ai.domain.errors import ExtractionError, HisbaAiError, NotAPromotionError
from hisba_ai.domain.ports import ClaimExtractor, Extraction, ImagePreprocessor
from hisba_ai.evaluation.dataset import Case


@dataclass(frozen=True, slots=True)
class FieldResult:
    field: str
    expected: str | None
    actual: str | None
    correct: bool

    @property
    def hallucinated(self) -> bool:
        return self.expected is None and self.actual is not None


@dataclass(frozen=True, slots=True)
class CaseResult:
    name: str
    outcome: str  # "read" | "not_a_promotion" | "extraction_failed" | "image_rejected"
    fields: tuple[FieldResult, ...]
    passed: bool
    model: str | None = None
    prompt_version: str | None = None
    confidence: float | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class Summary:
    cases: int
    passed: int
    case_accuracy: float | None
    extraction_failures: int
    rejected_images: int
    field_accuracy: dict[str, float | None]
    hallucinations: int  # values reported where the label says there is none
    avg_confidence_when_right: float | None
    avg_confidence_when_wrong: float | None
    models: list[str]
    prompt_versions: list[str]


@dataclass(frozen=True, slots=True)
class EvalReport:
    cases: tuple[CaseResult, ...]
    summary: Summary

    def to_dict(self) -> dict[str, object]:
        return {"summary": asdict(self.summary), "cases": [asdict(c) for c in self.cases]}


def _norm_text(value: str | None) -> str | None:
    if value is None:
        return None
    return re.sub(r"[\s./-]", "", value).casefold() or None


def _money(value: Decimal | None) -> str | None:
    return None if value is None else format(value.normalize(), "f")


def _same_money(a: Decimal | None, b: Decimal | None) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return a.compare(b) == 0


def score_claim(case: Case, claim: PromotionClaim) -> tuple[FieldResult, ...]:
    exp = case.expected
    actual_text = {
        "site_code": claim.site_code,
        "brand": claim.brand,
        "model": claim.model,
        "currency": claim.currency,
    }
    actual_money = {
        "old_price": claim.old_price,
        "new_price": claim.new_price,
        "discount_percent": claim.discount_percent,
    }
    out: list[FieldResult] = []
    for name, expected in exp.text.items():
        actual = actual_text[name]
        out.append(FieldResult(name, expected, actual, _norm_text(expected) == _norm_text(actual)))
    for name, expected_money in exp.money.items():
        actual_amount = actual_money[name]
        out.append(
            FieldResult(
                name,
                _money(expected_money),
                _money(actual_amount),
                _same_money(expected_money, actual_amount),
            )
        )
    if exp.score_start_date:
        got = claim.promotion_start_date
        out.append(
            FieldResult(
                "promotion_start_date",
                exp.promotion_start_date.isoformat() if exp.promotion_start_date else None,
                got.isoformat() if got else None,
                got == exp.promotion_start_date,
            )
        )
    return tuple(out)


async def evaluate_case(
    case: Case, *, preprocessor: ImagePreprocessor, extractor: ClaimExtractor, sites: Sequence[str]
) -> CaseResult:
    exp = case.expected
    try:
        image = await preprocessor.prepare(case.image.read_bytes())
    except HisbaAiError as e:
        return CaseResult(case.name, "image_rejected", (), False, error=str(e))
    try:
        extraction: Extraction = await extractor.extract(image, known_sites=sites)
    except NotAPromotionError:
        return CaseResult(case.name, "not_a_promotion", (), passed=not exp.is_promotion_image)
    except ExtractionError as e:
        return CaseResult(case.name, "extraction_failed", (), False, error=str(e))

    fields = score_claim(case, extraction.claim)
    return CaseResult(
        case.name,
        "read",
        fields,
        passed=exp.is_promotion_image and all(f.correct for f in fields),
        model=extraction.model,
        prompt_version=extraction.prompt_version,
        confidence=extraction.confidence,
    )


def summarize(results: Sequence[CaseResult]) -> Summary:
    scored = [f for r in results for f in r.fields]
    by_field: dict[str, list[bool]] = {}
    for f in scored:
        by_field.setdefault(f.field, []).append(f.correct)
    read = [r for r in results if r.outcome == "read" and r.confidence is not None]
    right = [r.confidence for r in read if r.passed and r.confidence is not None]
    wrong = [r.confidence for r in read if not r.passed and r.confidence is not None]
    passed = sum(r.passed for r in results)
    return Summary(
        cases=len(results),
        passed=passed,
        case_accuracy=_ratio(passed, len(results)),
        extraction_failures=sum(r.outcome == "extraction_failed" for r in results),
        rejected_images=sum(r.outcome == "image_rejected" for r in results),
        field_accuracy={k: _ratio(sum(v), len(v)) for k, v in sorted(by_field.items())},
        hallucinations=sum(f.hallucinated for f in scored),
        avg_confidence_when_right=statistics.fmean(right) if right else None,
        avg_confidence_when_wrong=statistics.fmean(wrong) if wrong else None,
        models=sorted({r.model for r in results if r.model}),
        prompt_versions=sorted({r.prompt_version for r in results if r.prompt_version}),
    )


def _ratio(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


async def run_evaluation(
    cases: Sequence[Case],
    *,
    preprocessor: ImagePreprocessor,
    extractor: ClaimExtractor,
    sites: Sequence[str],
    delay_seconds: float = 0.0,
) -> EvalReport:
    """Sequential on purpose: free-tier vision quotas are per minute; ``delay_seconds`` spaces
    the calls."""
    results: list[CaseResult] = []
    for i, case in enumerate(cases):
        if i and delay_seconds:
            await asyncio.sleep(delay_seconds)
        results.append(
            await evaluate_case(case, preprocessor=preprocessor, extractor=extractor, sites=sites)
        )
    return EvalReport(tuple(results), summarize(results))
