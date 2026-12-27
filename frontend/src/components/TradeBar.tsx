"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { formatQuantity } from "@/lib/format";

const STATUS_MS = 3_000;

interface TradeBarProps {
  onTradeExecuted: () => void;
}

export default function TradeBar({ onTradeExecuted }: TradeBarProps) {
  const [ticker, setTicker] = useState("");
  const [quantity, setQuantity] = useState("");
  const [status, setStatus] = useState<string | null>(null);

  // Each status gets its full time on screen, whatever was shown before it
  useEffect(() => {
    if (status === null) return;
    const timer = setTimeout(() => setStatus(null), STATUS_MS);
    return () => clearTimeout(timer);
  }, [status]);

  async function executeTrade(side: "buy" | "sell") {
    const qty = Number(quantity);
    if (!ticker.trim() || !Number.isFinite(qty) || qty <= 0) return;

    try {
      const result = await api.trade({
        ticker: ticker.trim().toUpperCase(),
        quantity: qty,
        side,
      });
      setStatus(`${result.side.toUpperCase()} ${formatQuantity(result.quantity)} ${result.ticker} @ $${result.price.toFixed(2)}`);
      setTicker("");
      setQuantity("");
      onTradeExecuted();
    } catch (err) {
      setStatus(`Error: ${err instanceof Error ? err.message : "Trade failed"}`);
    }
  }

  return (
    <div className="flex h-full items-center gap-3 text-xs">
      <input
        type="text"
        placeholder="Ticker"
        value={ticker}
        onChange={(e) => setTicker(e.target.value)}
        className="w-24 rounded border border-border bg-bg-secondary px-2 py-1 text-text-primary outline-none focus:border-accent-blue"
      />
      <input
        type="number"
        placeholder="Qty"
        value={quantity}
        onChange={(e) => setQuantity(e.target.value)}
        min="0"
        step="any"
        className="w-20 rounded border border-border bg-bg-secondary px-2 py-1 text-text-primary outline-none focus:border-accent-blue"
      />
      <button
        onClick={() => executeTrade("buy")}
        className="rounded bg-green px-3 py-1 font-semibold text-bg-primary hover:brightness-110"
      >
        BUY
      </button>
      <button
        onClick={() => executeTrade("sell")}
        className="rounded bg-red px-3 py-1 font-semibold text-bg-primary hover:brightness-110"
      >
        SELL
      </button>
      {status && (
        <span className="text-text-secondary">{status}</span>
      )}
    </div>
  );
}
