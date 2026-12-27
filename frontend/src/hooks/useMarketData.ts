"use client";

import { useEffect, useState } from "react";
import type { ConnectionStatus } from "@/components/Header";

export interface PriceUpdate {
  ticker: string;
  price: number;
  previous_price: number;
  timestamp: string;
  direction: "up" | "down" | "flat";
  /** Daily change in percent. Absent when the backend does not provide it. */
  change_percent?: number | null;
}

export type PriceMap = Record<string, PriceUpdate>;
export type PriceHistory = Record<string, { price: number; time: string }[]>;

const MAX_HISTORY = 500;
const RETRY_BASE_MS = 1_000;
const RETRY_MAX_MS = 30_000;

export function useMarketData() {
  const [prices, setPrices] = useState<PriceMap>({});
  const [priceHistory, setPriceHistory] = useState<PriceHistory>({});
  // An EventSource starts out CONNECTING, which is shown as "reconnecting"
  const [status, setStatus] = useState<ConnectionStatus>("reconnecting");

  useEffect(() => {
    let es: EventSource;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;
    let failedAttempts = 0;

    const onPrice = (event: MessageEvent) => {
      const data = JSON.parse(event.data) as PriceUpdate | PriceUpdate[];
      const updates = Array.isArray(data) ? data : [data];

      setPrices((prev) => {
        const next = { ...prev };
        for (const u of updates) {
          next[u.ticker] = u;
        }
        return next;
      });

      // Accumulate history. New arrays are created so that consumers re-render.
      setPriceHistory((prev) => {
        const next = { ...prev };
        for (const u of updates) {
          next[u.ticker] = [
            ...(next[u.ticker] ?? []),
            { price: u.price, time: u.timestamp },
          ].slice(-MAX_HISTORY);
        }
        return next;
      });
    };

    const connect = () => {
      const source = new EventSource("/api/stream/prices");
      es = source;

      source.onopen = () => {
        failedAttempts = 0;
        setStatus("connected");
      };

      source.addEventListener("price", onPrice as EventListener);

      source.onerror = () => {
        if (source.readyState !== EventSource.CLOSED) {
          // The browser is already retrying by itself
          setStatus("reconnecting");
          return;
        }

        // The browser has given up, so retry with exponential backoff
        setStatus("disconnected");
        const delay = Math.min(RETRY_BASE_MS * 2 ** failedAttempts, RETRY_MAX_MS);
        failedAttempts += 1;
        clearTimeout(retryTimer);
        retryTimer = setTimeout(() => {
          setStatus("reconnecting");
          connect();
        }, delay);
      };
    };

    connect();
    return () => {
      clearTimeout(retryTimer);
      es.close();
    };
  }, []);

  return { prices, connectionStatus: status, priceHistory };
}
