"use client";

import { useState, useEffect, useRef, useCallback } from "react";
import type { PriceUpdate } from "@/hooks/useMarketData";
import { api, type WatchlistItem } from "@/lib/api";
import Sparkline from "./Sparkline";

interface WatchlistProps {
  prices: Record<string, PriceUpdate>;
  priceHistory: Record<string, { price: number }[]>;
  selectedTicker: string | null;
  onSelectTicker: (ticker: string) => void;
  /** Change this value to refetch the watchlist from the server. */
  refreshKey?: number;
}

export default function Watchlist({
  prices,
  priceHistory,
  selectedTicker,
  onSelectTicker,
  refreshKey = 0,
}: WatchlistProps) {
  const [items, setItems] = useState<WatchlistItem[]>([]);
  const [newTicker, setNewTicker] = useState("");

  useEffect(() => {
    let stale = false;
    api.getWatchlist().then((data) => {
      if (!stale) setItems(data);
    }).catch(() => {});
    return () => {
      stale = true;
    };
  }, [refreshKey]);

  // Select the first ticker by default
  const firstTicker = items[0]?.ticker;
  useEffect(() => {
    if (selectedTicker === null && firstTicker) onSelectTicker(firstTicker);
  }, [selectedTicker, firstTicker, onSelectTicker]);

  const addTicker = useCallback(() => {
    const t = newTicker.trim().toUpperCase();
    if (!t || items.some((i) => i.ticker === t)) return;
    setItems((prev) => [...prev, { ticker: t }]);
    setNewTicker("");
    api.addTicker(t).catch(() => {
      setItems((prev) => prev.filter((i) => i.ticker !== t));
    });
  }, [newTicker, items]);

  const removeTicker = useCallback((ticker: string) => {
    setItems((prev) => prev.filter((i) => i.ticker !== ticker));
    api.removeTicker(ticker).catch(() => {
      setItems((prev) => [...prev, { ticker }]);
    });
  }, []);

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* Add ticker input */}
      <div className="mb-2 flex gap-1">
        <input
          type="text"
          value={newTicker}
          onChange={(e) => setNewTicker(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && addTicker()}
          placeholder="Add ticker"
          className="min-w-0 flex-1 rounded border border-border bg-bg-primary px-2 py-1 text-xs text-text-primary placeholder:text-text-secondary focus:border-accent-blue focus:outline-none"
        />
        <button
          onClick={addTicker}
          className="rounded bg-accent-purple px-2 py-1 text-xs font-semibold text-white hover:opacity-80"
        >
          +
        </button>
      </div>

      {/* Ticker rows */}
      <div className="flex-1 overflow-auto">
        <table className="w-full text-xs">
          <thead>
            <tr className="text-left text-text-secondary">
              <th className="pb-1 font-medium">Ticker</th>
              <th className="pb-1 text-right font-medium">Price</th>
              <th className="pb-1 text-right font-medium">Chg%</th>
              <th className="pb-1 font-medium"></th>
              <th className="pb-1 font-medium"></th>
            </tr>
          </thead>
          <tbody>
            {items.map(({ ticker, ...quote }) => (
              <WatchlistRow
                key={ticker}
                ticker={ticker}
                quote={prices[ticker] ?? quote}
                history={priceHistory[ticker] ?? []}
                selected={ticker === selectedTicker}
                onSelect={() => onSelectTicker(ticker)}
                onRemove={() => removeTicker(ticker)}
              />
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

interface WatchlistRowProps {
  ticker: string;
  /** Streamed price, or the watchlist response until the first tick. */
  quote: Partial<Pick<PriceUpdate, "price" | "change_percent">>;
  history: { price: number }[];
  selected: boolean;
  onSelect: () => void;
  onRemove: () => void;
}

function WatchlistRow({
  ticker,
  quote,
  history,
  selected,
  onSelect,
  onRemove,
}: WatchlistRowProps) {
  const rowRef = useRef<HTMLTableRowElement>(null);
  const lastPrice = useRef<number | null>(null);

  const price = quote.price;
  const changePct = quote.change_percent;

  // Flash on every price change, whether or not the direction is the same
  useEffect(() => {
    if (price == null || !rowRef.current) return;
    const previous = lastPrice.current;
    lastPrice.current = price;
    if (previous === null || price === previous) return;

    const el = rowRef.current;
    el.classList.remove("flash-up", "flash-down", "flash-fade");
    // Force reflow
    void el.offsetWidth;
    el.classList.add(price > previous ? "flash-up" : "flash-down");

    const timer = setTimeout(() => {
      el.classList.remove("flash-up", "flash-down");
      el.classList.add("flash-fade");
    }, 50);

    return () => clearTimeout(timer);
  }, [price]);

  return (
    <tr
      ref={rowRef}
      onClick={onSelect}
      className={`cursor-pointer border-b border-border/50 hover:bg-bg-secondary/50 ${
        selected ? "bg-bg-secondary" : ""
      }`}
    >
      <td className="py-1 font-semibold text-accent-yellow">{ticker}</td>
      <td className="py-1 text-right tabular-nums">
        {price != null ? price.toFixed(2) : "--"}
      </td>
      <td
        className={`py-1 text-right tabular-nums ${
          changePct != null && changePct > 0
            ? "text-green"
            : changePct != null && changePct < 0
              ? "text-red"
              : "text-text-secondary"
        }`}
      >
        {changePct != null
          ? `${changePct >= 0 ? "+" : ""}${changePct.toFixed(2)}%`
          : "--"}
      </td>
      <td className="py-1">
        <Sparkline data={history} />
      </td>
      <td className="py-1 text-right">
        <button
          onClick={(e) => {
            e.stopPropagation();
            onRemove();
          }}
          className="text-text-secondary hover:text-red"
          title="Remove"
        >
          x
        </button>
      </td>
    </tr>
  );
}
