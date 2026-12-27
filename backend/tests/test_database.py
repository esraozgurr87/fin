"""Tests for database initialization and schema."""

import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
import aiosqlite

import app.database as database
from app.database import DEFAULT_TICKERS, get_db, init_db

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.asyncio
async def test_schema_creates_all_tables(db):
    conn = await get_db()
    try:
        cursor = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
        tables = [row[0] for row in await cursor.fetchall()]
        expected = [
            "chat_messages",
            "portfolio_snapshots",
            "positions",
            "trades",
            "users_profile",
            "watchlist",
        ]
        assert tables == expected
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_seed_creates_default_user(db):
    conn = await get_db()
    try:
        cursor = await conn.execute("SELECT id, cash_balance FROM users_profile")
        row = await cursor.fetchone()
        assert row is not None
        assert row[0] == "default"
        assert row[1] == 10000.0
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_seed_creates_default_watchlist(db):
    conn = await get_db()
    try:
        cursor = await conn.execute(
            "SELECT ticker FROM watchlist WHERE user_id='default' ORDER BY ticker"
        )
        tickers = [row[0] for row in await cursor.fetchall()]
        assert tickers == sorted(DEFAULT_TICKERS)
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_init_db_is_idempotent(db):
    """Running init_db twice should not duplicate seed data."""
    await init_db()
    conn = await get_db()
    try:
        cursor = await conn.execute("SELECT COUNT(*) FROM users_profile")
        row = await cursor.fetchone()
        assert row[0] == 1

        cursor = await conn.execute("SELECT COUNT(*) FROM watchlist")
        row = await cursor.fetchone()
        assert row[0] == len(DEFAULT_TICKERS)
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_wal_mode_enabled(db):
    conn = await get_db()
    try:
        cursor = await conn.execute("PRAGMA journal_mode")
        row = await cursor.fetchone()
        assert row[0] == "wal"
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_positions_table_unique_constraint(db):
    conn = await get_db()
    try:
        await conn.execute(
            "INSERT INTO positions (id, user_id, ticker, quantity, avg_cost, updated_at) "
            "VALUES ('p1', 'default', 'AAPL', 10, 150.0, '2026-01-01T00:00:00Z')"
        )
        await conn.commit()
        with pytest.raises(aiosqlite.IntegrityError):
            await conn.execute(
                "INSERT INTO positions (id, user_id, ticker, quantity, avg_cost, updated_at) "
                "VALUES ('p2', 'default', 'AAPL', 5, 155.0, '2026-01-01T00:00:00Z')"
            )
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_trades_table_accepts_buy_and_sell(db):
    conn = await get_db()
    try:
        await conn.execute(
            "INSERT INTO trades (id, user_id, ticker, side, quantity, price, executed_at) "
            "VALUES ('t1', 'default', 'AAPL', 'buy', 10, 150.0, '2026-01-01T00:00:00Z')"
        )
        await conn.execute(
            "INSERT INTO trades (id, user_id, ticker, side, quantity, price, executed_at) "
            "VALUES ('t2', 'default', 'AAPL', 'sell', 5, 160.0, '2026-01-01T00:00:00Z')"
        )
        await conn.commit()

        cursor = await conn.execute("SELECT COUNT(*) FROM trades")
        row = await cursor.fetchone()
        assert row[0] == 2
    finally:
        await conn.close()


# --- Location and environment -------------------------------------------------


@pytest.fixture
def project(tmp_path):
    """A copy of the database module in its own project root.

    Import-time behaviour is checked in a subprocess against this copy, so the real
    .env and db/ are never touched.
    """
    root = tmp_path / "project"
    (root / "backend" / "app").mkdir(parents=True)
    for name in ("__init__.py", "database.py"):
        shutil.copy(REPO_ROOT / "backend" / "app" / name, root / "backend" / "app" / name)
    shutil.copytree(REPO_ROOT / "backend" / "db", root / "backend" / "db")
    return root.resolve()


def run_in_project(project, code, cwd=None, **env):
    """Run code against the project copy and return its stdout."""
    base = {
        k: v
        for k, v in os.environ.items()
        if k not in ("DB_PATH", "MASSIVE_API_KEY", "LLM_MOCK", "OPENROUTER_API_KEY")
    }
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=cwd or project,
        env={**base, "PYTHONPATH": str(project / "backend"), **env},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


PRINT_DB_PATH = "from app.database import DB_PATH; print(DB_PATH)"


@pytest.mark.parametrize("cwd", [".", "backend", ".."])
def test_default_db_path_is_project_root_regardless_of_cwd(project, cwd):
    out = run_in_project(project, PRINT_DB_PATH, cwd=project / cwd)
    assert out == str(project / "db" / "finally.db")


def test_init_creates_missing_db_directory_at_default_path(project):
    run_in_project(
        project,
        "import asyncio; from app.database import init_db; asyncio.run(init_db())",
        cwd=project / "backend",
    )
    assert (project / "db" / "finally.db").is_file()
    assert not (project / "backend" / "db" / "finally.db").exists()


def test_db_path_env_override(project):
    assert run_in_project(project, PRINT_DB_PATH, DB_PATH="/tmp/other.db") == "/tmp/other.db"


def test_empty_db_path_env_uses_default(project):
    out = run_in_project(project, PRINT_DB_PATH, DB_PATH="")
    assert out == str(project / "db" / "finally.db")


def test_dotenv_is_loaded_from_project_root(project):
    (project / ".env").write_text("DB_PATH=/tmp/from-dotenv.db\nLLM_MOCK=true\n")
    out = run_in_project(
        project,
        PRINT_DB_PATH + "; import os; print(os.environ['LLM_MOCK'])",
        cwd=project / "backend",
    )
    assert out.splitlines() == ["/tmp/from-dotenv.db", "true"]


def test_dotenv_does_not_override_existing_variables(project):
    """Including variables deliberately set to empty."""
    (project / ".env").write_text("LLM_MOCK=true\nMASSIVE_API_KEY=from-dotenv\n")
    out = run_in_project(
        project,
        "import app.database, os; "
        "print([os.environ['LLM_MOCK'], os.environ['MASSIVE_API_KEY']])",
        LLM_MOCK="false",
        MASSIVE_API_KEY="",
    )
    assert out == "['false', '']"


# --- Lazy initialization ------------------------------------------------------


@pytest.fixture
def db_file(tmp_path, monkeypatch):
    """Point the app at a database file that does not exist yet."""
    path = tmp_path / "nested" / "finally.db"
    monkeypatch.setattr(database, "DB_PATH", str(path))
    return path


def query(path, sql):
    conn = sqlite3.connect(path)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def execute(path, script):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.executescript(script)
        conn.commit()
    finally:
        conn.close()


def watchlist(path):
    return {row[0] for row in query(path, "SELECT ticker FROM watchlist")}


async def test_init_absent_file(db_file):
    await init_db()
    assert query(db_file, "SELECT id, cash_balance FROM users_profile") == [("default", 10000.0)]
    assert watchlist(db_file) == set(DEFAULT_TICKERS)


async def test_init_empty_file(db_file):
    db_file.parent.mkdir()
    db_file.touch()
    await init_db()
    assert query(db_file, "SELECT cash_balance FROM users_profile") == [(10000.0,)]
    assert watchlist(db_file) == set(DEFAULT_TICKERS)


async def test_init_tables_present_but_never_seeded(db_file):
    execute(db_file, database.SCHEMA_SQL)
    await init_db()
    assert query(db_file, "SELECT cash_balance FROM users_profile") == [(10000.0,)]
    assert watchlist(db_file) == set(DEFAULT_TICKERS)


async def test_init_restores_missing_watchlist_table_and_keeps_profile(db_file):
    await init_db()
    execute(db_file, "UPDATE users_profile SET cash_balance = 42; DROP TABLE watchlist;")
    await init_db()
    assert query(db_file, "SELECT cash_balance FROM users_profile") == [(42.0,)]
    assert watchlist(db_file) == set(DEFAULT_TICKERS)


async def test_init_restores_missing_profile_and_keeps_watchlist(db_file):
    await init_db()
    execute(
        db_file,
        "DROP TABLE users_profile; DROP TABLE trades; "
        "DELETE FROM watchlist WHERE ticker != 'AAPL';",
    )
    await init_db()
    assert query(db_file, "SELECT cash_balance FROM users_profile") == [(10000.0,)]
    assert query(db_file, "SELECT * FROM trades") == []
    assert watchlist(db_file) == {"AAPL"}


@pytest.mark.parametrize(
    "delete, expected",
    [
        ("DELETE FROM watchlist WHERE ticker = 'TSLA'", set(DEFAULT_TICKERS) - {"TSLA"}),
        ("DELETE FROM watchlist", set()),
    ],
)
async def test_init_does_not_restore_removed_tickers(db_file, delete, expected):
    await init_db()
    execute(db_file, delete)
    await init_db()
    assert watchlist(db_file) == expected


async def test_interrupted_seed_leaves_nothing_behind(db_file, monkeypatch):
    """A failed first run rolls back fully, so the next start seeds normally."""
    with monkeypatch.context() as m:
        m.setattr(database, "DEFAULT_TICKERS", ["AAPL", "AAPL"])  # violates UNIQUE
        with pytest.raises(aiosqlite.IntegrityError):
            await init_db()
    assert query(db_file, "SELECT name FROM sqlite_master") == []

    await init_db()
    assert watchlist(db_file) == set(DEFAULT_TICKERS)


# --- Ignore rules -------------------------------------------------------------


@pytest.mark.skipif(
    shutil.which("git") is None or not (REPO_ROOT / ".git").exists(),
    reason="needs a git checkout",
)
@pytest.mark.parametrize(
    "path, ignored",
    [
        ("backend/db/schema.sql", False),
        ("backend/db/seed.json", False),
        ("db/.gitkeep", False),
        ("db/finally.db", True),
        ("db/finally.db-wal", True),
        ("backend/db/finally.db", True),
    ],
)
def test_gitignore_tracks_sources_not_runtime_files(path, ignored):
    result = subprocess.run(
        ["git", "check-ignore", "--no-index", "-q", path], cwd=REPO_ROOT
    )
    assert (result.returncode == 0) is ignored
