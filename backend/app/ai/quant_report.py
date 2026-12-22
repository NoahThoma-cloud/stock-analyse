"""Regelbasierter Bericht ohne KI – für den Betrieb ohne API-Schlüssel. Wird überall so gekennzeichnet."""

from typing import Any

from app.ai.tools import SymbolArgs, TechnicalArgs, Toolbox
from app.marketdata.types import DataError, Timeframe
from app.quant.technicals import Technicals
from app.quant.text import num
from app.quant.text import price as price_text
from app.services.scanner import scan_symbol, technicals
from app.services.sentiment import Sentiment

QUALITY_TEXT = {"realtime": "Echtzeit", "delayed": "verzögert", "eod": "Tagesschluss", "demo": "künstlich"}
FRAMES = (Timeframe.H4, Timeframe.D1, Timeframe.W1)


def de(x: float | None, digits: int | None = None) -> str:
    if x is None:
        return "n. v."
    return price_text(x) if digits is None else num(x, digits)


def _scenario(thesis: str, trigger: str, target: float | None) -> dict[str, Any]:
    # Ohne Modell gibt es keine Grundlage für Wahrscheinlichkeiten – also werden auch keine behauptet.
    return {"thesis": thesis, "trigger": trigger, "target_price": target, "probability_pct": None}


async def asset_report(box: Toolbox, symbol: str) -> dict[str, Any]:
    quote = await box.quote(SymbolArgs(symbol=symbol))
    frames: dict[Timeframe, Technicals] = {}
    missing = []
    for tf in FRAMES:
        try:
            frames[tf] = await technicals(box.md, symbol, tf)
            await box.technicals(TechnicalArgs(symbol=symbol, timeframe=tf.value))
        except DataError as err:
            missing.append(f"{tf.value}-Kerzen: {err}")
    if Timeframe.D1 not in frames:
        raise DataError("Ohne Tageskerzen ist kein Bericht möglich.")
    daily = frames[Timeframe.D1]
    s, price, unit = daily.summary(), quote["price"], quote["currency"]
    signals, _ = await scan_symbol(box.md, symbol, [Timeframe.H4, Timeframe.D1])
    scores = {tf.value: t.trend for tf, t in frames.items()}
    mean = sum(t["score"] or 0 for t in scores.values()) / len(scores)
    stance = "bullish" if mean >= 34 else "bearish" if mean <= -34 else "neutral"
    word = {"bullish": "aufwärts gerichtet", "bearish": "abwärts gerichtet", "neutral": "uneinheitlich"}[stance]
    support = [x for x in daily.levels if x.kind == "support"]
    resistance = [x for x in daily.levels if x.kind == "resistance"]
    atr = s["atr14"]
    up = resistance[0].price if resistance else price + 3 * atr if atr else None
    down = support[0].price if support else price - 3 * atr if atr else None
    try:
        f = await box.fundamentals(SymbolArgs(symbol=symbol))
        fundamentals = "Kennzahlen: " + ", ".join(
            f"{m['label']} {de(m['value'], 2)}" for m in f["metrics"][:8] if isinstance(m["value"], float)
        )
    except DataError as err:
        fundamentals = f"Nicht verfügbar. {err}"
        missing.append("Fundamentaldaten")
    missing.append("Nachrichten- und Makrobewertung (nur mit KI-Analyst)")
    trade = next((x for x in signals if x.direction == "long" and x.stop_loss and x.quality >= 55), None)
    setup = {
        "direction": "long" if trade else "none", "timeframe": trade.timeframe.value if trade else "1d",
        "rationale": f"{trade.label}: {trade.reason} {trade.risk_note}" if trade
        else "Aktuell liegt kein Long-Signal mit ausreichender Qualität (ab 55/100) vor. Abwarten.",
        "entry_low": trade.entry_low if trade else None, "entry_high": trade.entry_high if trade else None,
        "stop_loss": trade.stop_loss if trade else None, "take_profit": trade.take_profit if trade else None,
    }  # fmt: skip
    listing = "; ".join(f"{k}: {v['label']} ({v['score']:+d})" for k, v in scores.items() if v["score"] is not None)
    active = ", ".join(f"{x.label} {x.timeframe.value} ({x.direction})" for x in signals) or "keine"
    change = f"{num(quote['change_pct'], sign=True)} %" if quote["change_pct"] is not None else "n. v."
    return {
        "headline": f"{symbol}: Trend {word}",
        "stance": stance,
        "executive_summary": f"Der Trend über drei Zeiteinheiten ist {word} (Mittelwert {mean:+.0f} auf einer Skala von −100 bis +100). "
        f"Aktive Signale: {active}. Dieser Bericht folgt festen Rechenregeln und enthält keine KI-Einschätzung.",
        "market_status": f"Kurs {de(price)} {unit}, Veränderung {change}. Markt {'geöffnet' if quote['market_open'] else 'geschlossen'}. "
        f"Datenqualität: {QUALITY_TEXT[quote['quality']]}, Quelle: {quote['source']}.",
        "technical_analysis": f"Trend je Zeiteinheit: {listing}. Tageschart: RSI {de(s['rsi14'], 0)}, MACD-Histogramm "
        f"{de(s['macd']['histogram'])}, EMA 50 bei {de(s['ema']['50'])}, EMA 200 bei {de(s['ema']['200'])}, ATR {de(atr)}. "
        f"Nächste Unterstützung {de(support[0].price) if support else 'n. v.'}, nächster Widerstand {de(resistance[0].price) if resistance else 'n. v.'}.",
        "fundamental_analysis": fundamentals,
        "news_summary": "Der regelbasierte Bericht wertet keine Nachrichten aus.",
        "macro_context": "Der regelbasierte Bericht wertet keine Makrodaten aus.",
        "bull_case": _scenario("Der Kurs überwindet den nächsten Widerstand.", f"Tagesschluss über {de(up)} {unit}", up),
        "base_case": _scenario("Der Kurs bleibt zwischen den nächsten Zonen.", f"Spanne {de(down)} bis {de(up)} {unit}", price),
        "bear_case": _scenario("Der Kurs fällt unter die nächste Unterstützung.", f"Tagesschluss unter {de(down)} {unit}", down),
        "setup": setup,
        "invalidation": f"Tagesschluss {'unter' if stance != 'bearish' else 'über'} der EMA 50 ({de(s['ema']['50'])} {unit}).",
        "key_risks": ["Technische Regeln sagen die Zukunft nicht voraus.", "Unternehmens- und Marktnachrichten sind nicht berücksichtigt."],
        "missing_data": missing,
        "confidence": trade.quality if trade else round(min(abs(mean), 60)),
        "confidence_reason": "Übereinstimmung der technischen Kriterien, keine Eintrittswahrscheinlichkeit.",
        "web_sources": [],
    }  # fmt: skip


def market_report(box: Toolbox, groups: list[Sentiment]) -> dict[str, Any]:
    box.is_demo |= any(g.is_demo for g in groups)
    rated = [g for g in groups if g.score is not None]
    stance = lambda score: "bullish" if score > 55 else "bearish" if score < 45 else "neutral"  # noqa: E731
    line = ", ".join(f"{g.group} {g.label} ({g.score}/100)" for g in rated) or "keine Daten"
    return {
        "headline": f"Marktstimmung: {line}",
        "executive_summary": "Automatische Auswertung von Marktbreite, Trend und Momentum aus Tageskerzen, ohne KI-Einschätzung.",
        "sections": [
            {"title": g.group, "stance": stance(g.score), "text": ". ".join(p.detail for p in g.parts) + "."} for g in rated
        ],
        "bull_case": "Marktbreite und Trendwerte steigen weiter.",
        "base_case": "Stimmung bleibt im aktuellen Bereich.",
        "bear_case": "Mehr Werte fallen unter ihre EMA 50.",
        "watch_next": [],
        "missing_data": ["Nachrichten und Makrodaten (nur mit KI-Analyst)"],
        "confidence": None,
        "confidence_reason": "Rein rechnerische Zusammenfassung ohne Einschätzung.",
        "web_sources": [],
    }  # fmt: skip
