"""Risiko-Engine: Positionsgröße, Leitplanken, Portfolio-Risiko. Reine Funktionen ohne I/O."""

import math
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field

from app.quant.text import num

Severity = Literal["ok", "warn", "block"]
ABSOLUTE_MAX_RISK_PCT = 2.0
"""Harte Obergrenze je Trade, unabhängig von den persönlichen Einstellungen."""


class Limits(BaseModel):
    risk_per_trade_pct: float = 0.75
    max_risk_per_trade_pct: float = 1.0
    max_open_risk_pct: float = 5.0
    max_position_pct: float = 20.0
    max_crypto_pct: float = 20.0
    daily_loss_limit_pct: float = 3.0
    min_risk_reward: float = 1.5


class SizingInput(BaseModel):
    direction: Literal["long", "short"] = "long"
    equity: float = Field(gt=0)
    cash: float = Field(ge=0)
    entry: float = Field(gt=0)
    stop: float = Field(gt=0)
    target: float | None = Field(default=None, gt=0)
    risk_pct: float = Field(gt=0, le=100)
    fx: float = Field(default=1.0, gt=0)
    """Handelswährung → Basiswährung."""
    max_position_pct: float = Field(default=20.0, gt=0, le=100)
    cost_pct: float = Field(default=0.15, ge=0, le=10)
    """Gebühr plus Slippage je Ausführung in Prozent."""
    step: float = Field(default=0.0001, gt=0)


class SizingResult(BaseModel):
    quantity: float
    limited_by: Literal["risk", "max_position", "cash", "minimum"]
    risk_budget: float
    loss_at_stop: float
    """Verlust in Basiswährung bei Ausführung am Stop, inklusive Kosten."""
    loss_at_stop_pct: float
    stop_distance: float
    stop_distance_pct: float
    position_value: float
    position_pct: float
    gain_at_target: float | None
    risk_reward: float | None
    risk_reward_net: float | None
    """Chance/Risiko nach Kosten."""
    break_even_hit_rate: float | None


def _floor(value: float, step: float) -> float:
    decimals = max(0, -math.floor(math.log10(step)))
    return round(math.floor(value / step + 1e-9) * step, decimals)


def size_position(x: SizingInput) -> SizingResult:
    sign = 1 if x.direction == "long" else -1
    distance = sign * (x.entry - x.stop)
    if distance <= 0:
        raise ValueError("Der Stop-Loss muss bei Long unter und bei Short über dem Einstieg liegen.")
    if x.target is not None and sign * (x.target - x.entry) <= 0:
        raise ValueError("Das Kursziel muss bei Long über und bei Short unter dem Einstieg liegen.")
    cost = x.cost_pct / 100
    unit_loss = (distance + (x.entry + x.stop) * cost) * x.fx
    unit_value = x.entry * x.fx
    budget = x.equity * x.risk_pct / 100
    caps: dict[Literal["risk", "max_position", "cash"], float] = {
        "risk": budget / unit_loss,
        "max_position": x.equity * x.max_position_pct / 100 / unit_value,
        "cash": x.cash / (unit_value * (1 + cost)),
    }
    limiter = min(caps, key=lambda k: caps[k])
    qty = _floor(caps[limiter], x.step)
    gross_gain = net_gain = None
    if x.target is not None:
        gross_gain = sign * (x.target - x.entry)
        net_gain = (gross_gain - (x.entry + x.target) * cost) * x.fx
    net_rr = net_gain / unit_loss if net_gain is not None else None
    return SizingResult(
        quantity=qty,
        limited_by=limiter if qty > 0 else "minimum",
        risk_budget=budget,
        loss_at_stop=qty * unit_loss,
        loss_at_stop_pct=qty * unit_loss / x.equity * 100,
        stop_distance=distance,
        stop_distance_pct=distance / x.entry * 100,
        position_value=qty * unit_value,
        position_pct=qty * unit_value / x.equity * 100,
        gain_at_target=qty * net_gain if net_gain is not None else None,
        risk_reward=gross_gain / distance if gross_gain is not None else None,
        risk_reward_net=net_rr,
        break_even_hit_rate=1 / (1 + net_rr) if net_rr is not None and net_rr > 0 else None,
    )


class OpenPosition(BaseModel):
    symbol: str
    asset_class: str
    value: float
    """Aktueller Wert in Basiswährung."""
    open_risk: float
    """Verlust bis zum Stop; ohne Stop der volle Positionswert."""
    has_stop: bool


class TradePlan(BaseModel):
    symbol: str
    asset_class: str
    quantity: float
    entry: float
    stop: float | None
    target: float | None = None
    fx: float = 1.0
    cost_pct: float = 0.15


class Check(BaseModel):
    code: str
    severity: Severity
    message: str
    value: float | None = None
    limit: float | None = None


class RiskCheck(BaseModel):
    allowed: bool
    checks: list[Check]
    trade_risk: float
    trade_risk_pct: float
    position_pct: float
    open_risk_pct_after: float


def _pct(x: float) -> str:
    return num(x) + " %"


def check_trade(
    plan: TradePlan,
    *,
    equity: float,
    cash: float,
    positions: list[OpenPosition],
    limits: Limits,
    day_pnl_pct: float | None,
) -> RiskCheck:
    """Prüft einen Kauf gegen alle Leitplanken. `block` verhindert die Order serverseitig."""
    checks: list[Check] = []

    def add(
        code: str, severity: Severity, message: str, value: float | None = None, limit: float | None = None
    ) -> None:
        checks.append(Check(code=code, severity=severity, message=message, value=value, limit=limit))

    cost = plan.cost_pct / 100
    value = plan.quantity * plan.entry * plan.fx
    if equity <= 0:
        return RiskCheck(
            allowed=False,
            trade_risk=0,
            trade_risk_pct=0,
            position_pct=0,
            open_risk_pct_after=0,
            checks=[Check(code="equity", severity="block", message="Das Konto enthält kein Kapital.")],
        )
    if plan.stop is None:
        risk = value
        add("stop_missing", "block", "Ohne Stop-Loss wäre der gesamte Einsatz im Risiko. Bitte einen Stop setzen.")
    elif plan.stop >= plan.entry:
        risk = value
        add("stop_side", "block", "Der Stop-Loss muss unter dem Einstieg liegen.")
    else:
        risk = plan.quantity * ((plan.entry - plan.stop) + (plan.entry + plan.stop) * cost) * plan.fx
    risk_pct = risk / equity * 100
    hard = min(limits.max_risk_per_trade_pct, ABSOLUTE_MAX_RISK_PCT)
    if plan.stop is not None and plan.stop < plan.entry:
        if risk_pct > hard + 0.005:
            add(
                "trade_risk",
                "block",
                f"Risiko {_pct(risk_pct)} des Kapitals, erlaubt sind {_pct(hard)}.",
                risk_pct,
                hard,
            )
        elif risk_pct > limits.risk_per_trade_pct + 0.005:
            add(
                "trade_risk",
                "warn",
                f"Risiko {_pct(risk_pct)} liegt über deinem Standard von {_pct(limits.risk_per_trade_pct)}.",
                risk_pct,
                hard,
            )
        else:
            add("trade_risk", "ok", f"Risiko {_pct(risk_pct)} des Kapitals.", risk_pct, hard)
        distance = (plan.entry - plan.stop) / plan.entry * 100
        if distance < 0.3:
            add(
                "stop_tight",
                "warn",
                f"Stop nur {_pct(distance)} entfernt; normales Rauschen kann ihn auslösen.",
                distance,
            )

    same = sum(p.value for p in positions if p.symbol == plan.symbol)
    position_pct = (same + value) / equity * 100
    add(
        "position_size",
        "block" if position_pct > limits.max_position_pct + 0.005 else "ok",
        f"Positionsgröße {_pct(position_pct)} des Kapitals, erlaubt sind {_pct(limits.max_position_pct)}.",
        position_pct,
        limits.max_position_pct,
    )
    if plan.asset_class == "crypto":
        crypto = (sum(p.value for p in positions if p.asset_class == "crypto") + value) / equity * 100
        add(
            "crypto_share",
            "block" if crypto > limits.max_crypto_pct + 0.005 else "ok",
            f"Krypto-Anteil danach {_pct(crypto)}, erlaubt sind {_pct(limits.max_crypto_pct)}.",
            crypto,
            limits.max_crypto_pct,
        )
    open_after = (sum(p.open_risk for p in positions) + risk) / equity * 100
    unprotected = [p.symbol for p in positions if not p.has_stop]
    add(
        "open_risk",
        "block" if open_after > limits.max_open_risk_pct + 0.005 else "ok",
        f"Offenes Gesamtrisiko danach {_pct(open_after)}, erlaubt sind {_pct(limits.max_open_risk_pct)}."
        + (f" Ohne Stop und daher voll gezählt: {', '.join(unprotected)}." if unprotected else ""),
        open_after,
        limits.max_open_risk_pct,
    )
    needed = value * (1 + cost)
    if needed > cash + 0.005:
        add("cash", "block", "Das verfügbare Kapital reicht nicht aus. Hebel ist nicht vorgesehen.", needed, cash)
    if day_pnl_pct is not None and day_pnl_pct <= -limits.daily_loss_limit_pct:
        add(
            "daily_loss",
            "block",
            f"Tagesverlust {_pct(day_pnl_pct)}: Limit von {_pct(limits.daily_loss_limit_pct)} erreicht. Heute keine neuen Käufe.",
            day_pnl_pct,
            limits.daily_loss_limit_pct,
        )
    if plan.target is not None and plan.stop is not None and plan.stop < plan.entry:
        if plan.target <= plan.entry:
            add("target_side", "block", "Das Kursziel muss über dem Einstieg liegen.")
        else:
            rr = (plan.target - plan.entry) / (plan.entry - plan.stop)
            ok = rr >= limits.min_risk_reward - 0.005
            add(
                "risk_reward",
                "ok" if ok else "warn",
                f"Chance/Risiko {num(rr)} : 1"
                + ("." if ok else f", dein Minimum ist {num(limits.min_risk_reward)} : 1."),
                rr,
                limits.min_risk_reward,
            )
    return RiskCheck(
        allowed=all(c.severity != "block" for c in checks),
        checks=checks,
        trade_risk=risk,
        trade_risk_pct=risk_pct,
        position_pct=position_pct,
        open_risk_pct_after=open_after,
    )


# --- Portfolio-Statistik ----------------------------------------------------------


class DrawdownStats(BaseModel):
    max_drawdown_pct: float
    current_drawdown_pct: float
    peak_index: int
    trough_index: int


def drawdown(values: np.ndarray) -> DrawdownStats | None:
    if len(values) < 2 or (values <= 0).any():
        return None
    peaks = np.maximum.accumulate(values)
    dd = values / peaks - 1
    trough = int(dd.argmin())
    return DrawdownStats(
        max_drawdown_pct=float(-dd[trough] * 100),
        current_drawdown_pct=float(-dd[-1] * 100),
        peak_index=int(values[: trough + 1].argmax()),
        trough_index=trough,
    )


class PortfolioRisk(BaseModel):
    observations: int
    start: int
    end: int
    volatility_annual_pct: float
    var95_pct: float
    var99_pct: float
    es95_pct: float
    var95_normal_pct: float
    drawdown: DrawdownStats | None
    correlation_symbols: list[str]
    correlation: list[list[float | None]]
    curve_time: list[int]
    curve: list[float]
    """Verlauf der heutigen Gewichte in der Vergangenheit, Start = 100 (Simulation, keine echte Historie)."""


MIN_OBSERVATIONS = 60


def portfolio_risk(series: dict[str, dict[int, float]], weights: dict[str, float]) -> PortfolioRisk | None:
    """`series`: Tagesschlusskurse in Basiswährung je Symbol. `weights`: Anteil am Gesamtkapital, Rest = Cash."""
    symbols = [s for s in weights if series.get(s)]
    if not symbols:
        return None
    days = sorted(set.intersection(*(set(series[s]) for s in symbols)))
    if len(days) <= MIN_OBSERVATIONS:
        return None
    prices = np.array([[series[s][d] for d in days] for s in symbols])
    returns = prices[:, 1:] / prices[:, :-1] - 1
    w = np.array([weights[s] for s in symbols])
    port = w @ returns
    years = (days[-1] - days[0]) / (365.25 * 86400)
    q95, q99 = np.quantile(port, [0.05, 0.01])
    tail = port[port <= q95]
    with np.errstate(invalid="ignore", divide="ignore"):
        corr = np.corrcoef(returns) if len(symbols) > 1 else np.array([[1.0]])
    curve = 100 * np.concatenate([[1.0], np.cumprod(1 + port)])
    return PortfolioRisk(
        observations=len(port),
        start=days[0],
        end=days[-1],
        volatility_annual_pct=float(port.std(ddof=1) * math.sqrt(len(port) / years) * 100),
        var95_pct=float(max(0, -q95) * 100),
        var99_pct=float(max(0, -q99) * 100),
        es95_pct=float(max(0, -tail.mean()) * 100),
        var95_normal_pct=float(max(0, 1.6448536 * port.std(ddof=1) - port.mean()) * 100),
        drawdown=drawdown(curve),
        correlation_symbols=symbols,
        correlation=[[float(x) if np.isfinite(x) else None for x in row] for row in corr],
        curve_time=days,
        curve=curve.tolist(),
    )


class Slice(BaseModel):
    key: str
    value: float
    pct: float


def breakdown(items: list[tuple[str, float]]) -> list[Slice]:
    total = sum(v for _, v in items)
    sums: dict[str, float] = {}
    for key, value in items:
        sums[key] = sums.get(key, 0) + value
    return sorted(
        (Slice(key=k, value=v, pct=v / total * 100 if total else 0) for k, v in sums.items() if v > 0),
        key=lambda s: -s.value,
    )


def effective_positions(values: list[float]) -> float | None:
    """Kehrwert des Herfindahl-Index: Wie viele gleich große Positionen entsprächen dieser Verteilung?"""
    total = sum(values)
    return 1 / sum((v / total) ** 2 for v in values) if total > 0 else None


class RebalanceItem(BaseModel):
    key: str
    current_pct: float
    target_pct: float
    drift_pct: float
    amount: float
    """Positiv = aufstocken, negativ = reduzieren (Basiswährung)."""
    action: Literal["buy", "sell", "hold"]


def rebalance(values: dict[str, float], targets: dict[str, float], tolerance: float = 5.0) -> list[RebalanceItem]:
    total = sum(values.values())
    if total <= 0:
        return []
    out = []
    for key in dict.fromkeys([*targets, *values]):
        current, target = values.get(key, 0) / total * 100, targets.get(key, 0)
        drift = current - target
        if current == 0 and target == 0:
            continue
        action: Literal["buy", "sell", "hold"] = "hold" if abs(drift) < tolerance else ("sell" if drift > 0 else "buy")
        out.append(
            RebalanceItem(
                key=key,
                current_pct=current,
                target_pct=target,
                drift_pct=drift,
                amount=-drift / 100 * total,
                action=action,
            )
        )
    return out
