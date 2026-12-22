import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import func, select

from app.ai.reports import DataSource
from app.api.deps import AnalystDep, Md
from app.models import Analysis
from app.security import AppSettings, CurrentUser, Session
from app.services.portfolio import load_portfolio

router = APIRouter(prefix="/analyses", tags=["analysis"])

ReportKind = Literal["asset", "portfolio", "market", "compare"]


class AnalysisInput(BaseModel):
    kind: ReportKind
    symbols: list[str] = Field(default_factory=list, max_length=5)
    question: Annotated[str, StringConstraints(strip_whitespace=True, max_length=600)] | None = None
    portfolio_id: uuid.UUID | None = None
    engine: Literal["auto", "quant"] = "auto"

    @model_validator(mode="after")
    def _shape(self) -> "AnalysisInput":
        self.symbols = list(dict.fromkeys(self.symbols))
        if self.kind == "asset" and len(self.symbols) != 1:
            raise ValueError("Eine Einzelanalyse benötigt genau ein Symbol.")
        if self.kind == "compare" and len(self.symbols) < 2:
            raise ValueError("Ein Vergleich benötigt mindestens zwei Symbole.")
        if self.kind == "portfolio" and self.portfolio_id is None:
            raise ValueError("Bitte ein Depot wählen.")
        return self


class AnalysisInfo(BaseModel):
    model_config = {"from_attributes": True}

    id: uuid.UUID
    kind: ReportKind
    symbols: list[str]
    question: str | None
    status: Literal["running", "done", "failed"]
    engine: Literal["claude", "quant"]
    model: str | None
    is_demo: bool
    error: str | None
    created_at: datetime
    finished_at: datetime | None
    headline: str | None = None


class AnalysisOut(AnalysisInfo):
    report: dict[str, Any] | None
    sources: list[DataSource] | None
    usage: dict[str, int] | None


def _info(row: Analysis) -> AnalysisInfo:
    out = AnalysisInfo.model_validate(row)
    out.headline = row.report.get("headline") if row.report else None
    return out


@router.get("")
async def list_analyses(
    user: CurrentUser, session: Session, kind: ReportKind | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 30
) -> list[AnalysisInfo]:
    query = select(Analysis).where(Analysis.user_id == user.id)
    if kind:
        query = query.where(Analysis.kind == kind)
    return [_info(r) for r in await session.scalars(query.order_by(Analysis.created_at.desc()).limit(limit))]


@router.post("", status_code=202)
async def create_analysis(
    body: AnalysisInput, user: CurrentUser, session: Session, md: Md, analyst: AnalystDep, settings: AppSettings
) -> AnalysisInfo:
    """Startet eine Analyse im Hintergrund. Fortschritt kommt per WebSocket oder über `GET /analyses/{id}`."""
    for symbol in body.symbols:
        await md.register(symbol)
    if body.portfolio_id and await load_portfolio(session, user.id, body.portfolio_id) is None:
        raise HTTPException(404, "Depot nicht gefunden.")
    engine = "claude" if analyst.claude.enabled and body.engine == "auto" else "quant"
    if engine == "quant" and body.kind not in ("asset", "market"):
        raise HTTPException(409, "Diese Analyse benötigt den KI-Analysten. Bitte ANTHROPIC_API_KEY hinterlegen.")
    mine = select(func.count()).select_from(Analysis).where(Analysis.user_id == user.id)
    if (await session.scalar(mine.where(Analysis.status == "running")) or 0) >= 2:
        raise HTTPException(429, "Es laufen bereits zwei Analysen. Bitte kurz warten.")
    since = datetime.now(UTC) - timedelta(days=1)
    if (
        engine == "claude"
        and (await session.scalar(mine.where(Analysis.engine == "claude", Analysis.created_at > since)) or 0)
        >= settings.ai_daily_limit
    ):
        raise HTTPException(429, f"Tageslimit von {settings.ai_daily_limit} KI-Analysen erreicht (AI_DAILY_LIMIT).")
    row = Analysis(
        user_id=user.id,
        kind=body.kind,
        symbols=body.symbols,
        question=body.question or None,
        status="running",
        engine=engine,
    )
    session.add(row)
    await session.commit()
    analyst.start(row.id, body.portfolio_id)
    return _info(row)


@router.get("/{analysis_id}")
async def get_analysis(analysis_id: uuid.UUID, user: CurrentUser, session: Session) -> AnalysisOut:
    row = await session.scalar(select(Analysis).where(Analysis.id == analysis_id, Analysis.user_id == user.id))
    if row is None:
        raise HTTPException(404, "Analyse nicht gefunden.")
    out = AnalysisOut.model_validate(row)
    out.headline = row.report.get("headline") if row.report else None
    return out


@router.delete("/{analysis_id}", status_code=204)
async def delete_analysis(analysis_id: uuid.UUID, user: CurrentUser, session: Session) -> None:
    row = await session.scalar(select(Analysis).where(Analysis.id == analysis_id, Analysis.user_id == user.id))
    if row is None:
        raise HTTPException(404, "Analyse nicht gefunden.")
    await session.delete(row)
    await session.commit()
