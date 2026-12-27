# FinAlly

An AI trading workstation: live prices, a simulated $10,000 portfolio, and a chat
assistant that can trade for you. One Docker container serves a Next.js static
frontend and a FastAPI backend on port 8000, with data in SQLite.

- [SPEC.md](SPEC.md): the full specification
- [planning/PLAN.md](planning/PLAN.md): the current API contract

## Quick start

You need Docker, running.

macOS or Linux:

```bash
scripts/start_mac.sh     # add --build after changing the code
scripts/stop_mac.sh
```

Windows PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start_windows.ps1     # add -Build after changing the code
powershell -ExecutionPolicy Bypass -File scripts\stop_windows.ps1
```

The first start builds the image, which takes a few minutes. The script waits until
the app is healthy, then opens http://localhost:8000.

If there is no `.env`, the start script creates one from `.env.example`. Everything
except the AI chat works without changes. For chat, set `OPENROUTER_API_KEY` in
`.env` and run the start script again.

All scripts are safe to run repeatedly. Stopping keeps your data, which lives in the
`finally-data` Docker volume. To delete it and start afresh, stop the app and run
`docker volume rm finally-data`.

`docker compose up --build` also works once `.env` exists, and uses the same volume.
Use either the scripts or compose, not both at once.

## Environment variables

Set these in `.env`, without quotes around the values.

| Variable | Default | Purpose |
|---|---|---|
| `OPENROUTER_API_KEY` | none | Needed for AI chat, unless `LLM_MOCK=true` |
| `MASSIVE_API_KEY` | empty | Real market data from Massive (Polygon.io). Empty means the built-in simulator |
| `MASSIVE_POLL_INTERVAL` | `15` | Seconds between Massive polls |
| `LLM_MOCK` | `false` | `true` gives fixed chat replies without calling an LLM |
| `DB_PATH` | `db/finally.db` | Database file. Leave unset in Docker, or data will miss the volume |

To run a second copy, set these in your shell (not in `.env`) for both start and
stop: `FINALLY_CONTAINER`, `FINALLY_IMAGE`, `FINALLY_VOLUME` and `FINALLY_PORT`.

## Development

You need [uv](https://docs.astral.sh/uv/) and Node.js 20 or later. Run each half in
its own terminal:

```bash
cd backend
uv run uvicorn app.main:app --reload --port 8000    # reads .env from the repo root
```

```bash
cd frontend
npm ci
npm run dev    # http://localhost:3000, forwards /api to port 8000
```

## Testing

```bash
cd backend && uv run pytest
cd frontend && npm ci && npm test && npm run lint && npm run build
scripts/test_scripts.sh           # start/stop scripts, against real Docker
scripts/test_scripts.sh --pwsh    # the same for the PowerShell scripts, needs pwsh
```

The script tests use their own container, image, volume and port (18080, or
`TEST_PORT`), so they do not touch a running FinAlly or your `.env`.

Playwright end-to-end tests are in `test/`.
