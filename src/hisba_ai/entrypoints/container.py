"""Composition root: the only place where concrete classes are chosen and wired together."""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from zoneinfo import ZoneInfo

import anthropic
import httpx
from google import genai
from google.genai import types as genai_types

from hisba_ai.application.check_code import CheckCode
from hisba_ai.application.check_manual import CheckManual
from hisba_ai.application.check_photo import CheckPhoto
from hisba_ai.application.check_results import (
    CheckRecorder,
    CheckResultSink,
    DiscardCheckResults,
)
from hisba_ai.application.product_resolver import MatchSettings, ProductResolver
from hisba_ai.application.report import ReportWriter
from hisba_ai.application.report_text_uz import UzbekReportWriter
from hisba_ai.application.rule_engine import RuleEngine
from hisba_ai.application.verify_promotion import VerifyPromotion, VerifySettings
from hisba_ai.config import Settings
from hisba_ai.config.settings import LlmSettings
from hisba_ai.domain.analysis import AnalysisSettings, PromotionAnalyzer
from hisba_ai.domain.policy import VerdictPolicy
from hisba_ai.domain.ports import (
    ClaimExtractor,
    Clock,
    CodeReader,
    ImagePreprocessor,
    PriceHistorySource,
    ProductCatalog,
)
from hisba_ai.domain.rules import (
    CategoryExemptionRule,
    CoverageSettings,
    CurrentPriceRule,
    CurrentPriceSettings,
    DiscountPercentRule,
    HistoryCoverageRule,
    LowestPriceRule,
    PercentSettings,
    Rule,
)
from hisba_ai.infrastructure.codes.link_resolver import HostLinkResolver
from hisba_ai.infrastructure.codes.zxing_reader import ZxingCodeReader
from hisba_ai.infrastructure.hisba_main.client import HisbaMainClient
from hisba_ai.infrastructure.hisba_main.results import HisbaMainCheckResults
from hisba_ai.infrastructure.image.preprocessor import ImageSettings, PillowImagePreprocessor
from hisba_ai.infrastructure.llm.anthropic_extractor import (
    AnthropicClaimExtractor,
    AnthropicExtractorSettings,
)
from hisba_ai.infrastructure.llm.gemini_extractor import (
    GeminiClaimExtractor,
    GeminiExtractorSettings,
)
from hisba_ai.infrastructure.llm.unavailable import UnavailableExtractor

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class UseCases:
    check_photo: CheckPhoto
    check_code: CheckCode
    check_manual: CheckManual


class ServiceContainer(Protocol):
    """What the API needs. Tests pass their own implementation built with fakes."""

    @property
    def use_cases(self) -> UseCases: ...

    async def start(self) -> None: ...

    async def stop(self) -> None: ...


def build_report_writer(settings: Settings) -> ReportWriter:
    """The language of every user-facing text (reports and /v1/meta labels)."""
    return UzbekReportWriter(ZoneInfo(settings.display_timezone))


def build_rules(settings: Settings) -> list[Rule]:
    """The rule set. Adding a rule = one line here plus its message template (OCP)."""
    r = settings.rules
    return [
        CategoryExemptionRule(r.exempt_categories),
        LowestPriceRule(),
        HistoryCoverageRule(
            CoverageSettings(
                lookback_days=r.lookback_days,
                min_ratio=r.coverage_min_ratio,
                grace_days=r.coverage_grace_days,
            )
        ),
        DiscountPercentRule(PercentSettings(tolerance=r.percent_tolerance)),
        CurrentPriceRule(CurrentPriceSettings(max_staleness_days=r.max_staleness_days)),
    ]


def build_use_cases(
    settings: Settings,
    *,
    catalog: ProductCatalog,
    history: PriceHistorySource,
    extractor: ClaimExtractor,
    codes: CodeReader,
    preprocessor: ImagePreprocessor,
    results: CheckResultSink | None = None,
    clock: Clock = utcnow,
) -> UseCases:
    links = HostLinkResolver(settings.site_hosts)
    recorder = CheckRecorder(
        results or DiscardCheckResults(), timeout_seconds=settings.results.timeout_seconds
    )
    m = settings.matching
    verify = VerifyPromotion(
        resolver=ProductResolver(
            catalog,
            MatchSettings(
                auto_accept_score=m.auto_accept_score,
                min_score_gap=m.min_score_gap,
                search_limit=m.search_limit,
            ),
        ),
        history=history,
        analyzer=PromotionAnalyzer(
            AnalysisSettings(
                lookback_days=settings.rules.lookback_days,
                local_tz=ZoneInfo(settings.display_timezone),
            )
        ),
        engine=RuleEngine(build_rules(settings)),
        policy=VerdictPolicy(),
        writer=build_report_writer(settings),
        clock=clock,
        settings=VerifySettings(history_days=settings.rules.history_days),
    )
    return UseCases(
        check_photo=CheckPhoto(
            preprocessor=preprocessor,
            codes=codes,
            links=links,
            extractor=extractor,
            verify=verify,
            known_sites=links.site_codes,
            min_confidence=settings.llm.min_confidence,
            recorder=recorder,
        ),
        check_code=CheckCode(links=links, verify=verify, recorder=recorder),
        check_manual=CheckManual(verify=verify, recorder=recorder),
    )


type Closer = Callable[[], Awaitable[None]]


async def _nothing_to_close() -> None:
    return None


def build_extractor(llm: LlmSettings) -> tuple[ClaimExtractor, Closer]:
    """The vision provider chosen by ``llm.provider``, plus how to close its client."""
    match llm.provider:
        case "gemini":
            g = llm.gemini
            try:
                gemini = genai.Client(
                    api_key=g.api_key.get_secret_value() if g.api_key else None,
                    http_options=genai_types.HttpOptions(timeout=int(llm.timeout_seconds * 1000)),
                )
            except ValueError as e:  # no GEMINI_API_KEY / GOOGLE_API_KEY
                logger.warning("gemini is not configured, photo checks are disabled: %s", e)
                return UnavailableExtractor("set GEMINI_API_KEY"), _nothing_to_close
            extractor = GeminiClaimExtractor(
                gemini,
                GeminiExtractorSettings(model=g.model, max_output_tokens=g.max_output_tokens),
            )
            return extractor, gemini.aio.aclose
        case "anthropic":
            a = llm.anthropic
            client = anthropic.AsyncAnthropic(
                api_key=a.api_key.get_secret_value() if a.api_key else None,
                timeout=llm.timeout_seconds,
                max_retries=a.max_retries,
            )
            settings = AnthropicExtractorSettings(
                model=a.model, effort=a.effort, max_tokens=a.max_tokens
            )
            return AnthropicClaimExtractor(client, settings), client.close


class Container:
    """Owns the network clients. ``start()`` before use, ``stop()`` on shutdown."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._http: httpx.AsyncClient | None = None
        self._close_extractor: Closer = _nothing_to_close
        self._use_cases: UseCases | None = None

    @property
    def use_cases(self) -> UseCases:
        if self._use_cases is None:
            raise RuntimeError("container is not started")
        return self._use_cases

    async def start(self) -> None:
        s = self._settings
        headers = {"User-Agent": "hisba-ai/0.1"}
        if s.internal_api_key is not None:
            headers["X-API-Key"] = s.internal_api_key.get_secret_value()
        self._http = httpx.AsyncClient(
            base_url=s.hisba_main.base_url,
            timeout=s.hisba_main.timeout_seconds,
            headers=headers,
        )
        extractor, self._close_extractor = build_extractor(s.llm)
        logger.info("vision provider=%s", s.llm.provider)
        main = HisbaMainClient(self._http)
        self._use_cases = build_use_cases(
            s,
            catalog=main,
            history=main,
            extractor=extractor,
            results=HisbaMainCheckResults(self._http) if s.results.enabled else None,
            codes=ZxingCodeReader(),
            preprocessor=PillowImagePreprocessor(
                ImageSettings(
                    max_side=s.image.max_side,
                    min_side=s.image.min_side,
                    jpeg_quality=s.image.jpeg_quality,
                )
            ),
        )

    async def stop(self) -> None:
        if self._http is not None:
            await self._http.aclose()
        await self._close_extractor()


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    for noisy in ("httpx", "httpcore", "anthropic", "google_genai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
