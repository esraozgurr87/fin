import { act, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import ChatPanel from "@/components/ChatPanel";

// Mock the api module
vi.mock("@/lib/api", () => ({
  api: {
    chat: vi.fn(),
    getChatHistory: vi.fn(),
  },
  apiFetch: vi.fn(),
}));

import { api, type ChatHistoryItem } from "@/lib/api";

describe("ChatPanel", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.getChatHistory).mockResolvedValue([]);
  });

  it("renders empty state message", () => {
    render(<ChatPanel />);
    expect(
      screen.getByText("Ask about stocks, trade, or manage your watchlist.")
    ).toBeInTheDocument();
  });

  it("renders input and send button", () => {
    render(<ChatPanel />);
    expect(screen.getByPlaceholderText("Message...")).toBeInTheDocument();
    expect(screen.getByText("Send")).toBeInTheDocument();
  });

  it("send button is disabled when input is empty", () => {
    render(<ChatPanel />);
    const btn = screen.getByText("Send");
    expect(btn).toBeDisabled();
  });

  it("shows user message on send", async () => {
    vi.mocked(api.chat).mockResolvedValue({
      message: "Mock response",
    });

    render(<ChatPanel />);
    const input = screen.getByPlaceholderText("Message...");
    fireEvent.change(input, { target: { value: "Buy AAPL" } });
    fireEvent.click(screen.getByText("Send"));

    expect(screen.getByText("Buy AAPL")).toBeInTheDocument();
  });

  it("shows assistant response after send", async () => {
    vi.mocked(api.chat).mockResolvedValue({
      message: "Bought 10 shares of AAPL",
      trades: [{ ticker: "AAPL", side: "buy", quantity: 10, status: "executed" }],
    });

    render(<ChatPanel />);
    const input = screen.getByPlaceholderText("Message...");
    fireEvent.change(input, { target: { value: "Buy AAPL" } });
    fireEvent.click(screen.getByText("Send"));

    await waitFor(() => {
      expect(screen.getByText("Bought 10 shares of AAPL")).toBeInTheDocument();
    });

    expect(screen.getByText("Bought 10 AAPL")).toBeInTheDocument();
  });

  it("shows the reason when the API fails", async () => {
    vi.mocked(api.chat).mockRejectedValue(new Error("Request failed (HTTP 500)"));

    render(<ChatPanel />);
    const input = screen.getByPlaceholderText("Message...");
    fireEvent.change(input, { target: { value: "test" } });
    fireEvent.click(screen.getByText("Send"));

    await waitFor(() => {
      expect(
        screen.getByText("Error: Request failed (HTTP 500)")
      ).toBeInTheDocument();
    });
  });

  it("collapses and expands", () => {
    render(<ChatPanel />);
    // Click collapse button
    const collapseBtn = screen.getByLabelText("Collapse chat");
    fireEvent.click(collapseBtn);
    // Now should show expand button
    expect(screen.getByLabelText("Expand chat")).toBeInTheDocument();
    // Click expand
    fireEvent.click(screen.getByLabelText("Expand chat"));
    // Should be back to full panel
    expect(screen.getByText("AI Chat")).toBeInTheDocument();
  });

  it("shows loading dots while waiting for response", async () => {
    let resolveChat: (value: { message: string }) => void;
    vi.mocked(api.chat).mockImplementation(
      () => new Promise((resolve) => { resolveChat = resolve; })
    );

    render(<ChatPanel />);
    const input = screen.getByPlaceholderText("Message...");
    fireEvent.change(input, { target: { value: "test" } });
    fireEvent.click(screen.getByText("Send"));

    // Input should be disabled during loading
    expect(screen.getByPlaceholderText("Message...")).toBeDisabled();

    // Resolve the promise
    resolveChat!({ message: "done" });

    await waitFor(() => {
      expect(screen.getByPlaceholderText("Message...")).not.toBeDisabled();
    });
  });

  it("calls onDataRefresh after trades", async () => {
    const onDataRefresh = vi.fn();
    vi.mocked(api.chat).mockResolvedValue({
      message: "Bought 10 shares of AAPL",
      trades: [{ ticker: "AAPL", side: "buy", quantity: 10, status: "executed" }],
    });

    render(<ChatPanel onDataRefresh={onDataRefresh} />);
    const input = screen.getByPlaceholderText("Message...");
    fireEvent.change(input, { target: { value: "Buy AAPL" } });
    fireEvent.click(screen.getByText("Send"));

    await waitFor(() => {
      expect(onDataRefresh).toHaveBeenCalledTimes(1);
    });
  });

  it("calls onDataRefresh after watchlist changes", async () => {
    const onDataRefresh = vi.fn();
    vi.mocked(api.chat).mockResolvedValue({
      message: "Added TSLA to watchlist.",
      watchlist_changes: [{ ticker: "TSLA", action: "add", status: "executed" }],
    });

    render(<ChatPanel onDataRefresh={onDataRefresh} />);
    const input = screen.getByPlaceholderText("Message...");
    fireEvent.change(input, { target: { value: "Add TSLA" } });
    fireEvent.click(screen.getByText("Send"));

    await waitFor(() => {
      expect(onDataRefresh).toHaveBeenCalledTimes(1);
    });
  });

  it("does not call onDataRefresh for plain messages", async () => {
    const onDataRefresh = vi.fn();
    vi.mocked(api.chat).mockResolvedValue({
      message: "Hello! How can I help?",
    });

    render(<ChatPanel onDataRefresh={onDataRefresh} />);
    const input = screen.getByPlaceholderText("Message...");
    fireEvent.change(input, { target: { value: "hello" } });
    fireEvent.click(screen.getByText("Send"));

    await waitFor(() => {
      expect(screen.getByText("Hello! How can I help?")).toBeInTheDocument();
    });
    expect(onDataRefresh).not.toHaveBeenCalled();
  });

  it("shows watchlist change badges", async () => {
    vi.mocked(api.chat).mockResolvedValue({
      message: "Done, added it.",
      watchlist_changes: [{ ticker: "TSLA", action: "add", status: "executed" }],
    });

    render(<ChatPanel />);
    const input = screen.getByPlaceholderText("Message...");
    fireEvent.change(input, { target: { value: "Add TSLA" } });
    fireEvent.click(screen.getByText("Send"));

    await waitFor(() => {
      expect(screen.getByText("Added TSLA to watchlist")).toBeInTheDocument();
    });
  });

  function send(text: string) {
    fireEvent.change(screen.getByPlaceholderText("Message..."), { target: { value: text } });
    fireEvent.click(screen.getByText("Send"));
  }

  it("never shows a failed trade as bought or sold", async () => {
    vi.mocked(api.chat).mockResolvedValue({
      message: "On it.",
      trades: [
        { ticker: "AAPL", side: "buy", quantity: 0.5, status: "executed", error: null, price: 190 },
        {
          ticker: "TSLA",
          side: "sell",
          quantity: 5,
          status: "failed",
          error: "Insufficient shares: want to sell 5 TSLA, hold 0",
          price: null,
        },
        { ticker: "MSFT", side: "buy", quantity: 900, status: "failed", error: "Insufficient cash" },
      ],
      watchlist_changes: null,
    });

    render(<ChatPanel />);
    send("trade");

    expect(await screen.findByText("Bought 0.5 AAPL")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Trade (sell 5 TSLA) failed: Insufficient shares: want to sell 5 TSLA, hold 0"
      )
    ).toBeInTheDocument();
    expect(
      screen.getByText("Trade (buy 900 MSFT) failed: Insufficient cash")
    ).toBeInTheDocument();
    expect(screen.queryByText(/Sold/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Bought .*MSFT/)).not.toBeInTheDocument();
  });

  it("never shows a failed watchlist change as made", async () => {
    vi.mocked(api.chat).mockResolvedValue({
      message: "On it.",
      trades: null,
      watchlist_changes: [
        {
          ticker: "AAPL",
          action: "add",
          status: "failed",
          error: "AAPL is already on the watchlist",
        },
        { ticker: "NFLX", action: "remove", status: "executed", error: null },
      ],
    });

    render(<ChatPanel />);
    send("change it");

    expect(
      await screen.findByText(
        "Watchlist change (add AAPL) failed: AAPL is already on the watchlist"
      )
    ).toBeInTheDocument();
    expect(screen.getByText("Removed NFLX from watchlist")).toBeInTheDocument();
    expect(screen.queryByText(/Added/)).not.toBeInTheDocument();
  });

  it("loads the conversation with its action results on mount", async () => {
    const onDataRefresh = vi.fn();
    vi.mocked(api.getChatHistory).mockResolvedValue([
      { id: "1", role: "user", content: "Buy both", actions: null, created_at: "t" },
      {
        id: "2",
        role: "assistant",
        content: "Trying.",
        actions: {
          trades: [
            { ticker: "AAPL", side: "buy", quantity: 1, status: "executed", price: 190 },
            { ticker: "ZZZ", side: "buy", quantity: 2, status: "failed", error: "No price" },
          ],
          watchlist_changes: null,
        },
        created_at: "t",
      },
    ]);

    render(<ChatPanel onDataRefresh={onDataRefresh} />);

    const question = await screen.findByText("Buy both");
    const answer = screen.getByText("Trying.");
    expect(
      question.compareDocumentPosition(answer) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
    expect(screen.getByText("Bought 1 AAPL")).toBeInTheDocument();
    expect(screen.getByText("Trade (buy 2 ZZZ) failed: No price")).toBeInTheDocument();
    // These actions are in the past, so there is nothing to refresh
    expect(onDataRefresh).not.toHaveBeenCalled();
  });

  it("keeps a message sent while the history is loading, after the history", async () => {
    let resolveHistory: (value: ChatHistoryItem[]) => void;
    vi.mocked(api.getChatHistory).mockImplementation(
      () => new Promise((resolve) => { resolveHistory = resolve; })
    );
    vi.mocked(api.chat).mockResolvedValue({ message: "New answer" });

    render(<ChatPanel />);
    send("New question");
    await screen.findByText("New answer");
    await act(async () => {
      resolveHistory([
        { id: "1", role: "user", content: "Old question", actions: null, created_at: "t" },
      ]);
    });

    const old = screen.getByText("Old question");
    expect(
      old.compareDocumentPosition(screen.getByText("New question")) &
        Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
  });

  it("still works when the history cannot be loaded", async () => {
    vi.mocked(api.getChatHistory).mockRejectedValue(new Error("down"));
    vi.mocked(api.chat).mockResolvedValue({ message: "Hello!" });

    render(<ChatPanel />);
    send("hi");

    expect(await screen.findByText("Hello!")).toBeInTheDocument();
  });

  it("scrolls to the latest message when expanded", async () => {
    vi.mocked(api.getChatHistory).mockResolvedValue([
      { id: "1", role: "user", content: "Earlier", actions: null, created_at: "t" },
    ]);
    render(<ChatPanel />);
    await screen.findByText("Earlier");

    fireEvent.click(screen.getByLabelText("Collapse chat"));
    const scrollTo = vi.spyOn(Element.prototype, "scrollTo");
    fireEvent.click(screen.getByLabelText("Expand chat"));

    expect(scrollTo).toHaveBeenCalled();
    scrollTo.mockRestore();
  });
});
