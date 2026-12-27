"use client";

import { useState, useRef, useEffect, useCallback } from "react";
import {
  api,
  type ChatActions,
  type TradeResult,
  type WatchlistResult,
} from "@/lib/api";
import { formatQuantity } from "@/lib/format";

interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  actions?: ChatActions | null;
}

interface ChatPanelProps {
  onDataRefresh?: () => void;
}

export default function ChatPanel({ onDataRefresh }: ChatPanelProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const scrollToBottom = useCallback(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, []);

  // Expanding the panel mounts the list again, scrolled to the top
  useEffect(() => {
    scrollToBottom();
  }, [messages, loading, collapsed, scrollToBottom]);

  useEffect(() => {
    let stale = false;
    api.getChatHistory().then((history) => {
      // Keep anything sent while the history was loading
      if (!stale) setMessages((prev) => [...history, ...prev]);
    }).catch(() => {
      // The chat still works without its history
    });
    return () => {
      stale = true;
    };
  }, []);

  async function handleSend() {
    const text = input.trim();
    if (!text || loading) return;

    setInput("");
    setMessages((prev) => [...prev, { role: "user", content: text }]);
    setLoading(true);

    try {
      const res = await api.chat(text);
      setMessages((prev) => [
        ...prev,
        { role: "assistant", content: res.message, actions: res },
      ]);
      if (res.trades?.length || res.watchlist_changes?.length) {
        onDataRefresh?.();
      }
    } catch (err) {
      const reason = err instanceof Error ? err.message : "failed to get response.";
      setMessages((prev) => [
        ...prev,
        { role: "assistant", content: `Error: ${reason}` },
      ]);
    } finally {
      setLoading(false);
      inputRef.current?.focus();
    }
  }

  if (collapsed) {
    return (
      <button
        onClick={() => setCollapsed(false)}
        className="flex h-full w-8 shrink-0 items-center justify-center border-l border-border bg-bg-panel text-text-secondary transition-colors hover:text-text-primary"
        aria-label="Expand chat"
      >
        <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
          <path d="M10 4L6 8l4 4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
    );
  }

  return (
    <div className="flex h-full w-80 shrink-0 flex-col border-l border-border bg-bg-panel">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-border px-3 py-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-text-secondary">
          AI Chat
        </h2>
        <button
          onClick={() => setCollapsed(true)}
          className="text-text-secondary transition-colors hover:text-text-primary"
          aria-label="Collapse chat"
        >
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
            <path d="M6 4l4 4-4 4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
      </div>

      {/* Messages */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto p-3 space-y-3">
        {messages.length === 0 && !loading && (
          <p className="text-center text-sm text-text-secondary">
            Ask about stocks, trade, or manage your watchlist.
          </p>
        )}

        {messages.map((msg, i) => (
          <MessageBubble key={i} message={msg} />
        ))}

        {loading && <LoadingDots />}
      </div>

      {/* Input */}
      <form
        onSubmit={(e) => { e.preventDefault(); handleSend(); }}
        className="flex gap-2 border-t border-border p-3"
      >
        <input
          ref={inputRef}
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Message..."
          disabled={loading}
          className="min-w-0 flex-1 rounded border border-border bg-bg-primary px-3 py-1.5 text-sm text-text-primary placeholder:text-text-secondary focus:border-accent-blue focus:outline-none disabled:opacity-50"
        />
        <button
          type="submit"
          disabled={loading || !input.trim()}
          className="rounded bg-accent-purple px-3 py-1.5 text-sm font-medium text-white transition-opacity disabled:opacity-40"
        >
          Send
        </button>
      </form>
    </div>
  );
}

function MessageBubble({ message }: { message: ChatMessage }) {
  const isUser = message.role === "user";
  const trades = message.actions?.trades ?? [];
  const watchlistChanges = message.actions?.watchlist_changes ?? [];

  return (
    <div className={isUser ? "flex justify-end" : ""}>
      <div
        className={`max-w-[90%] rounded px-3 py-2 text-sm ${
          isUser
            ? "bg-accent-purple/20 text-text-primary"
            : "bg-bg-secondary text-text-primary"
        }`}
      >
        <p className="whitespace-pre-wrap">{message.content}</p>

        {trades.length > 0 && (
          <div className="mt-2 space-y-1">
            {trades.map((t, i) => (
              <TradeBadge key={i} trade={t} />
            ))}
          </div>
        )}

        {watchlistChanges.length > 0 && (
          <div className="mt-2 space-y-1">
            {watchlistChanges.map((w, i) => (
              <WatchlistBadge key={i} change={w} />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function TradeBadge({ trade }: { trade: TradeResult }) {
  const { status, error, side, ticker } = trade;
  const order = `${formatQuantity(trade.quantity)} ${ticker}`;
  if (status !== "executed") {
    // The side is whatever the AI asked for, which may be why it failed
    return <FailedBadge action={`Trade (${side} ${order})`} error={error} />;
  }
  return side === "buy" ? (
    <ActionBadge text={`Bought ${order}`} variant="green" />
  ) : (
    <ActionBadge text={`Sold ${order}`} variant="red" />
  );
}

function WatchlistBadge({ change }: { change: WatchlistResult }) {
  const { status, error, action, ticker } = change;
  if (status !== "executed") {
    return <FailedBadge action={`Watchlist change (${action} ${ticker})`} error={error} />;
  }
  const text =
    action === "add" ? `Added ${ticker} to watchlist` : `Removed ${ticker} from watchlist`;
  return <ActionBadge text={text} variant="blue" />;
}

function FailedBadge({ action, error }: { action: string; error?: string | null }) {
  return <ActionBadge text={`${action} failed${error ? `: ${error}` : ""}`} variant="yellow" />;
}

function ActionBadge({ text, variant }: { text: string; variant: "green" | "red" | "blue" | "yellow" }) {
  const colors = {
    green: "bg-green/15 text-green border-green/30",
    red: "bg-red/15 text-red border-red/30",
    blue: "bg-accent-blue/15 text-accent-blue border-accent-blue/30",
    yellow: "bg-accent-yellow/15 text-accent-yellow border-accent-yellow/30",
  };

  return (
    <span className={`inline-block rounded border px-2 py-0.5 text-xs font-medium ${colors[variant]}`}>
      {text}
    </span>
  );
}

function LoadingDots() {
  return (
    <div className="flex gap-1 px-3 py-2">
      <span className="h-2 w-2 animate-pulse rounded-full bg-text-secondary" />
      <span className="h-2 w-2 animate-pulse rounded-full bg-text-secondary [animation-delay:150ms]" />
      <span className="h-2 w-2 animate-pulse rounded-full bg-text-secondary [animation-delay:300ms]" />
    </div>
  );
}
