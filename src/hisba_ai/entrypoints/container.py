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
from hisba_ai.application.evaluator import PromotionEvaluator
from hisba_ai.application.explain_promotion import ExplainPromotion
from hisba_ai.application.product_resolver import MatchSettings, ProductResolver
from hisba_ai.application.report import ReportWriter
from hisba_ai.application.report_text_uz import UzbekReportWriter
from hisba_ai.application.report_warning import ReportPromotionWarning
from hisba_ai.application.rule_engine import RuleEngine
from hisba_ai.application.verify_promotion import VerifyPromotion, VerifySettings
from hisba_ai.application.warning_dossier import DossierRenderer
from hisba_ai.config import Settings
from hisba_ai.config.settings import LlmSettings, MailSettings
from hisba_ai.domain.analysis import AnalysisSettings, PromotionAnalyzer
from hisba_ai.domain.policy import VerdictPolicy
from hisba_ai.domain.ports import (
    ClaimExtractor,
    Clock,
    CodeReader,
    ImagePreprocessor,
    Mailer,
    PriceHistorySource,
    ProductCatalog,
    PromotionExplainer,
    PromotionSource,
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
from hisba_ai.entrypoints.kafka_consumer import ConsumerSettings, WarningConsumer
from hisba_ai.infrastructure.codes.link_resolver import HostLinkResolver
from hisba_ai.infrastructure.codes.zxing_reader import ZxingCodeReader
from hisba_ai.infrastructure.hisba_main.client import HisbaMainClient
from hisba_ai.infrastructure.image.preprocessor import ImageSettings, PillowImagePreprocessor
from hisba_ai.infrastructure.llm.anthropic_explainer import (
    AnthropicExplainerSettings,
    AnthropicPromotionExplainer,
)
from hisba_ai.infrastructure.llm.anthropic_extractor import (
    AnthropicClaimExtractor,
    AnthropicExtractorSettings,
)
from hisba_ai.infrastructure.llm.gemini_explainer import (
    GeminiExplainerSettings,
    GeminiPromotionExplainer,
)
from hisba_ai.infrastructure.llm.gemini_extractor import (
    GeminiClaimExtractor,
    GeminiExtractorSettings,
)
from hisba_ai.infrastructure.llm.prompt import WARNING_PROMPT_VERSION
from hisba_ai.infrastructure.llm.unavailable import UnavailableExplainer, UnavailableExtractor
from hisba_ai.infrastructure.mail.mailers import OutboxMailer, SmtpMailer, SmtpSettings
from hisba_ai.infrastructure.pdf.warning_pdf import PdfDossierRenderer

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class UseCases:
    check_photo: CheckPhoto
    check_code: CheckCode
    check_manual: CheckManual
    explain_promotion: ExplainPromotion
    report_warning: ReportPromotionWarning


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
    promotions: PromotionSource,
    extractor: ClaimExtractor,
    explainer: PromotionExplainer,
    analyst: PromotionExplainer,
    codes: CodeReader,
    preprocessor: ImagePreprocessor,
    mailer: Mailer,
    renderer: DossierRenderer | None = None,
    clock: Clock = utcnow,
) -> UseCases:
    links = HostLinkResolver(settings.site_hosts)
    m = settings.matching
    writer = build_report_writer(settings)
    evaluator = PromotionEvaluator(
        analyzer=PromotionAnalyzer(AnalysisSettings(lookback_days=settings.rules.lookback_days)),
        engine=RuleEngine(build_rules(settings)),
        policy=VerdictPolicy(),
        writer=writer,
    )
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
        evaluator=evaluator,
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
        ),
        check_code=CheckCode(links=links, verify=verify),
        check_manual=CheckManual(verify=verify),
        explain_promotion=ExplainPromotion(
            promotions=promotions,
            evaluator=evaluator,
            explainer=explainer,
            writer=writer,
            clock=clock,
        ),
        report_warning=ReportPromotionWarning(
            evaluator=evaluator,
            analyst=analyst,
            renderer=renderer or build_renderer(settings, writer),
            mailer=mailer,
            writer=writer,
            clock=clock,
            recipients=settings.mail.recipients,
        ),
    )


def build_renderer(settings: Settings, writer: ReportWriter) -> DossierRenderer:
    return PdfDossierRenderer(writer, ZoneInfo(settings.display_timezone))


def build_mailer(mail: MailSettings) -> Mailer:
    """SMTP when ``mail.smtp_host`` is set, otherwise the outbox folder."""
    if not mail.smtp_host:  # unset or empty (compose passes "" for an unset variable)
        logger.info("smtp is not configured, warning reports go to %s", mail.outbox_dir)
        return OutboxMailer(mail.outbox_dir, mail.sender)
    if not mail.recipients:
        logger.warning("smtp is configured but HISBA_MAIL__RECIPIENTS is empty")
    return SmtpMailer(
        SmtpSettings(
            host=mail.smtp_host,
            port=mail.smtp_port,
            sender=mail.sender,
            username=mail.smtp_username,
            password=mail.smtp_password.get_secret_value() if mail.smtp_password else None,
            security=mail.smtp_security,
            timeout_seconds=mail.timeout_seconds,
        )
    )


type Closer = Callable[[], Awaitable[None]]


async def _nothing_to_close() -> None:
    return None


@dataclass(frozen=True, slots=True)
class LlmAdapters:
    """The language-model ports of the chosen provider; they share one client."""

    extractor: ClaimExtractor
    explainer: PromotionExplainer  # shopper chat
    analyst: PromotionExplainer  # AI analysis in warning reports
    close: Closer


def build_llm(llm: LlmSettings) -> LlmAdapters:
    """The provider chosen by ``llm.provider``. A missing key disables only the model features:
    photo extraction fails clearly and explanations fall back to template text."""
    match llm.provider:
        case "gemini":
            g = llm.gemini
            try:
                gemini = genai.Client(
                    api_key=g.api_key.get_secret_value() if g.api_key else None,
                    http_options=genai_types.HttpOptions(timeout=int(llm.timeout_seconds * 1000)),
                )
            except ValueError as e:  # no GEMINI_API_KEY / GOOGLE_API_KEY
                logger.warning("gemini is not configured, model features are disabled: %s", e)
                return LlmAdapters(
                    extractor=UnavailableExtractor("set GEMINI_API_KEY"),
                    explainer=UnavailableExplainer("set GEMINI_API_KEY"),
                    analyst=UnavailableExplainer("set GEMINI_API_KEY"),
                    close=_nothing_to_close,
                )
            return LlmAdapters(
                extractor=GeminiClaimExtractor(
                    gemini,
                    GeminiExtractorSettings(model=g.model, max_output_tokens=g.max_output_tokens),
                ),
                explainer=GeminiPromotionExplainer(
                    gemini,
                    GeminiExplainerSettings(
                        model=g.model, max_output_tokens=llm.explain_max_output_tokens
                    ),
                ),
                analyst=GeminiPromotionExplainer(
                    gemini,
                    GeminiExplainerSettings(
                        model=g.model,
                        max_output_tokens=llm.warning_max_output_tokens,
                        prompt_version=WARNING_PROMPT_VERSION,
                    ),
                ),
                close=gemini.aio.aclose,
            )
        case "anthropic":
            a = llm.anthropic
            client = anthropic.AsyncAnthropic(
                api_key=a.api_key.get_secret_value() if a.api_key else None,
                timeout=llm.timeout_seconds,
                max_retries=a.max_retries,
            )
            return LlmAdapters(
                extractor=AnthropicClaimExtractor(
                    client,
                    AnthropicExtractorSettings(
                        model=a.model, effort=a.effort, max_tokens=a.max_tokens
                    ),
                ),
                explainer=AnthropicPromotionExplainer(
                    client,
                    AnthropicExplainerSettings(
                        model=a.model, effort=a.effort, max_tokens=llm.explain_max_output_tokens
                    ),
                ),
                analyst=AnthropicPromotionExplainer(
                    client,
                    AnthropicExplainerSettings(
                        model=a.model,
                        effort=a.effort,
                        max_tokens=llm.warning_max_output_tokens,
                        prompt_version=WARNING_PROMPT_VERSION,
                    ),
                ),
                close=client.close,
            )


class Container:
    """Owns the network clients. ``start()`` before use, ``stop()`` on shutdown.

    ``consume_warnings``: also run the ``warning-promotion`` Kafka consumer (when
    ``kafka.enabled``). Only the long-running server does; a one-off CLI command must not join the
    consumer group, or every run forces a rebalance on the server and may take its records.
    """

    def __init__(self, settings: Settings, *, consume_warnings: bool = False) -> None:
        self._settings = settings
        self._consume_warnings = consume_warnings
        self._http: httpx.AsyncClient | None = None
        self._close_llm: Closer = _nothing_to_close
        self._use_cases: UseCases | None = None
        self._consumer: WarningConsumer | None = None

    @property
    def use_cases(self) -> UseCases:
        if self._use_cases is None:
            raise RuntimeError("container is not started")
        return self._use_cases

    async def start(self) -> None:
        s = self._settings
        self._http = httpx.AsyncClient(
            base_url=s.hisba_main.base_url,
            timeout=s.hisba_main.timeout_seconds,
            headers={"User-Agent": "hisba-ai/0.1"},
        )
        llm = build_llm(s.llm)
        self._close_llm = llm.close
        logger.info("llm provider=%s", s.llm.provider)
        main = HisbaMainClient(self._http)
        self._use_cases = build_use_cases(
            s,
            catalog=main,
            history=main,
            promotions=main,
            extractor=llm.extractor,
            explainer=llm.explainer,
            analyst=llm.analyst,
            mailer=build_mailer(s.mail),
            codes=ZxingCodeReader(),
            preprocessor=PillowImagePreprocessor(
                ImageSettings(
                    max_side=s.image.max_side,
                    min_side=s.image.min_side,
                    jpeg_quality=s.image.jpeg_quality,
                )
            ),
        )

        if s.kafka.enabled and self._consume_warnings:
            k = s.kafka
            self._consumer = WarningConsumer(
                ConsumerSettings(
                    bootstrap_servers=k.bootstrap_servers,
                    topic=k.warning_topic,
                    group_id=k.group_id,
                    auto_offset_reset=k.auto_offset_reset,
                    max_attempts=k.max_attempts,
                    retry_delay_seconds=k.retry_delay_seconds,
                ),
                handle=self._use_cases.report_warning.execute,
            )
            await self._consumer.start()

    async def stop(self) -> None:
        if self._consumer is not None:
            await self._consumer.stop()
            self._consumer = None
        if self._http is not None:
            await self._http.aclose()
        await self._close_llm()


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    for noisy in ("httpx", "httpcore", "anthropic", "google_genai", "aiokafka", "matplotlib"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
