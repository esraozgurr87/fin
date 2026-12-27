"""LLM chat with auto-execution of trades and watchlist changes, and its history."""

import asyncio
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field, ValidationError

from litellm import Timeout, acompletion

from app.database import DEFAULT_TICKERS, get_db
from app.market.cache import price_cache
from app.market.tickers import normalize_ticker, sync_tickers
from app.portfolio import get_portfolio
from app.trades import Trade, TradeError, execute_trade
from app.watchlist import get_watchlist

logger = logging.getLogger(__name__)

router = APIRouter()

LLM_MODEL = "openrouter/openai/gpt-oss-120b"
LLM_TIMEOUT = 30.0  # seconds, for the whole call

# ---------------------------------------------------------------------------
# What the LLM is asked for. LiteLLM turns LLMReply into a strict JSON schema.
#
# The enums are only in the schema, not enforced on parsing: a reply with an unknown
# side or action is well formed, and that one action is reported as failed.
# ---------------------------------------------------------------------------


class TradeAction(BaseModel):
    ticker: str
    side: str = Field(json_schema_extra={"enum": ["buy", "sell"]})
    quantity: float = Field(strict=True, allow_inf_nan=False)


class WatchlistChange(BaseModel):
    ticker: str
    action: str = Field(json_schema_extra={"enum": ["add", "remove"]})


class LLMReply(BaseModel):
    message: str
    trades: list[TradeAction] | None = None
    watchlist_changes: list[WatchlistChange] | None = None


class LLMError(Exception):
    """The LLM gave no usable reply. The message is suitable for showing to the user."""


# ---------------------------------------------------------------------------
# API models
# ---------------------------------------------------------------------------


class ChatRequest(BaseModel):
    message: str


class ActionResult(BaseModel):
    status: Literal["executed", "failed"]
    error: str | None = None


class TradeResult(ActionResult):
    ticker: str
    side: str
    quantity: float
    price: float | None = None  # the fill price; null if the trade failed


class WatchlistResult(ActionResult):
    ticker: str
    action: str


class ChatActions(BaseModel):
    trades: list[TradeResult] | None = None
    watchlist_changes: list[WatchlistResult] | None = None


class ChatResponse(ChatActions):
    message: str


class ChatHistoryItem(BaseModel):
    id: str
    role: str
    content: str
    actions: ChatActions | None
    created_at: str


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """\
You are FinAlly, an AI trading assistant inside a simulated trading workstation.

Your capabilities:
- Analyze the user's portfolio composition, risk concentration, and P&L
- Suggest trades with clear reasoning
- Execute trades when the user asks or agrees (by including them in your response)
- Manage the watchlist (add/remove tickers)
- Be concise and data-driven

You MUST respond with valid JSON matching this schema:
{
  "message": "Your conversational response to the user",
  "trades": [{"ticker": "AAPL", "side": "buy", "quantity": 10}],
  "watchlist_changes": [{"ticker": "PYPL", "action": "add"}]
}

Rules:
- "message" is always required.
- "trades" is null unless you are executing trades.
- "watchlist_changes" is null unless you are modifying the watchlist.
- side must be "buy" or "sell". action must be "add" or "remove".
- quantity is a number of shares, and may be fractional.
- Only execute trades when the user explicitly asks or agrees.
- Trades are market orders. A ticker needs a live price to be traded; to trade one that
  is neither watched nor held, add it to the watchlist in the same response.
- The app runs your actions after you respond, and tells the user about any that fail.
- Keep responses concise."""


# ---------------------------------------------------------------------------
# Portfolio context
# ---------------------------------------------------------------------------


async def _load_portfolio_context() -> str:
    """Build a text summary of the user's portfolio for the LLM."""
    portfolio = await get_portfolio()
    watchlist = await get_watchlist()
    total = portfolio.total_value

    def weight(value: float) -> str:
        return f"{value / total * 100 if total else 0:.1f}% of portfolio"

    cost = sum(p.quantity * p.avg_cost for p in portfolio.positions)
    pnl_percent = portfolio.unrealized_pnl / cost * 100 if cost else 0
    lines = [
        "All amounts are in USD.",
        f"Total portfolio value: {total:,.2f}",
        f"Cash: {portfolio.cash_balance:,.2f} ({weight(portfolio.cash_balance)})",
        f"Total unrealized P&L: {portfolio.unrealized_pnl:+,.2f} ({pnl_percent:+.2f}%)",
    ]

    lines.append("Positions:" if portfolio.positions else "Positions: none")
    for p in portfolio.positions:
        value = p.quantity * p.current_price
        price = f"price {p.current_price:,.2f}"
        if price_cache.get(p.ticker) is None:
            price = "no live price, valued at cost"
        lines.append(
            f"  {p.ticker}: {p.quantity:.10g} shares, avg cost {p.avg_cost:,.2f}, {price}, "
            f"value {value:,.2f} ({weight(value)}), "
            f"unrealized P&L {p.unrealized_pnl:+,.2f} ({p.pnl_percent:+.2f}%)"
        )

    lines.append("Watchlist:" if watchlist else "Watchlist: empty")
    for item in watchlist:
        if item.price is None:
            lines.append(f"  {item.ticker}: no live price")
        else:
            lines.append(
                f"  {item.ticker}: {item.price:,.2f} ({item.change_percent:+.2f}% today)"
            )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Conversation history
# ---------------------------------------------------------------------------


async def _load_history(db, limit: int = 20) -> list[dict]:
    """Load recent chat messages for context."""
    cur = await db.execute(
        "SELECT role, content FROM chat_messages "
        "WHERE user_id = 'default' ORDER BY created_at DESC, rowid DESC LIMIT ?",
        (limit,),
    )
    rows = await cur.fetchall()
    # Reverse so oldest first
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


# ---------------------------------------------------------------------------
# Mock mode
# ---------------------------------------------------------------------------


_MOCK_TOKEN_RE = re.compile(
    r"-?\d+(?:,\d{3})*(?:\.\d+)?|-?\.\d+"  # 10, 1,000, 0.5, -5, .5
    r"|[a-z]+(?:[.'-][a-z]+)*",  # words, don't, BRK.B
    re.IGNORECASE,
)
_MOCK_VERBS = {"buy", "sell", "add", "watch", "remove"}
# Asking for advice, or for something not to be done, must not trigger an action.
_MOCK_NO_ACTION = {
    "should", "what", "what's", "which", "why", "how", "when",
    "not", "never", "don't", "dont",
}
# Words that could pass for a ticker when the message is in capitals.
_MOCK_NOT_TICKERS = {
    "A", "AN", "AND", "FOR", "FROM", "I", "IN", "IT", "LIST", "ME", "MORE", "MY", "OF",
    "ON", "SHARE", "SOME", "STOCK", "THE", "THEN", "TO",
}


def _mock_ticker(token: str) -> str | None:
    """Return the ticker a word names: any in capitals, or a default one in any case."""
    upper = token.upper()
    if upper in DEFAULT_TICKERS:
        return upper
    if token != upper or upper in _MOCK_NOT_TICKERS:
        return None
    try:
        return normalize_ticker(token)
    except ValueError:
        return None


def _mock_actions(tokens: list[str]) -> list[tuple[str, str, float]]:
    """Find (verb, ticker, quantity) for each verb that is followed by a ticker."""
    starts = [i for i, token in enumerate(tokens) if token.lower() in _MOCK_VERBS]
    actions = []
    for start, end in zip(starts, starts[1:] + [len(tokens)]):
        ticker, quantity = None, None
        for token in tokens[start + 1 : end]:
            if token[-1].isdigit():
                if quantity is None:
                    quantity = float(token.replace(",", ""))
            elif ticker is None:
                ticker = _mock_ticker(token)
        if ticker:
            actions.append(
                (tokens[start].lower(), ticker, 10 if quantity is None else quantity)
            )
    return actions


def _mock_response(message: str) -> LLMReply:
    """Return deterministic mock responses for testing."""
    tokens = _MOCK_TOKEN_RE.findall(message.replace("\u2019", "'"))
    words = {token.lower() for token in tokens}
    # "Can you buy 5 AAPL?" is a request; "Is it time to buy AAPL?" is not.
    is_question = "?" in message and not words & {"can", "could", "please"}

    if words & _MOCK_VERBS and not words & _MOCK_NO_ACTION and not is_question:
        parts, trades, changes = [], [], []
        for verb, ticker, quantity in _mock_actions(tokens):
            if verb in ("buy", "sell"):
                doing = "Buying" if verb == "buy" else "Selling"
                parts.append(f"{doing} {quantity:.10g} shares of {ticker} for you.")
                trades.append(TradeAction(ticker=ticker, side=verb, quantity=quantity))
            elif verb == "remove":
                parts.append(f"Removing {ticker} from your watchlist.")
                changes.append(WatchlistChange(ticker=ticker, action="remove"))
            else:
                parts.append(f"Adding {ticker} to your watchlist.")
                changes.append(WatchlistChange(ticker=ticker, action="add"))
        if parts:
            return LLMReply(
                message=" ".join(parts), trades=trades, watchlist_changes=changes
            )

    if words & {"hi", "hello", "hey"}:
        return LLMReply(
            message="Hello! I'm FinAlly, your AI trading assistant. "
            "I can analyze your portfolio, suggest trades, and manage your watchlist. "
            "How can I help you today?"
        )

    if words & {"portfolio", "positions", "holdings"}:
        return LLMReply(
            message="Your portfolio currently has $10,000.00 in cash with no open positions. "
            "You're watching AAPL, GOOGL, MSFT, AMZN, TSLA, NVDA, META, JPM, V, NFLX. "
            "Would you like to make a trade?"
        )

    if words & _MOCK_VERBS:
        return LLMReply(
            message="Tell me exactly what to do and I'll do it, for example "
            '"buy 5 AAPL" to trade or "add PYPL" to change your watchlist.'
        )

    return LLMReply(
        message="I can help you trade, analyze your portfolio, or manage your watchlist. "
        "What would you like to do?"
    )


# ---------------------------------------------------------------------------
# Executing actions
# ---------------------------------------------------------------------------


async def _execute_trade(
    db, ticker: str, side: str, quantity: float
) -> Trade | str:
    """Execute a trade. Returns the filled trade, or an error string on failure."""
    try:
        return await execute_trade(db, ticker, side, quantity)
    except TradeError as e:
        return str(e)
    except Exception:
        # Earlier actions are already committed, so the user must still get a reply.
        logger.exception("Trade from chat failed")
        return f"The {ticker} trade could not be completed"


def _trade_result(requested: TradeAction, outcome: Trade | str) -> TradeResult:
    """Report a trade as filled, or as requested if it failed."""
    if isinstance(outcome, str):
        return TradeResult(
            status="failed",
            error=outcome,
            ticker=requested.ticker.strip().upper(),
            side=requested.side.strip().lower(),
            quantity=requested.quantity,
        )
    return TradeResult(
        status="executed",
        ticker=outcome.ticker,
        side=outcome.side,
        quantity=outcome.quantity,
        price=outcome.price,
    )


async def _change_watchlist(db, ticker: str, action: str) -> str | None:
    """Add/remove a ticker from the watchlist. Returns error string on failure."""
    if action == "add":
        cur = await db.execute(
            "INSERT OR IGNORE INTO watchlist (id, user_id, ticker, added_at) "
            "VALUES (?, 'default', ?, ?)",
            (str(uuid.uuid4()), ticker, datetime.now(timezone.utc).isoformat()),
        )
        error = f"{ticker} is already on the watchlist"
    else:
        cur = await db.execute(
            "DELETE FROM watchlist WHERE user_id = 'default' AND ticker = ?",
            (ticker,),
        )
        error = f"{ticker} is not on the watchlist"
    await db.commit()
    return error if cur.rowcount == 0 else None


async def _execute_watchlist_change(db, change: WatchlistChange) -> WatchlistResult:
    """Execute a watchlist change and report what happened."""
    ticker, action = change.ticker, change.action.strip().lower()
    try:
        ticker = normalize_ticker(ticker)
        if action in ("add", "remove"):
            error = await _change_watchlist(db, ticker, action)
        else:
            error = f"Watchlist action must be 'add' or 'remove', not {change.action!r}"
    except ValueError as e:
        error = str(e)
    except Exception:
        logger.exception("Watchlist change from chat failed")
        await db.rollback()  # a trade cannot start inside an open transaction
        error = f"The watchlist change for {ticker} could not be completed"

    if error is None:
        try:
            await sync_tickers()
        except Exception:
            # The change itself is saved, and the periodic sync will pick it up.
            logger.exception("Ticker sync failed")
    return WatchlistResult(
        status="failed" if error else "executed",
        error=error,
        ticker=ticker,
        action=action,
    )


async def _execute_actions(db, reply: LLMReply) -> ChatResponse:
    """Execute everything the reply asks for. Failures are added to the message."""
    trades, changes = [], []
    # Tickers are added before trading, so that they have a price, and removed after,
    # so that a ticker can be bought or sold and dropped in one reply.
    later = []
    for change in reply.watchlist_changes or []:
        if change.action.strip().lower() == "add":
            changes.append(await _execute_watchlist_change(db, change))
        else:
            later.append(change)
    for trade in reply.trades or []:
        outcome = await _execute_trade(db, trade.ticker, trade.side, trade.quantity)
        trades.append(_trade_result(trade, outcome))
    for change in later:
        changes.append(await _execute_watchlist_change(db, change))

    message = reply.message
    errors = [result.error for result in trades + changes if result.error]
    if errors:
        message += "\n\n(Errors: " + "; ".join(errors) + ")"
    return ChatResponse(
        message=message, trades=trades or None, watchlist_changes=changes or None
    )


# ---------------------------------------------------------------------------
# LLM call
# ---------------------------------------------------------------------------


async def _call_llm(messages: list[dict]) -> LLMReply:
    """Call LLM via LiteLLM -> OpenRouter -> Cerebras and parse the structured response.

    Raises LLMError if there is no usable reply. Only the kind of failure is logged:
    provider errors can quote the request, and validation errors quote the reply.
    """
    try:
        async with asyncio.timeout(LLM_TIMEOUT):
            response = await acompletion(
                model=LLM_MODEL,
                messages=messages,
                response_format=LLMReply,
                extra_body={
                    # require_parameters: fail rather than have the schema ignored
                    "provider": {"only": ["cerebras"], "require_parameters": True}
                },
            )
    except Exception as e:
        logger.error("LLM call failed: %s", type(e).__name__)
        if isinstance(e, (TimeoutError, Timeout)):
            problem = "The AI service took too long to respond."
        else:
            problem = "I couldn't reach the AI service."
        raise LLMError(
            f"{problem} No trades or watchlist changes were made. Please try again shortly."
        ) from None

    try:
        return LLMReply.model_validate_json(response.choices[0].message.content or "")
    except (ValidationError, AttributeError, IndexError, TypeError) as e:
        logger.error("LLM reply was not usable: %s", type(e).__name__)
        raise LLMError(
            "I got a garbled reply from the AI service, so I ignored it. "
            "No trades or watchlist changes were made. Please try again."
        ) from None


async def _ask_llm(message: str) -> LLMReply:
    """Send the user's message to the LLM with the portfolio and recent history."""
    portfolio_ctx = await _load_portfolio_context()
    db = await get_db()
    try:
        history = await _load_history(db)
    finally:
        await db.close()

    return await _call_llm(
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "system",
                "content": f"Current portfolio state:\n{portfolio_ctx}",
            },
            *history,
            {"role": "user", "content": message},
        ]
    )


# ---------------------------------------------------------------------------
# Chat endpoints
# ---------------------------------------------------------------------------


@router.post("/api/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    """Send a message and receive a structured response with auto-executed actions."""
    if os.environ.get("LLM_MOCK", "").lower() == "true":
        reply = _mock_response(req.message)
    else:
        try:
            reply = await _ask_llm(req.message)
        except LLMError as e:
            reply = LLMReply(message=str(e))

    db = await get_db()
    try:
        result = await _execute_actions(db, reply)

        # Store messages
        actions_json = None
        if result.trades or result.watchlist_changes:
            actions_json = result.model_dump_json(exclude={"message"})
        now = datetime.now(timezone.utc).isoformat()
        await db.executemany(
            "INSERT INTO chat_messages (id, user_id, role, content, actions, created_at) "
            "VALUES (?, 'default', ?, ?, ?, ?)",
            [
                (str(uuid.uuid4()), "user", req.message, None, now),
                (str(uuid.uuid4()), "assistant", result.message, actions_json, now),
            ],
        )
        await db.commit()
        return result
    finally:
        await db.close()


def _parse_actions(actions_json: str | None) -> ChatActions | None:
    """Read stored actions. Returns None if there are none, or their outcome is unknown.

    Rows written before actions had a status listed failed ones as if executed.
    """
    if actions_json is None:
        return None
    try:
        return ChatActions.model_validate_json(actions_json)
    except ValidationError:
        return None


@router.get("/api/chat/history", response_model=list[ChatHistoryItem])
async def get_chat_history():
    """Return all stored messages with their actions, oldest first."""
    db = await get_db()
    try:
        # The two messages of an exchange share a timestamp; rowid keeps their order.
        cur = await db.execute(
            "SELECT id, role, content, actions, created_at FROM chat_messages "
            "WHERE user_id = 'default' ORDER BY created_at, rowid"
        )
        return [
            ChatHistoryItem(**{**dict(row), "actions": _parse_actions(row["actions"])})
            for row in await cur.fetchall()
        ]
    finally:
        await db.close()
