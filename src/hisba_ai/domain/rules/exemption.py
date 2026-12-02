"""Product categories the law does not cover (the list is configuration, not code)."""

from collections.abc import Iterable

from hisba_ai.domain.rules.base import Rule, RuleContext
from hisba_ai.domain.verdict import RuleResult, RuleStatus


class CategoryExemptionRule(Rule):
    """Case-insensitive substring match of the product category against exempt keywords.

    Site categories are free text in several languages ("Бытовая химия", "Maishiy kimyo"), so
    keywords are matched as substrings rather than as exact category ids.
    """

    code = "category_exemption"

    def __init__(self, exempt_keywords: Iterable[str]) -> None:
        self._keywords = tuple(k.strip().casefold() for k in exempt_keywords if k.strip())

    def evaluate(self, ctx: RuleContext) -> RuleResult:
        category = ctx.product.category or ctx.claim.category
        if not category:
            return self._result(RuleStatus.PASSED, {"category": None})
        folded = category.casefold()
        for keyword in self._keywords:
            if keyword in folded:
                return self._result(RuleStatus.EXEMPT, {"category": category, "keyword": keyword})
        return self._result(RuleStatus.PASSED, {"category": category})
