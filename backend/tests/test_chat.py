"""Tests for the chat endpoints. None of them calls the real LLM."""

import asyncio
import json
import os

os.environ["LLM_MOCK"] = "true"

import litellm
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app import chat
from app.database import get_db
from app.main import app
from app.market.cache import price_cache


@pytest.fixture(autouse=True)
def no_real_llm(monkeypatch):
    """Fail any test that reaches the LLM without replacing it."""
    calls = []

    async def refuse(**kwargs):
        calls.append(kwargs)
        raise RuntimeError("unexpected LLM call")

    monkeypatch.setattr(chat, "acompletion", refuse)
    yield
    assert calls == []


@pytest.fixture(autouse=True)
def seed_prices():
    """Seed the price cache with test prices."""
    price_cache.update("AAPL", 150.0)
    price_cache.update("TSLA", 250.0)
    yield
    price_cache._prices.clear()


@pytest_asyncio.fixture
async def client(tmp_path):
    """Async test client with a fresh per-test SQLite DB."""
    import app.database as database

    db_file = str(tmp_path / "test.db")
    database.DB_PATH = db_file
    await database.init_db()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_health(client):
    resp = await client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_chat_greeting(client):
    resp = await client.post("/api/chat", json={"message": "hello"})
    assert resp.status_code == 200
    data = resp.json()
    assert "FinAlly" in data["message"]
    assert data["trades"] is None
    assert data["watchlist_changes"] is None


async def test_chat_buy_aapl(client):
    """Mock buy always buys 10 shares of the matched ticker."""
    resp = await client.post("/api/chat", json={"message": "buy some AAPL"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["trades"] is not None
    assert len(data["trades"]) == 1
    trade = data["trades"][0]
    assert trade["ticker"] == "AAPL"
    assert trade["side"] == "buy"
    assert trade["quantity"] == 10
    # No errors appended
    assert "Errors" not in data["message"]


async def test_chat_sell_insufficient(client):
    """Selling without owning shares should report error in message."""
    resp = await client.post("/api/chat", json={"message": "sell some AAPL"})
    assert resp.status_code == 200
    data = resp.json()
    # Upstream appends errors to message
    assert "Insufficient" in data["message"] or "Errors" in data["message"]


async def test_chat_buy_then_sell(client):
    """Buy then sell should succeed."""
    # Buy first (10 shares at $250 = $2500)
    resp = await client.post("/api/chat", json={"message": "buy some TSLA"})
    data = resp.json()
    assert data["trades"][0]["ticker"] == "TSLA"
    assert "Errors" not in data["message"]

    # Sell (10 shares at the current price)
    resp = await client.post("/api/chat", json={"message": "sell some TSLA"})
    data = resp.json()
    assert "Insufficient" not in data["message"]


async def test_chat_trades_at_current_price(client):
    """Buys and sells both use the price in the cache at the time."""
    await client.post("/api/chat", json={"message": "buy some TSLA"})
    portfolio = (await client.get("/api/portfolio")).json()
    assert portfolio["positions"][0]["avg_cost"] == 250.0
    assert portfolio["cash_balance"] == 7500.0

    price_cache.update("TSLA", 300.0)
    await client.post("/api/chat", json={"message": "sell some TSLA"})
    portfolio = (await client.get("/api/portfolio")).json()
    assert portfolio["positions"] == []
    assert portfolio["cash_balance"] == 10500.0


async def test_chat_buy_without_price(client):
    """A ticker with no price can't be traded."""
    resp = await client.post("/api/chat", json={"message": "buy some NVDA"})
    assert "No price available for NVDA" in resp.json()["message"]
    portfolio = (await client.get("/api/portfolio")).json()
    assert portfolio["positions"] == []
    assert portfolio["cash_balance"] == 10000.0


async def test_chat_negative_quantity(client, monkeypatch):
    """A negative quantity is refused and leaves the cash alone."""
    trade = chat.TradeAction(ticker="AAPL", side="buy", quantity=-5)
    response = chat.LLMReply(message="Buying.", trades=[trade])
    monkeypatch.setattr(chat, "_mock_response", lambda message: response)

    resp = await client.post("/api/chat", json={"message": "buy -5 AAPL"})
    assert "Quantity must be positive" in resp.json()["message"]
    portfolio = (await client.get("/api/portfolio")).json()
    assert portfolio["positions"] == []
    assert portfolio["cash_balance"] == 10000.0


async def test_chat_buy_insufficient_cash(client):
    """Buying more than cash allows should fail. 10 * $150 = $1500, so
    need to exhaust cash first."""
    # Buy 7 times: 7 * 10 * $150 = $10,500 > $10,000
    # First 6 buys: 6 * $1500 = $9000 (leaving $1000)
    for _ in range(6):
        await client.post("/api/chat", json={"message": "buy some AAPL"})

    # 7th buy: $1500 > $1000 remaining
    resp = await client.post("/api/chat", json={"message": "buy some AAPL"})
    data = resp.json()
    assert "Insufficient" in data["message"]


async def test_chat_watchlist_add(client):
    resp = await client.post("/api/chat", json={"message": "add PYPL to watchlist"})
    data = resp.json()
    assert data["watchlist_changes"] is not None
    assert data["watchlist_changes"][0]["ticker"] == "PYPL"
    assert data["watchlist_changes"][0]["action"] == "add"


async def test_chat_watchlist_remove(client):
    resp = await client.post("/api/chat", json={"message": "remove NFLX"})
    data = resp.json()
    assert data["watchlist_changes"] is not None
    assert data["watchlist_changes"][0]["ticker"] == "NFLX"
    assert data["watchlist_changes"][0]["action"] == "remove"


async def test_chat_portfolio_query(client):
    resp = await client.post("/api/chat", json={"message": "show my portfolio"})
    data = resp.json()
    assert "portfolio" in data["message"].lower()
    assert data["trades"] is None


async def test_chat_fallback(client):
    resp = await client.post("/api/chat", json={"message": "random nonsense xyz"})
    data = resp.json()
    assert "trade" in data["message"].lower() or "portfolio" in data["message"].lower()


# ---------------------------------------------------------------------------
# With a scripted LLM
# ---------------------------------------------------------------------------


class FakeLLM:
    """Stands in for litellm.acompletion: returns or raises `reply`, records calls."""

    def __init__(self):
        self.reply = {"message": "ok"}
        self.calls = []

    async def __call__(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self.reply, BaseException):
            raise self.reply
        content = self.reply
        if isinstance(content, dict):
            content = json.dumps(content)
        message = {"role": "assistant", "content": content}
        return litellm.ModelResponse(choices=[{"index": 0, "message": message}])


@pytest.fixture
def llm(monkeypatch):
    fake = FakeLLM()
    monkeypatch.setenv("LLM_MOCK", "false")
    monkeypatch.setattr(chat, "acompletion", fake)
    return fake


async def send(client, message="go"):
    resp = await client.post("/api/chat", json={"message": message})
    assert resp.status_code == 200
    return resp.json()


async def history(client):
    resp = await client.get("/api/chat/history")
    assert resp.status_code == 200
    return resp.json()


async def portfolio(client):
    return (await client.get("/api/portfolio")).json()


async def watched(client):
    return [item["ticker"] for item in (await client.get("/api/watchlist")).json()]


async def assert_nothing_done(client):
    state = await portfolio(client)
    assert state["cash_balance"] == 10000.0
    assert state["positions"] == []
    assert len(await watched(client)) == 10


async def test_llm_request_reaches_cerebras_with_a_strict_schema(client, monkeypatch):
    """Through the real LiteLLM, to a local server in place of OpenRouter."""
    requests = []
    content = json.dumps({"message": "Hi", "trades": None, "watchlist_changes": None})

    async def serve(reader, writer):
        head = (await reader.readuntil(b"\r\n\r\n")).decode().lower()
        length = int(head.split("content-length:")[1].split()[0])
        requests.append(json.loads(await reader.readexactly(length)))
        message = {"role": "assistant", "content": content}
        choice = {"index": 0, "finish_reason": "stop", "message": message}
        body = json.dumps(
            {"id": "1", "object": "chat.completion", "created": 1, "model": "m",
             "choices": [choice],
             "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
        )
        writer.write(
            "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n"
            f"Content-Length: {len(body)}\r\n\r\n{body}".encode()
        )
        await writer.drain()
        writer.close()

    async with await asyncio.start_server(serve, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]

        async def local_completion(**kwargs):
            return await litellm.acompletion(
                api_base=f"http://127.0.0.1:{port}", api_key="test", **kwargs
            )

        monkeypatch.setenv("LLM_MOCK", "false")
        monkeypatch.setattr(chat, "acompletion", local_completion)
        assert (await send(client))["message"] == "Hi"

    [sent] = requests
    assert sent["model"] == "openai/gpt-oss-120b"
    assert sent["provider"] == {"only": ["cerebras"], "require_parameters": True}
    assert sent["response_format"]["type"] == "json_schema"
    json_schema = sent["response_format"]["json_schema"]
    assert json_schema["strict"] is True
    schema = json_schema["schema"]
    assert schema["required"] == ["message", "trades", "watchlist_changes"]
    assert schema["additionalProperties"] is False
    trade, change = schema["$defs"]["TradeAction"], schema["$defs"]["WatchlistChange"]
    assert trade["required"] == ["ticker", "side", "quantity"]
    assert trade["additionalProperties"] is False
    assert trade["properties"]["side"]["enum"] == ["buy", "sell"]
    assert change["properties"]["action"]["enum"] == ["add", "remove"]


TRADE = {"ticker": "AAPL", "side": "buy", "quantity": 1}


@pytest.mark.parametrize(
    "content",
    [
        None,
        "",
        "Sure, buying AAPL!",
        '{"message": "Buying", "trades": [{"ticker": "AAPL", "si',
        "null",
        "[]",
        {"trades": [TRADE]},
        {"message": None, "trades": [TRADE]},
        {"message": "Buying", "trades": TRADE},
        {"message": "Buying", "trades": [TRADE, {"ticker": "AAPL", "side": "buy"}]},
        {"message": "Buying", "trades": [TRADE, {**TRADE, "quantity": True}]},
        {"message": "Buying", "trades": [TRADE, {**TRADE, "quantity": float("nan")}]},
        {"message": "Buying", "trades": [TRADE, {**TRADE, "quantity": float("inf")}]},
        {"message": "Buying", "trades": [TRADE], "watchlist_changes": [{"ticker": "X"}]},
    ],
)
async def test_malformed_reply_executes_nothing(client, llm, content):
    llm.reply = content
    data = await send(client)
    assert "garbled reply" in data["message"]
    assert "No trades or watchlist changes were made" in data["message"]
    assert data["trades"] is None and data["watchlist_changes"] is None
    await assert_nothing_done(client)
    assert [m["content"] for m in await history(client)] == ["go", data["message"]]


async def test_reply_without_choices(client, llm, monkeypatch):
    async def empty(**kwargs):
        return litellm.ModelResponse(choices=[])

    monkeypatch.setattr(chat, "acompletion", empty)
    assert "garbled reply" in (await send(client))["message"]


SECRET = "sk-or-v1-secret"


@pytest.mark.parametrize(
    "error, expected",
    [
        (litellm.Timeout(SECRET, "m", "openrouter"), "took too long"),
        (TimeoutError(SECRET), "took too long"),
        (litellm.AuthenticationError(SECRET, "openrouter", "m"), "couldn't reach"),
        (litellm.RateLimitError(SECRET, "openrouter", "m"), "couldn't reach"),
        (litellm.APIConnectionError(SECRET, "openrouter", "m"), "couldn't reach"),
        (ValueError(SECRET), "couldn't reach"),
    ],
)
async def test_provider_errors_are_explained_without_details(
    client, llm, caplog, error, expected
):
    llm.reply = error
    data = await send(client)
    assert expected in data["message"]
    assert "No trades or watchlist changes were made" in data["message"]
    assert SECRET not in json.dumps(data)
    assert SECRET not in caplog.text
    assert type(error).__name__ in caplog.text
    await assert_nothing_done(client)


async def test_slow_llm_times_out(client, llm, monkeypatch):
    async def hang(**kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr(chat, "acompletion", hang)
    monkeypatch.setattr(chat, "LLM_TIMEOUT", 0.01)
    assert "took too long" in (await send(client))["message"]


async def test_context_has_live_values(client, llm):
    trade = {"ticker": "AAPL", "quantity": 20, "side": "buy"}
    await client.post("/api/portfolio/trade", json=trade)
    trade = {"ticker": "TSLA", "quantity": 0.5, "side": "buy"}
    await client.post("/api/portfolio/trade", json=trade)
    price_cache.update("AAPL", 165.0, reference_price=150.0)
    price_cache.remove("TSLA")

    await send(client, "How am I doing?")
    messages = llm.calls[0]["messages"]
    assert messages[-1] == {"role": "user", "content": "How am I doing?"}
    context = messages[1]["content"].splitlines()
    # 6875 cash + 20 * 165 + 0.5 * 250
    assert "Total portfolio value: 10,300.00" in context
    assert "Cash: 6,875.00 (66.7% of portfolio)" in context
    assert "Total unrealized P&L: +300.00 (+9.60%)" in context
    assert (
        "  AAPL: 20 shares, avg cost 150.00, price 165.00, value 3,300.00 "
        "(32.0% of portfolio), unrealized P&L +300.00 (+10.00%)"
    ) in context
    assert (
        "  TSLA: 0.5 shares, avg cost 250.00, no live price, valued at cost, value 125.00 "
        "(1.2% of portfolio), unrealized P&L +0.00 (+0.00%)"
    ) in context
    assert "  AAPL: 165.00 (+10.00% today)" in context
    assert "  TSLA: no live price" in context


async def test_context_when_empty(client, llm):
    for ticker in await watched(client):
        await client.delete(f"/api/watchlist/{ticker}")
    await send(client)
    context = llm.calls[0]["messages"][1]["content"]
    assert "Positions: none" in context
    assert "Watchlist: empty" in context


async def test_llm_gets_recent_history_oldest_first(client, llm):
    for i in range(12):
        llm.reply = {"message": f"answer {i}"}
        await send(client, f"question {i}")
    sent = [m["content"] for m in llm.calls[-1]["messages"][2:]]
    expected = [text for i in range(1, 11) for text in (f"question {i}", f"answer {i}")]
    assert sent == expected + ["question 11"]


# ---------------------------------------------------------------------------
# Action results and history
# ---------------------------------------------------------------------------


async def test_each_action_reports_its_own_outcome(client, llm):
    llm.reply = {
        "message": "On it.",
        "trades": [
            {"ticker": "aapl", "side": "BUY", "quantity": 2},
            {"ticker": "tsla", "side": "sell", "quantity": 5},
            {"ticker": "AAPL", "side": "short", "quantity": 1},
        ],
        "watchlist_changes": [
            {"ticker": "pypl", "action": "add"},
            {"ticker": "AAPL", "action": "add"},
            {"ticker": "not a ticker", "action": "add"},
            {"ticker": "ZZZZ", "action": "remove"},
            {"ticker": "NFLX", "action": "clear"},
            {"ticker": "NFLX", "action": "remove"},
        ],
    }
    data = await send(client)

    bought, sold, shorted = data["trades"]
    assert bought == {
        "ticker": "AAPL", "side": "buy", "quantity": 2.0,
        "status": "executed", "error": None, "price": 150.0,
    }
    assert sold == {
        "ticker": "TSLA", "side": "sell", "quantity": 5.0, "status": "failed",
        "error": "Insufficient shares: want to sell 5 TSLA, hold 0", "price": None,
    }
    assert (shorted["status"], shorted["error"]) == (
        "failed", "Side must be 'buy' or 'sell'",
    )

    changes = data["watchlist_changes"]
    assert changes[0] == {
        "ticker": "PYPL", "action": "add", "status": "executed", "error": None,
    }
    assert [(c["status"], c["error"]) for c in changes[1:]] == [
        ("failed", "AAPL is already on the watchlist"),
        ("failed", "Invalid ticker: 'not a ticker'"),
        ("failed", "ZZZZ is not on the watchlist"),
        ("failed", "Watchlist action must be 'add' or 'remove', not 'clear'"),
        ("executed", None),
    ]

    assert data["message"].startswith("On it.")
    for action in data["trades"] + changes:
        if action["status"] == "failed":
            assert action["error"] in data["message"]

    tickers = await watched(client)
    assert "PYPL" in tickers and "NFLX" not in tickers and len(tickers) == 10

    user, assistant = await history(client)
    assert (user["role"], user["content"], user["actions"]) == ("user", "go", None)
    assert (assistant["role"], assistant["content"]) == ("assistant", data["message"])
    assert assistant["actions"] == {"trades": data["trades"], "watchlist_changes": changes}


async def test_unexpected_errors_do_not_lose_earlier_actions(client, llm, monkeypatch):
    real_trade, real_change = chat.execute_trade, chat._change_watchlist

    async def flaky_trade(db, ticker, side, quantity):
        if ticker == "TSLA":
            raise RuntimeError(SECRET)
        return await real_trade(db, ticker, side, quantity)

    async def flaky_change(db, ticker, action):
        error = await real_change(db, ticker, action)
        if ticker == "SNAP":
            await db.execute("DELETE FROM watchlist")  # leaves a transaction open
            raise RuntimeError(SECRET)
        return error

    monkeypatch.setattr(chat, "execute_trade", flaky_trade)
    monkeypatch.setattr(chat, "_change_watchlist", flaky_change)
    llm.reply = {
        "message": "ok",
        "trades": [TRADE, {**TRADE, "ticker": "TSLA"}],
        "watchlist_changes": [{"ticker": "SNAP", "action": "add"}],
    }
    data = await send(client)
    assert [t["status"] for t in data["trades"]] == ["executed", "failed"]
    assert data["watchlist_changes"][0]["status"] == "failed"
    assert SECRET not in json.dumps(data)
    assert len(await watched(client)) == 11  # the uncommitted delete was rolled back
    assert len(await history(client)) == 2


async def test_sync_failure_does_not_fail_a_saved_change(client, llm, monkeypatch):
    async def broken():
        raise RuntimeError("database is locked")

    monkeypatch.setattr(chat, "sync_tickers", broken)
    llm.reply = {"message": "ok", "watchlist_changes": [{"ticker": "PYPL", "action": "add"}]}
    assert (await send(client))["watchlist_changes"][0]["status"] == "executed"


async def test_chat_changes_reach_the_market_data_provider(client, llm, monkeypatch):
    """A ticker added by chat can be bought in the same reply; a removed one is dropped."""
    monkeypatch.delenv("MASSIVE_API_KEY", raising=False)
    async with app.router.lifespan_context(app):
        assert price_cache.get("PYPL") is None
        llm.reply = {
            "message": "ok",
            "trades": [{**TRADE, "ticker": "PYPL"}, {**TRADE, "ticker": "NFLX"}],
            "watchlist_changes": [
                {"ticker": "META", "action": "remove"},
                {"ticker": "NFLX", "action": "remove"},
                {"ticker": "PYPL", "action": "add"},
            ],
        }
        data = await send(client)
        assert [t["status"] for t in data["trades"]] == ["executed", "executed"]
        assert {c["status"] for c in data["watchlist_changes"]} == {"executed"}
        assert price_cache.get("PYPL") is not None
        assert price_cache.get("NFLX") is not None  # still held
        assert price_cache.get("META") is None


async def test_history_is_empty_at_first(client):
    assert await history(client) == []


async def test_history_omits_actions_of_unknown_outcome(client):
    """Before actions had a status, failed ones were stored as if executed."""
    old = json.dumps({"trades": [{"ticker": "TSLA", "side": "sell", "quantity": 10}]})
    db = await get_db()
    try:
        await db.executemany(
            "INSERT INTO chat_messages (id, role, content, actions, created_at) "
            "VALUES (?, 'assistant', 'Selling', ?, '2026-01-01')",
            [("1", old), ("2", "not json")],
        )
        await db.commit()
    finally:
        await db.close()
    assert [m["actions"] for m in await history(client)] == [None, None]


# ---------------------------------------------------------------------------
# Mock mode
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "message, trades, changes",
    [
        ("buy 5 AAPL", [("AAPL", "buy", 5)], []),
        ("Buy 2.5 shares of tsla please", [("TSLA", "buy", 2.5)], []),
        ("sell TSLA 3.", [("TSLA", "sell", 3)], []),
        ("Hi, buy 1,000 V", [("V", "buy", 1000)], []),
        ("buy .5 BRK.B", [("BRK.B", "buy", 0.5)], []),
        ("buy -5 AAPL", [("AAPL", "buy", -5)], []),
        ("BUY 5 SHARES OF PYPL", [("PYPL", "buy", 5)], []),
        ("I want to buy some NVDA", [("NVDA", "buy", 10)], []),
        ("Can you buy 5 AAPL?", [("AAPL", "buy", 5)], []),
        ("buy 5 AAPL and sell 3 TSLA", [("AAPL", "buy", 5), ("TSLA", "sell", 3)], []),
        ("remove NFLX from watchlist", [], [("NFLX", "remove")]),
        ("Remove nflx from my watchlist.", [], [("NFLX", "remove")]),
        ("add SNAP to my watchlist", [], [("SNAP", "add")]),
        ("watch PYPL", [], [("PYPL", "add")]),
        ("add PYPL and buy 2 PYPL", [("PYPL", "buy", 2)], [("PYPL", "add")]),
        # No action was asked for, or it is not clear which
        ("What stocks should I buy?", [], []),
        ("Should I sell AAPL?", [], []),
        ("Is it time to buy AAPL?", [], []),
        ("What\u2019s better to buy, AAPL or TSLA", [], []),
        ("don't buy AAPL", [], []),
        ("don\u2019t sell AAPL", [], []),
        ("buy some stocks", [], []),
        ("remove", [], []),
        ("show my watchlist", [], []),
        ("what about the buyback at AAPL", [], []),
        ("which address is this", [], []),
        ("", [], []),
    ],
)
def test_mock_actions(message, trades, changes):
    reply = chat._mock_response(message)
    assert reply == chat._mock_response(message)
    assert reply.message
    assert [(t.ticker, t.side, t.quantity) for t in reply.trades or []] == trades
    assert [(c.ticker, c.action) for c in reply.watchlist_changes or []] == changes


def test_mock_greeting_matches_whole_words():
    assert chat._mock_response("hey there").message.startswith("Hello!")
    assert not chat._mock_response("something about this").message.startswith("Hello!")


async def test_mock_failed_sell_is_marked_failed(client):
    data = await send(client, "sell 5 TSLA")
    assert data["trades"][0]["status"] == "failed"
    assert data["trades"][0]["error"] in data["message"]
