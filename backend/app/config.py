"""Zentrale Konfiguration. Alle Werte kommen aus Umgebungsvariablen bzw. `.env`."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET = "dev-only-secret-change-me-dev-only-secret"  # noqa: S105


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore", env_ignore_empty=True)

    app_env: Literal["development", "production", "test"] = "development"
    log_level: str = "INFO"
    secret_key: SecretStr = SecretStr(DEV_SECRET)
    allowed_origins: str = "http://localhost:3000"
    cookie_secure: bool = False
    session_hours: int = 24 * 7
    allow_registration: bool = False
    """Solange kein Benutzer existiert, ist die Erst-Einrichtung immer möglich."""

    database_url: str = "postgresql+asyncpg://atlas:atlas@localhost:5432/atlas"
    redis_url: str = "redis://localhost:6379/0"

    # --- Marktdaten -----------------------------------------------------------
    data_mode: Literal["auto", "live", "demo"] = "auto"
    """auto: echte Anbieter; Demo nur für Anlageklassen ganz ohne konfigurierten Anbieter.
    live: niemals Demo-Daten. demo: ausschließlich synthetische Daten."""
    enable_binance: bool = True
    enable_coingecko: bool = True
    enable_frankfurter: bool = True
    binance_rest_url: str = "https://data-api.binance.vision"
    binance_ws_url: str = "wss://data-stream.binance.vision"
    coingecko_url: str = "https://api.coingecko.com/api/v3"
    coingecko_api_key: SecretStr | None = None
    frankfurter_url: str = "https://api.frankfurter.dev/v1"
    twelvedata_url: str = "https://api.twelvedata.com"
    twelvedata_api_key: SecretStr | None = None
    twelvedata_per_minute: int = 8
    twelvedata_per_day: int = 800
    twelvedata_quote_ttl: int = 120
    """Kürzester Abstand zwischen zwei Kursabrufen. Bei vielen Werten streckt Atlas ihn automatisch."""
    twelvedata_realtime: bool = False
    """Nur aktivieren, wenn der eigene Tarif tatsächlich Echtzeitdaten enthält."""
    fmp_url: str = "https://financialmodelingprep.com/stable"
    fmp_api_key: SecretStr | None = None
    fmp_per_day: int = 250
    alphavantage_url: str = "https://www.alphavantage.co/query"
    alphavantage_api_key: SecretStr | None = None
    alphavantage_per_day: int = 25
    news_rss_feeds: str = (
        "EZB|https://www.ecb.europa.eu/rss/press.html,"
        "Federal Reserve|https://www.federalreserve.gov/feeds/press_all.xml,"
        "CoinDesk|https://www.coindesk.com/arc/outboundfeeds/rss/,"
        "Google News|https://news.google.com/rss/search?q={query}+when:7d&hl=de&gl=CH&ceid=CH:de"
    )
    """`Name|Adresse`, mit Komma getrennt. Adressen mit {query} oder {symbol} gelten je Aktie."""
    enable_sec: bool = True
    """Pflichtmeldungen, Berichtstermine und Bilanzzahlen der US-Börsenaufsicht, kostenlos."""
    sec_contact: str | None = None
    """Freiwillig: Mit einer Kontaktadresse öffnet die SEC ihr Verzeichnis aller US-Firmen. Sie geht nur an sec.gov."""

    # --- KI-Analyst -----------------------------------------------------------
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str | None = None
    """Leer = neuestes Opus-Modell wird über die Models-API ermittelt."""
    ai_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    ai_web_search: bool = True
    ai_web_search_max_uses: int = 5
    ai_daily_limit: int = 25
    ai_max_tokens: int = 32000
    ai_refusal_fallback: bool = True

    # --- Hintergrundprozesse --------------------------------------------------
    run_worker_in_api: bool = False
    scanner_interval_minutes: int = 15
    scanner_timeframes: str = "1h,4h,1d"
    quote_poll_seconds: int = 30
    signal_ttl_hours: int = 72

    # --- Paper Trading --------------------------------------------------------
    paper_fee_pct: float = Field(default=0.1, ge=0, le=5)
    paper_slippage_pct: float = Field(default=0.05, ge=0, le=5)

    @field_validator("database_url")
    @classmethod
    def _async_driver(cls, value: str) -> str:
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+asyncpg://" + value[len(prefix) :]
        return value

    @model_validator(mode="after")
    def _production_guards(self) -> "Settings":
        if self.app_env == "production":
            secret = self.secret_key.get_secret_value()
            if secret == DEV_SECRET or len(secret) < 32:
                raise ValueError("SECRET_KEY muss in Produktion gesetzt und mindestens 32 Zeichen lang sein.")
        return self

    @property
    def origins(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def scan_timeframes(self) -> list[str]:
        return [t.strip() for t in self.scanner_timeframes.split(",") if t.strip()]

    @property
    def rss_feeds(self) -> list[tuple[str, str]]:
        feeds = []
        for entry in self.news_rss_feeds.split(","):
            name, sep, url = entry.strip().partition("|")
            if sep and url.startswith("https://"):
                feeds.append((name.strip(), url.strip()))
        return feeds


@lru_cache
def get_settings() -> Settings:
    return Settings()
