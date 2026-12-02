"""Settings from env (``HISBA_`` prefix, ``__`` for nesting) and ``.env``.

Example: ``HISBA_HISBA_MAIN__BASE_URL=http://hisba-main:8080``,
``HISBA_RULES__EXEMPT_CATEGORIES='["oziq-ovqat", "продукты"]'``.
"""

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, SecretStr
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
    # Promotion explanations (AI chat): short answers, so a small output budget.
    explain_max_output_tokens: int = 1024
    # The AI analysis section of a fake-discount warning report (longer, ~300 words).
    warning_max_output_tokens: int = 2048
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
    # Category keywords the law does not cover. Empty until the legal list is confirmed.
    exempt_categories: list[str] = Field(default_factory=list)


class MatchingSettings(BaseModel):
    auto_accept_score: float = 0.85
    min_score_gap: float = 0.10
    search_limit: int = 5


class KafkaSettings(BaseModel):
    """The ``warning-promotion`` topic: hisba-main publishes a fake-discount warning, this
    service turns it into a PDF report and mails it. Off unless enabled."""

    enabled: bool = False
    bootstrap_servers: str = "localhost:9092"  # kafka:29092 inside docker-compose
    warning_topic: str = "warning-promotion"
    group_id: str = "hisba-ai"
    # A new consumer group starts from the oldest record still in the topic.
    auto_offset_reset: Literal["earliest", "latest"] = "earliest"
    max_attempts: int = 3
    retry_delay_seconds: float = 5.0


class MailSettings(BaseModel):
    """Where warning reports go. Without ``smtp_host`` they are written to ``outbox_dir``."""

    recipients: list[str] = Field(default_factory=list)  # JSON list
    sender: str = "Hisba <noreply@hisba.uz>"
    smtp_host: str | None = None  # e.g. smtp.gmail.com
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None  # Gmail: an app password, not the account password
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"
    timeout_seconds: float = 30.0
    outbox_dir: Path = Path("outbox")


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
    kafka: KafkaSettings = KafkaSettings()
    mail: MailSettings = MailSettings()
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
