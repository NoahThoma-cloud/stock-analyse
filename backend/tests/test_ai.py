"""Claude-Anbindung gegen einen nachgestellten API-Server (gleicher Client, gleiches Streaming-Format)."""

import asyncio
import json

import anthropic
import httpx2
import pytest

from app.ai.analyst import Analyst, finalize
from app.ai.claude import AiError, Claude
from app.ai.reports import AssetDraft, MarketDraft
from app.cache import get_cache
from app.config import Settings, get_settings
from app.db import get_db

SCENARIO = {"thesis": "t", "trigger": "t", "target_price": 1.0, "probability_pct": 33}
DRAFT = {
    "headline": "Kernaussage", "stance": "neutral", "executive_summary": "s", "market_status": "s", "technical_analysis": "s",
    "fundamental_analysis": "s", "news_summary": "s", "macro_context": "s", "bull_case": SCENARIO,
    "base_case": {**SCENARIO, "probability_pct": 34}, "bear_case": SCENARIO,
    "setup": {"direction": "none", "timeframe": "1d", "rationale": "Abwarten", "entry_low": None, "entry_high": None,
              "stop_loss": None, "take_profit": None},
    "invalidation": "i", "key_risks": ["r"], "missing_data": [], "confidence": 60, "confidence_reason": "c",
    "web_sources": [{"title": "Echt", "url": "https://real.example"}, {"title": "Erfunden", "url": "https://fake.example"}],
}  # fmt: skip
SEARCH = {
    "type": "web_search_tool_result", "tool_use_id": "srv_1",
    "content": [{"type": "web_search_result", "url": "https://real.example", "title": "Echt", "encrypted_content": "x", "page_age": None}],
}  # fmt: skip


def sse(content, stop):
    """Baut einen Antwort-Stream im Format der Messages API."""
    events = [("message_start", {"message": {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "test-model", "content": [], "stop_reason": None,
        "stop_sequence": None, "usage": {"input_tokens": 100, "output_tokens": 1},
    }})]  # fmt: skip
    for i, block in enumerate(content):
        start, delta = block, None
        if block["type"] == "text":
            start, delta = {"type": "text", "text": ""}, {"type": "text_delta", "text": block["text"]}
        elif block["type"] == "tool_use":
            start, delta = (
                {**block, "input": {}},
                {"type": "input_json_delta", "partial_json": json.dumps(block["input"])},
            )
        events.append(("content_block_start", {"index": i, "content_block": start}))
        if delta:
            events.append(("content_block_delta", {"index": i, "delta": delta}))
        events.append(("content_block_stop", {"index": i}))
    events += [
        ("message_delta", {"delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 50}}),
        ("message_stop", {}),
    ]
    return "".join(f"event: {n}\ndata: {json.dumps({'type': n, **d})}\n\n" for n, d in events)


@pytest.fixture
def fake():
    """Claude mit vorgegebenen Antworten; `requests` enthält die gesendeten Anfragen."""

    class Fake:
        def __init__(self):
            self.requests, self.turns = [], []

        def handle(self, request):
            if request.url.path == "/v1/models":
                rows = [
                    ("claude-opus-1", "2020-01-01"),
                    ("claude-opus-2", "2021-01-01"),
                    ("claude-other-9", "2030-01-01"),
                ]
                data = [{"type": "model", "id": i, "display_name": i, "created_at": f"{d}T00:00:00Z"} for i, d in rows]
                return httpx2.Response(200, json={"data": data, "has_more": False, "first_id": None, "last_id": None})
            self.requests.append((dict(request.headers), json.loads(request.content)))
            turn = self.turns.pop(0)
            if isinstance(turn, int):
                return httpx2.Response(turn, json={"type": "error", "error": {"type": "x", "message": "m"}})
            return httpx2.Response(200, text=sse(*turn), headers={"content-type": "text/event-stream"})

        def claude(self, **kw):
            client = anthropic.AsyncAnthropic(
                api_key="test", base_url="http://claude.test", max_retries=0,
                http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(self.handle)),
            )  # fmt: skip
            return Claude(Settings(_env_file=None, **{"anthropic_model": "test-model", **kw}), client)

    return Fake()


@pytest.fixture
def with_ai(services, fake):
    services.analyst = Analyst(get_settings(), get_db(), get_cache(), services.md, fake.claude())
    return fake


async def finish(api, body):
    r = await api.post("/analyses", json=body)
    assert r.status_code == 202, r.text
    for _ in range(200):
        out = (await api.get(f"/analyses/{r.json()['id']}")).json()
        if out["status"] != "running":
            return out
        await asyncio.sleep(0.05)
    raise AssertionError("Analyse hängt")


def text(value):
    return {"type": "text", "text": json.dumps(value)}


async def test_full_run_with_tool_call_and_web_search(api, with_ai):
    call = {
        "type": "tool_use",
        "id": "toolu_1",
        "name": "get_technicals",
        "input": {"symbol": "BTC-EUR", "timeframe": "1h"},
    }
    bad = {"type": "tool_use", "id": "toolu_2", "name": "get_fundamentals", "input": {"symbol": "BTC-EUR"}}
    with_ai.turns = [([call, bad], "tool_use"), ([SEARCH, text(DRAFT)], "end_turn")]
    out = await finish(api, {"kind": "asset", "symbols": ["BTC-EUR"], "question": "Lohnt sich ein Einstieg?"})
    assert out["status"] == "done" and out["engine"] == "claude" and out["model"] == "test-model"
    headers, first = with_ai.requests[0]
    assert first["output_config"]["format"]["type"] == "json_schema" and first["fallbacks"] == "default"
    assert "server-side-fallback" in headers["anthropic-beta"] and "tool_choice" not in first
    names = {t["name"] for t in first["tools"]}
    assert {"get_quote", "get_portfolio", "web_search"} <= names
    assert not names & {"place_order", "confirm_order"}, "Claude darf nicht handeln können"
    prompt = first["messages"][0]["content"]
    assert (
        "synthetische Demo-Daten" in prompt
        and "Lohnt sich ein Einstieg?" in prompt
        and 'name="quote BTC-EUR"' in prompt
    )
    second = with_ai.requests[1][1]["messages"]
    assert second[0] == first["messages"][0] and [m["role"] for m in second] == ["user", "assistant", "user"]
    ok, failed = second[2]["content"]
    assert not ok["is_error"] and '"rsi14"' in ok["content"]
    assert failed["is_error"] and "nur für Aktien" in failed["content"]
    assert [s["url"] for s in out["report"]["web_sources"]] == ["https://real.example"]
    assert out["report"]["confidence"] is None and any("Demo" in n for n in out["report"]["system_notes"])
    assert any(s["kind"] == "Kerzen BTC-EUR 1h" and s["quality"] == "demo" for s in out["sources"])
    assert out["usage"]["input_tokens"] == 200 and out["usage"]["output_tokens"] == 100


@pytest.mark.parametrize(
    ("turn", "message"),
    [
        (401, "ungültig"), (404, "existiert nicht"), (429, "Ratenlimit"), (([], "refusal"), "abgelehnt"),
        (([], "max_tokens"), "zu lang"), (([], "schema_enforcement_failed"), "kein verwertbares"),
        (([{"type": "text", "text": "{kaputt"}], "end_turn"), "kein verwertbares"),
    ],
)  # fmt: skip
async def test_failures_are_reported_not_faked(api, with_ai, turn, message):
    with_ai.turns = [turn]
    out = await finish(api, {"kind": "market"})
    assert out["status"] == "failed" and message in out["error"] and out["report"] is None


async def test_paused_turn_is_resumed(api, with_ai):
    draft = {f: "x" for f in MarketDraft.model_fields} | {
        "sections": [], "watch_next": [], "missing_data": [], "confidence": 40, "web_sources": [],
    }  # fmt: skip
    with_ai.turns = [([{"type": "text", "text": "…"}], "pause_turn"), ([text(draft)], "end_turn")]
    assert (await finish(api, {"kind": "market"}))["status"] == "done"
    assert with_ai.requests[1][1]["messages"][-1]["role"] == "assistant"


async def test_model_discovery_prefers_newest_opus(services, fake):
    assert await fake.claude(anthropic_model=None).model() == "claude-opus-2"


async def test_without_key_the_report_is_rule_based_and_says_so(api):
    out = await finish(api, {"kind": "asset", "symbols": ["AAPL"]})
    assert out["status"] == "done" and out["engine"] == "quant" and out["model"] is None
    assert "keine KI-Einschätzung" in out["report"]["executive_summary"]
    cases = {k: {**out["report"][k], "probability_pct": 0} for k in ("bull_case", "base_case", "bear_case")}
    assert all(out["report"][k]["probability_pct"] is None for k in cases), "ohne KI keine Wahrscheinlichkeiten"
    AssetDraft.model_validate({**out["report"], **cases, "confidence": 0})
    paper = (await api.get("/portfolios")).json()[0]["id"]
    r = await api.post("/analyses", json={"kind": "portfolio", "portfolio_id": paper})
    assert r.status_code == 409 and "ANTHROPIC_API_KEY" in r.json()["detail"]


def setup(**kw):
    draft = json.loads(json.dumps(DRAFT))
    draft["setup"] |= {
        "direction": "long", "entry_low": 99.0, "entry_high": 101.0, "stop_loss": 95.0, "take_profit": 110.0, **kw,
    }  # fmt: skip
    return finalize("asset", draft, 100.0, False, {})


def test_risk_reward_is_computed_by_the_server():
    assert setup()["setup"]["risk_reward"] == 2.0


@pytest.mark.parametrize(
    "bad",
    [
        {"stop_loss": 105.0},
        {"take_profit": 98.0},
        {"stop_loss": None},
        {"entry_low": 900.0, "entry_high": 901.0, "take_profit": 999.0},
    ],
)
def test_implausible_setups_are_dropped_with_note(bad):
    out = setup(**bad)
    assert (
        out["setup"]["direction"] == "none"
        and out["setup"]["stop_loss"] is None
        and "verworfen" in out["system_notes"][0]
    )


async def test_no_key_raises(services):
    with pytest.raises(AiError, match="ANTHROPIC_API_KEY"):
        await Claude(Settings(_env_file=None)).model()
