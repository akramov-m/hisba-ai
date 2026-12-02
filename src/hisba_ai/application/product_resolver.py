"""Finds the hisba-main product a claim is about."""

from dataclasses import dataclass

from hisba_ai.domain.claim import PromotionClaim
from hisba_ai.domain.ports import ProductCatalog
from hisba_ai.domain.product import ProductCandidate, ProductInfo, ProductRef


@dataclass(frozen=True, slots=True)
class MatchSettings:
    auto_accept_score: float = 0.85  # a search hit at least this good is taken without asking
    min_score_gap: float = 0.10  # ...but only if it is clearly better than the runner-up
    search_limit: int = 5


@dataclass(frozen=True, slots=True)
class Resolution:
    product: ProductInfo | None
    candidates: tuple[ProductCandidate, ...] = ()


class ProductResolver:
    """Resolution order, most exact first: explicit product id -> code reference -> search.

    A fuzzy search result is accepted only when it is unambiguous; otherwise the candidates are
    returned so the user can pick one, because checking the wrong product produces a confident
    but wrong verdict.
    """

    def __init__(self, catalog: ProductCatalog, settings: MatchSettings) -> None:
        self._catalog = catalog
        self._settings = settings

    async def resolve(
        self,
        claim: PromotionClaim,
        *,
        ref: ProductRef | None = None,
        product_id: str | None = None,
    ) -> Resolution:
        if product_id is not None:
            return Resolution(await self._catalog.get(product_id))
        if ref is not None:
            product = await self._catalog.find_by_ref(ref)
            if product is not None:
                return Resolution(product)

        query = claim.query()
        if query.is_empty:
            return Resolution(None)
        candidates = tuple(await self._catalog.search(query, limit=self._settings.search_limit))
        return Resolution(self._pick(candidates), candidates)

    def _pick(self, candidates: tuple[ProductCandidate, ...]) -> ProductInfo | None:
        ranked = sorted(candidates, key=lambda c: c.score, reverse=True)
        if not ranked or ranked[0].score < self._settings.auto_accept_score:
            return None
        if len(ranked) > 1 and ranked[0].score - ranked[1].score < self._settings.min_score_gap:
            return None
        return ranked[0].product
