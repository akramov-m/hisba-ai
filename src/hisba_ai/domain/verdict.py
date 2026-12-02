"""Outcome of a check: per-rule results and the overall verdict."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

type Fact = str | int | Decimal | datetime | None


class RuleStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"  # the rule is broken; proven by the data we have
    WARNING = "warning"  # suspicious but not a violation on its own
    INCONCLUSIVE = "inconclusive"  # not enough data to decide
    SKIPPED = "skipped"  # the rule does not apply to this claim
    EXEMPT = "exempt"  # the law does not cover this product


class Verdict(StrEnum):
    COMPLIANT = "compliant"
    VIOLATION = "violation"
    INSUFFICIENT_DATA = "insufficient_data"
    NOT_REGULATED = "not_regulated"
    NO_PROMOTION = "no_promotion"
    PRODUCT_NOT_FOUND = "product_not_found"
    AMBIGUOUS_PRODUCT = "ambiguous_product"


@dataclass(frozen=True, slots=True)
class RuleResult:
    """Structured result. Facts are data, not text: wording is the report writer's job."""

    code: str
    status: RuleStatus
    critical: bool
    facts: Mapping[str, Fact] = field(default_factory=dict)
