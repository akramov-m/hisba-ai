"""Runs a configured set of rules. New rules are added in the composition root, not here (OCP)."""

from collections.abc import Sequence

from hisba_ai.domain.rules import Rule, RuleContext
from hisba_ai.domain.verdict import RuleResult


class RuleEngine:
    def __init__(self, rules: Sequence[Rule]) -> None:
        codes = [r.code for r in rules]
        if len(codes) != len(set(codes)):
            raise ValueError(f"duplicate rule codes: {codes}")
        self._rules = tuple(rules)

    def evaluate(self, ctx: RuleContext) -> list[RuleResult]:
        return [rule.evaluate(ctx) for rule in self._rules]
