# FinAlly plan

[SPEC.md](../SPEC.md) is the specification and the source of truth for behaviour.
This file only records the API as implemented. If you change a route or a response,
update this file in the same change.

## API contract

Everything is on one origin under `/api`. Bodies are JSON. Tickers are trimmed and
uppercased on input. Timestamps are ISO 8601 in UTC. Errors are
`{"detail": "..."}`; a body of the wrong shape gives 422 with a list of
`{type, loc, msg}` in `detail`, which does not repeat the rejected input.

| Method and path | Request | Success (200) | Errors |
|---|---|---|---|
| GET `/api/health` | | `{"status": "ok"}` | |
| GET `/api/stream/prices` | | SSE stream, see below | |
| GET `/api/watchlist` | | `WatchlistItem[]`, oldest first | |
| POST `/api/watchlist` | `{ticker}` | `WatchlistItem` | 400 invalid ticker, 409 already present |
| DELETE `/api/watchlist/{ticker}` | | `{"ok": true}` | 404 not in watchlist |
| GET `/api/portfolio` | | `Portfolio` | |
| POST `/api/portfolio/trade` | `{ticker, quantity, side}` | `Trade` | 400 bad side, quantity not positive and finite, no price, not enough cash or shares |
| GET `/api/portfolio/history` | | `{total_value, recorded_at}[]`, oldest first | |
| POST `/api/chat` | `{message}` | `ChatReply` | |

```ts
WatchlistItem = { ticker: string, price: number | null, previous_price: number | null,
                  change_percent: number | null }   // null until a price is known
Portfolio     = { cash_balance: number, total_value: number, unrealized_pnl: number,
                  positions: Position[] }
Position      = { ticker: string, quantity: number, avg_cost: number,
                  current_price: number, unrealized_pnl: number, pnl_percent: number }
Trade         = { id: string, ticker: string, side: "buy" | "sell", quantity: number,
                  price: number, executed_at: string }
ChatReply     = { message: string,
                  trades: { ticker, side, quantity }[] | null,
                  watchlist_changes: { ticker, action: "add" | "remove" }[] | null }
```

`GET /api/stream/prices` sends one `price` event per ticker about every 500 ms, each
with one JSON object, for every ticker that is watched or held. Listen with `addEventListener("price", ...)`, not `onmessage`.

```
event: price
data: {"ticker":"AAPL","price":189.98,"previous_price":189.97,"timestamp":"...","direction":"up","change_percent":-0.01}
```

`direction` is `up`, `down` or `flat` against `previous_price`, the last tick.
`change_percent`, here and in `WatchlistItem`, is the daily change: against the session
open (simulator) or the previous close (Massive).

## Agreed changes, not yet implemented here

Move this into the contract above when it lands.

- fin-52v.4: each chat trade and watchlist change gains `status` (`executed` or
  `failed`) and `error`, and executed trades gain `price`; new
  `GET /api/chat/history`. Today, actions that failed are still listed, and the
  failure appears only in `message`.
