"""Settings from env (``HISBA_`` prefix, ``__`` for nesting) and ``.env``.

Example: ``HISBA_HISBA_MAIN__BASE_URL=http://hisba-main:8080``,
``HISBA_RULES__EXEMPT_CATEGORIES='["oziq-ovqat", "продукты"]'``.
"""

from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class ApiSettings(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8082
    max_upload_mb: int = 10
    # Browser origins allowed to call the API (the hisba-erp frontend). Same default and env style
    # as hisba-main's CORS_ALLOWED_ORIGINS. JSON list: '["https://erp.example.uz"]'.
    cors_allowed_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:6001",  # hisba-erp in docker-compose
            "http://127.0.0.1:6001",
            "http://localhost:8000",  # hisba-erp dev server
            "http://127.0.0.1:8000",
        ]
    )


class HisbaMainSettings(BaseModel):
    base_url: str = "http://localhost:8080"
    timeout_seconds: float = 10.0


class ResultsSettings(BaseModel):
    """Saving every check to hisba-main (``POST /api/check-results``). Best-effort: a failed
    or slow save is logged and never changes the answer the user gets."""

    enabled: bool = False  # off until hisba-main exposes the endpoint
    timeout_seconds: float = 3.0


class GeminiSettings(BaseModel):
    # Uses GEMINI_API_KEY / GOOGLE_API_KEY when api_key is not set (Google AI Studio key).
    api_key: SecretStr | None = None
    model: str = "gemini-3.5-flash-lite"  # has a free tier
    max_output_tokens: int = 2048


class AnthropicSettings(BaseModel):
    # Uses ANTHROPIC_API_KEY (or an `ant auth login` profile) when api_key is not set.
    api_key: SecretStr | None = None
    model: str = "claude-haiku-5-5"
    effort: Literal["low", "medium", "high", "xhigh", "max"] = "low"
    max_tokens: int = 2048
    max_retries: int = 2


class LlmSettings(BaseModel):
    """Which vision model reads the photos. ``gemini`` is free (with quotas), ``anthropic`` is
    paid but has no daily cap. Switch with ``HISBA_LLM__PROVIDER``."""

    provider: Literal["gemini", "anthropic"] = "gemini"
    timeout_seconds: float = 60.0
    # Below this the client is told to let the user confirm the numbers read from the photo.
    min_confidence: float = 0.6
    # Second opinion for a photo: used when the main provider is rate limited or fails, or
    # reads the label with confidence below ``fallback_min_confidence``. ``None`` = no fallback
    # (the default: the fallback is paid). Typical: provider=gemini, fallback_provider=anthropic.
    fallback_provider: Literal["gemini", "anthropic"] | None = None
    fallback_min_confidence: float = 0.6
    gemini: GeminiSettings = GeminiSettings()
    anthropic: AnthropicSettings = AnthropicSettings()


class ImageSettings(BaseModel):
    max_side: int = 1568
    min_side: int = 300
    jpeg_quality: int = 85


class RuleSettings(BaseModel):
    lookback_days: int = 30
    history_days: int = 120
    coverage_min_ratio: float = 0.8
    coverage_grace_days: int = 1
    percent_tolerance: Decimal = Decimal("1")
    max_staleness_days: int = 3
    # Category keywords the law does not cover (case-insensitive substring of the product
    # category). Cabinet of Ministers Resolution No. 662 (21.10.2025) exempts agricultural
    # products ("qishloq xo'jaligi mahsulotlari") from the 30-day lowest-price rule; that is the
    # only exemption named in the project spec. The keywords below are OUR GUESS at how shops
    # label such categories, not a legal list: check them against the resolution's text and
    # the categories the crawler actually sees, and override with HISBA_RULES__EXEMPT_CATEGORIES.
    exempt_categories: list[str] = Field(
        default_factory=lambda: [
            # the legal term itself (uz Latin / uz Cyrillic / ru)
            "qishloq xo'jali",  # xo'jaligi / xo'jalik
            "қишлоқ хўжали",
            "сельскохозяйствен",
            "сельхоз",
            # fresh produce (guess)
            "meva-sabzavot",
            "meva va sabzavot",
            "sabzavotlar",
            "mevalar",
            "фрукты",
            "овощи",
        ]
    )


class MatchingSettings(BaseModel):
    auto_accept_score: float = 0.85
    min_score_gap: float = 0.10
    search_limit: int = 5


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="HISBA_",
        env_nested_delimiter="__",
        env_file=".env",
        extra="ignore",
    )

    log_level: str = "INFO"
    display_timezone: str = "Asia/Tashkent"  # only for dates in report texts
    api: ApiSettings = ApiSettings()
    hisba_main: HisbaMainSettings = HisbaMainSettings()
    llm: LlmSettings = LlmSettings()
    image: ImageSettings = ImageSettings()
    rules: RuleSettings = RuleSettings()
    matching: MatchingSettings = MatchingSettings()
    results: ResultsSettings = ResultsSettings()
    # Shared secret for service-to-service calls: sent as ``X-API-Key`` to hisba-main when set.
    # Read from plain ``INTERNAL_API_KEY`` (the shared name) or ``HISBA_INTERNAL_API_KEY``.
    internal_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("HISBA_INTERNAL_API_KEY", "INTERNAL_API_KEY")
    )
    # QR host -> hisba-crawler site code. Codes must match the crawler's site names.
    site_hosts: dict[str, str] = Field(
        default_factory=lambda: {
            "idea.uz": "idea",
            "alifshop.uz": "alifshop",
            "openshop.uz": "openshop",
        }
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
