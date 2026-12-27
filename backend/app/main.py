"""FastAPI application entry point."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.chat import router as chat_router
from app.database import init_db
from app.market.provider import create_provider
from app.market.stream import router as stream_router
from app.market.tickers import load_tracked_tickers, start_ticker_sync, stop_ticker_sync
from app.portfolio import router as portfolio_router
from app.watchlist import router as watchlist_router
from app.snapshots import start_snapshot_recorder, stop_snapshot_recorder


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize database, start market data provider and snapshot recorder."""
    await init_db()
    provider = create_provider(await load_tracked_tickers())
    await provider.start()
    start_ticker_sync(provider)
    start_snapshot_recorder()
    yield
    stop_snapshot_recorder()
    await stop_ticker_sync()
    await provider.stop()


app = FastAPI(title="FinAlly", lifespan=lifespan)
app.include_router(chat_router)

app.include_router(stream_router)
app.include_router(portfolio_router)
app.include_router(watchlist_router)


@app.exception_handler(RequestValidationError)
async def request_validation_error(request: Request, exc: RequestValidationError):
    """Answer 422 like FastAPI does, but without echoing the rejected input.

    The input may hold values that a JSON response cannot carry, such as NaN,
    Infinity or a lone surrogate, and would turn the 422 into a 500.
    """
    errors = [{k: v for k, v in e.items() if k != "input"} for e in exc.errors()]
    return JSONResponse({"detail": jsonable_encoder(errors)}, status_code=422)


@app.get("/api/health")
async def health():
    return JSONResponse({"status": "ok"})


# Serve static files (Next.js export) at root, if the directory exists
static_dir = Path(__file__).parent.parent.parent / "static"
if static_dir.is_dir():
    app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")
