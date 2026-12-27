const BASE = "/api";

/** Text for a failed response: the "detail" that FastAPI sends, if there is one. */
async function errorMessage(res: Response): Promise<string> {
  const body = await res.json().catch(() => null);
  const detail: unknown = body?.detail;
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    // Validation errors: [{ loc: ["body", "quantity"], msg: "..." }]
    return detail
      .map(({ loc, msg }: { loc?: unknown[]; msg: string }) => {
        const field = loc?.[loc.length - 1];
        return typeof field === "string" ? `${field}: ${msg}` : msg;
      })
      .join("; ");
  }
  return `Request failed (HTTP ${res.status})`;
}

export async function apiFetch<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    throw new Error(await errorMessage(res));
  }
  return res.json();
}

export const api = {
  getPortfolio: () => apiFetch<PortfolioResponse>("/portfolio"),
  trade: (body: TradeRequest) =>
    apiFetch<TradeResponse>("/portfolio/trade", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getPortfolioHistory: () => apiFetch<SnapshotResponse[]>("/portfolio/history"),
  getWatchlist: () => apiFetch<WatchlistItem[]>("/watchlist"),
  addTicker: (ticker: string) =>
    apiFetch<WatchlistItem>("/watchlist", {
      method: "POST",
      body: JSON.stringify({ ticker }),
    }),
  removeTicker: (ticker: string) =>
    apiFetch<void>(`/watchlist/${ticker}`, { method: "DELETE" }),
  chat: (message: string) =>
    apiFetch<ChatResponse>("/chat", {
      method: "POST",
      body: JSON.stringify({ message }),
    }),
  getChatHistory: () => apiFetch<ChatHistoryItem[]>("/chat/history"),
};

/* Types matching backend API responses */

export interface PortfolioResponse {
  cash_balance: number;
  total_value: number;
  positions: Position[];
}

export interface Position {
  ticker: string;
  quantity: number;
  avg_cost: number;
  current_price: number;
  unrealized_pnl: number;
  pnl_percent: number;
}

export interface TradeRequest {
  ticker: string;
  quantity: number;
  side: "buy" | "sell";
}

export interface TradeResponse {
  id: string;
  ticker: string;
  side: string;
  quantity: number;
  price: number;
  executed_at: string;
}

export interface WatchlistItem {
  ticker: string;
  price?: number;
  previous_price?: number;
  change_percent?: number;
}

export interface SnapshotResponse {
  total_value: number;
  recorded_at: string;
}

interface ActionResult {
  status: "executed" | "failed";
  /** Why the action failed. */
  error?: string | null;
}

export interface TradeResult extends ActionResult {
  ticker: string;
  side: string;
  quantity: number;
  /** Fill price. Null if the trade failed. */
  price?: number | null;
}

export interface WatchlistResult extends ActionResult {
  ticker: string;
  action: string;
}

export interface ChatActions {
  trades?: TradeResult[] | null;
  watchlist_changes?: WatchlistResult[] | null;
}

export interface ChatResponse extends ChatActions {
  message: string;
}

export interface ChatHistoryItem {
  id: string;
  role: "user" | "assistant";
  content: string;
  actions: ChatActions | null;
  created_at: string;
}
