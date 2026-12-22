"""HTTP-Hilfen für Anbieter: einheitliche Fehler, keine Schlüssel in Meldungen."""

import contextlib
from datetime import UTC, datetime
from typing import Any

import httpx

from app.logging import log
from app.marketdata.types import ProviderError, RateLimited


def make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(12.0, connect=6.0),
        headers={"User-Agent": "atlas-ai/0.1", "Accept": "application/json"},
        follow_redirects=True,
        limits=httpx.Limits(max_connections=20),
    )


async def get_json(
    client: httpx.AsyncClient, label: str, url: str, *, errors_in_body: bool = False, **kwargs: Any
) -> Any:
    """`errors_in_body`: Der Anbieter erklärt Fehler im JSON-Text; der Aufrufer wertet ihn aus."""
    try:
        response = await client.get(url, **kwargs)
    except httpx.HTTPError as err:
        log.warning("provider_unreachable", provider=label, error=type(err).__name__)
        raise ProviderError(f"{label} ist nicht erreichbar.") from err
    if response.status_code in (418, 429):
        raise RateLimited(f"{label}: Abruflimit erreicht.")
    if errors_in_body and 400 <= response.status_code < 500:
        with contextlib.suppress(ValueError):
            if isinstance(body := response.json(), dict):
                return body
    if response.status_code in (401, 403):
        raise ProviderError(f"{label} hat den Zugriff abgelehnt (API-Schlüssel oder Tarif prüfen).")
    if response.status_code >= 400:
        raise ProviderError(f"{label} antwortet mit HTTP {response.status_code}.")
    try:
        return response.json()
    except ValueError as err:
        raise ProviderError(f"{label} lieferte keine gültigen Daten.") from err


def num(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out and abs(out) != float("inf") else None


def from_ts(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)
