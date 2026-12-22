"""Berichtsformate. Die `Draft`-Modelle sind das Ausgabeschema für Claude, die übrigen ergänzt der Server."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Stance = Literal["bullish", "neutral", "bearish"]


class Scenario(BaseModel):
    thesis: str = Field(description="Begründung in 2–4 Sätzen")
    trigger: str = Field(description="Beobachtbares Ereignis oder Kursniveau, das dieses Szenario einleitet")
    target_price: float | None = Field(description="Kurszone in Handelswährung, null wenn nicht ableitbar")
    probability_pct: int = Field(description="Subjektive Einschätzung in Prozent; Bull + Base + Bear = 100")


class SetupDraft(BaseModel):
    direction: Literal["long", "short", "none"] = Field(description="none, wenn sich kein sauberes Setup ergibt")
    timeframe: str
    rationale: str
    entry_low: float | None
    entry_high: float | None
    stop_loss: float | None
    take_profit: float | None


class WebSource(BaseModel):
    title: str
    url: str


class AssetDraft(BaseModel):
    headline: str = Field(description="Kernaussage in höchstens 12 Wörtern")
    stance: Stance
    executive_summary: str
    market_status: str
    technical_analysis: str
    fundamental_analysis: str = Field(description="Bei Krypto/Forex: relevante Treiber. Fehlende Daten klar benennen")
    news_summary: str
    macro_context: str
    bull_case: Scenario
    base_case: Scenario
    bear_case: Scenario
    setup: SetupDraft
    invalidation: str = Field(description="Woran erkennt man, dass die Einschätzung falsch ist?")
    key_risks: list[str]
    missing_data: list[str] = Field(description="Daten, die für ein belastbares Urteil fehlen")
    confidence: int = Field(description="0–100. Niedrig bei dünner oder widersprüchlicher Datenlage")
    confidence_reason: str
    web_sources: list[WebSource] = Field(description="Nur tatsächlich gefundene und verwendete Webseiten")


class PortfolioIdea(BaseModel):
    title: str
    detail: str
    priority: Literal["hoch", "mittel", "niedrig"]


class PortfolioDraft(BaseModel):
    headline: str
    executive_summary: str
    allocation: str
    risk_assessment: str
    currency_risk: str
    strengths: list[str]
    weaknesses: list[str]
    ideas: list[PortfolioIdea]
    scenarios: str = Field(description="Wie dürfte das Depot in Bull-, Base- und Bear-Märkten reagieren?")
    missing_data: list[str]
    confidence: int
    confidence_reason: str
    web_sources: list[WebSource]


class MarketSection(BaseModel):
    title: str
    stance: Stance
    text: str


class MarketDraft(BaseModel):
    headline: str
    executive_summary: str
    sections: list[MarketSection] = Field(
        description="Je ein Abschnitt für Aktien, Krypto, Devisen und Makro/Notenbanken"
    )
    bull_case: str
    base_case: str
    bear_case: str
    watch_next: list[str] = Field(description="Konkrete Termine oder Niveaus, die als Nächstes zählen")
    missing_data: list[str]
    confidence: int
    confidence_reason: str
    web_sources: list[WebSource]


class ComparedAsset(BaseModel):
    symbol: str
    stance: Stance
    strengths: list[str]
    weaknesses: list[str]
    fit: str = Field(description="Eignung für das Anlegerprofil: Trading oder langfristig, Risiko, Depotwirkung")
    score: int = Field(description="0–100 relativ zu den anderen verglichenen Werten")


class CompareDraft(BaseModel):
    headline: str
    executive_summary: str
    assets: list[ComparedAsset]
    conclusion: str
    key_risks: list[str]
    missing_data: list[str]
    confidence: int
    confidence_reason: str
    web_sources: list[WebSource]


DRAFTS: dict[str, type[BaseModel]] = {
    "asset": AssetDraft,
    "portfolio": PortfolioDraft,
    "market": MarketDraft,
    "compare": CompareDraft,
}


class DataSource(BaseModel):
    """Vom Server protokollierte Datenabrufe – nicht vom Modell behauptet."""

    label: str
    kind: str
    as_of: datetime | None
    quality: str | None = None
    url: str | None = None
