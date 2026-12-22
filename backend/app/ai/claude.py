"""Anbindung an die Anthropic Messages API: Tool-Schleife mit strukturierter Endausgabe."""

import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import anthropic
from pydantic import BaseModel, ValidationError

from app.ai.tools import Toolbox
from app.config import Settings
from app.logging import log

MAX_ROUNDS = 10
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AiError(Exception):
    """Text ist für Benutzer bestimmt."""


@dataclass
class ClaudeResult:
    draft: BaseModel
    model: str
    usage: dict[str, int]
    web_results: dict[str, str] = field(default_factory=dict)
    """URL → Titel aller Seiten, die die Websuche tatsächlich geliefert hat."""


class Claude:
    def __init__(self, settings: Settings, client: anthropic.AsyncAnthropic | None = None) -> None:
        self.settings = settings
        key = settings.anthropic_api_key
        self.client = client or (anthropic.AsyncAnthropic(api_key=key.get_secret_value()) if key else None)
        self._resolved: tuple[str, float] | None = None

    @property
    def enabled(self) -> bool:
        return self.client is not None

    async def model(self) -> str:
        """Konfiguriertes Modell oder das neueste Opus laut Models-API (einen Tag gemerkt)."""
        if self.settings.anthropic_model:
            return self.settings.anthropic_model
        if self._resolved and time.time() - self._resolved[1] < 86400:
            return self._resolved[0]
        if self.client is None:
            raise AiError("Kein ANTHROPIC_API_KEY hinterlegt.")
        candidates = [m async for m in self.client.models.list(limit=100) if m.id.startswith("claude-opus-")]
        if not candidates:
            raise AiError("Für diesen API-Schlüssel ist kein Opus-Modell verfügbar. Bitte ANTHROPIC_MODEL setzen.")
        self._resolved = (max(candidates, key=lambda m: m.created_at).id, time.time())
        return self._resolved[0]

    async def run(
        self,
        *,
        system: str,
        prompt: str,
        toolbox: Toolbox,
        output: type[BaseModel],
        on_progress: Callable[[str], Awaitable[None]],
    ) -> ClaudeResult:
        try:
            return await self._run(system, prompt, toolbox, output, on_progress)
        except anthropic.AuthenticationError as err:
            raise AiError("Der Anthropic-API-Schlüssel ist ungültig.") from err
        except anthropic.PermissionDeniedError as err:
            raise AiError("Der API-Schlüssel hat keinen Zugriff auf dieses Modell oder die Websuche.") from err
        except anthropic.NotFoundError as err:
            raise AiError("Das konfigurierte Claude-Modell existiert nicht. Bitte ANTHROPIC_MODEL prüfen.") from err
        except anthropic.RateLimitError as err:
            raise AiError("Anthropic-Ratenlimit erreicht. Bitte in einigen Minuten erneut versuchen.") from err
        except anthropic.APIStatusError as err:
            log.error("anthropic_error", status=err.status_code, request_id=err.request_id, message=err.message)
            raise AiError(f"Die Claude API meldet einen Fehler (HTTP {err.status_code}).") from err
        except anthropic.APIConnectionError as err:
            raise AiError("Die Claude API ist nicht erreichbar.") from err

    async def _run(
        self,
        system: str,
        prompt: str,
        toolbox: Toolbox,
        output: type[BaseModel],
        on_progress: Callable[[str], Awaitable[None]],
    ) -> ClaudeResult:
        if self.client is None:
            raise AiError("Kein ANTHROPIC_API_KEY hinterlegt.")
        cfg = self.settings
        model = await self.model()
        tools: list[Any] = toolbox.definitions()
        if cfg.ai_web_search:
            tools.append({"type": "web_search_20260318", "name": "web_search", "max_uses": cfg.ai_web_search_max_uses})
        params: dict[str, Any] = {
            "model": model,
            "max_tokens": cfg.ai_max_tokens,
            "system": system,
            "tools": tools,
            "cache_control": {"type": "ephemeral"},
            "output_config": {
                "effort": cfg.ai_effort,
                "format": {"type": "json_schema", "schema": anthropic.transform_schema(output)},
            },
        }
        if cfg.ai_refusal_fallback:
            params |= {"betas": [FALLBACK_BETA], "fallbacks": "default"}
        # Der Verlauf wird nur angehängt, nie umgeschrieben: Thinking-Blöcke gelten nur im Original-Verlauf.
        messages: list[Any] = [{"role": "user", "content": prompt}]
        usage: dict[str, int] = {}
        web: dict[str, str] = {}
        for _ in range(MAX_ROUNDS):
            async with self.client.beta.messages.stream(messages=messages, **params) as stream:
                response = await stream.get_final_message()
            for key in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
                usage[key] = usage.get(key, 0) + (getattr(response.usage, key, None) or 0)
            for block in response.content:
                if block.type == "web_search_tool_result" and isinstance(block.content, list):
                    web.update({r.url: r.title for r in block.content})
            if response.container is not None:
                params["container"] = response.container.id
            match response.stop_reason:
                case "end_turn":
                    text = next((b.text for b in reversed(response.content) if b.type == "text"), None)
                    return ClaudeResult(self._parse(text, output), response.model, usage, web)
                case "pause_turn":
                    messages.append({"role": "assistant", "content": response.content})
                case "tool_use":
                    calls = [b for b in response.content if b.type == "tool_use"]
                    await on_progress(
                        f"Claude prüft: {', '.join(dict.fromkeys(TOOL_LABELS.get(c.name, c.name) for c in calls))}"
                    )
                    results = []
                    for call in calls:
                        content, failed = await toolbox.call(call.name, call.input)
                        results.append(
                            {"type": "tool_result", "tool_use_id": call.id, "content": content, "is_error": failed}
                        )
                    messages += [
                        {"role": "assistant", "content": response.content},
                        {"role": "user", "content": results},
                    ]
                case "refusal":
                    raise AiError("Claude hat diese Anfrage abgelehnt.")
                case "max_tokens":
                    raise AiError("Die Analyse wurde zu lang. AI_MAX_TOKENS erhöhen oder die Frage eingrenzen.")
                case other:
                    log.warning("anthropic_stop", reason=other)
                    raise AiError("Claude lieferte kein verwertbares Ergebnis. Bitte erneut versuchen.")
        raise AiError("Die Analyse benötigte zu viele Zwischenschritte und wurde beendet.")

    @staticmethod
    def _parse(text: str | None, output: type[BaseModel]) -> BaseModel:
        try:
            return output.model_validate(json.loads(text or ""))
        except (ValueError, ValidationError) as err:
            raise AiError("Claude lieferte kein verwertbares Ergebnis. Bitte erneut versuchen.") from err


TOOL_LABELS = {
    "get_quote": "Kurse",
    "get_technicals": "Charttechnik",
    "get_signals": "Signale",
    "get_fundamentals": "Fundamentaldaten",
    "get_news": "Nachrichten",
    "get_portfolio": "Depot",
    "calculate_position_size": "Positionsgröße",
}
