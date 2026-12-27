"""SQLite database with lazy initialization."""

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import aiosqlite
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent

# For non-Docker runs. Variables already set in the environment win. This runs at
# import time so that DB_PATH below, and everything read later, can come from .env.
load_dotenv(PROJECT_ROOT / ".env", override=False)

# Absolute by default, so the file does not depend on the working directory. In the
# container this is /app/db/finally.db, which is where the volume is mounted.
DB_PATH = os.environ.get("DB_PATH") or str(PROJECT_ROOT / "db" / "finally.db")

SCHEMA_SQL = (BACKEND_DIR / "db" / "schema.sql").read_text(encoding="utf-8")
_SEED = json.loads((BACKEND_DIR / "db" / "seed.json").read_text(encoding="utf-8"))

DEFAULT_CASH_BALANCE: float = _SEED["cash_balance"]
DEFAULT_TICKERS: list[str] = _SEED["watchlist"]


async def get_db() -> aiosqlite.Connection:
    """Get a database connection."""
    db = await aiosqlite.connect(DB_PATH)
    db.row_factory = aiosqlite.Row
    await db.execute("PRAGMA journal_mode=WAL")
    return db


async def init_db():
    """Create any missing tables and seed defaults if needed.

    Handles a database file that is absent, empty or partial. Existing data is left
    alone; in particular, tickers the user removed are not added back.
    """
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)

    db = await get_db()
    try:
        cursor = await db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'watchlist'"
        )
        had_watchlist_table = await cursor.fetchone() is not None

        # Schema and seed share one transaction: an interrupted first run must not
        # leave an unseeded watchlist that looks like one the user emptied.
        await db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA_SQL)

        now = datetime.now(timezone.utc).isoformat()
        cursor = await db.execute(
            "INSERT OR IGNORE INTO users_profile (id, cash_balance, created_at) "
            "VALUES ('default', ?, ?)",
            (DEFAULT_CASH_BALANCE, now),
        )
        profile_created = cursor.rowcount == 1

        cursor = await db.execute(
            "SELECT 1 FROM watchlist WHERE user_id = 'default' LIMIT 1"
        )
        watchlist_empty = await cursor.fetchone() is None

        # An empty watchlist next to an existing profile is the user's own choice.
        if watchlist_empty and (profile_created or not had_watchlist_table):
            await db.executemany(
                "INSERT INTO watchlist (id, user_id, ticker, added_at) "
                "VALUES (?, 'default', ?, ?)",
                [(str(uuid.uuid4()), ticker, now) for ticker in DEFAULT_TICKERS],
            )
        await db.commit()
    finally:
        await db.close()
