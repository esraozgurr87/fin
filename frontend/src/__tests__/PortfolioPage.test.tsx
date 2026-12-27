import { act, render, screen, waitFor, fireEvent } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { MockEventSource } from "./mockEventSource";

// Mock recharts
vi.mock("recharts", () => ({
  ResponsiveContainer: ({ children }: { children: React.ReactNode }) => children,
  LineChart: ({ children }: { children: React.ReactNode }) => <svg>{children}</svg>,
  Line: () => null,
  XAxis: () => null,
  YAxis: () => null,
  Tooltip: () => null,
  Treemap: () => null,
}));

// Mock lightweight-charts
vi.mock("lightweight-charts", () => ({
  createChart: () => ({
    addSeries: () => ({ setData: vi.fn(), update: vi.fn() }),
    timeScale: () => ({ fitContent: vi.fn() }),
    applyOptions: vi.fn(),
    remove: vi.fn(),
  }),
  ColorType: { Solid: 0 },
  LineSeries: "Line",
}));

// Mock EventSource for useMarketData
vi.stubGlobal("EventSource", MockEventSource);

// Mock api module
vi.mock("@/lib/api", () => ({
  api: {
    getPortfolio: vi.fn(),
    trade: vi.fn(),
    getPortfolioHistory: vi.fn(),
    getWatchlist: vi.fn(),
    addTicker: vi.fn(),
    removeTicker: vi.fn(),
    chat: vi.fn(),
    getChatHistory: vi.fn(),
  },
  apiFetch: vi.fn(),
}));

import { api, type PortfolioResponse } from "@/lib/api";
import Home from "@/app/page";

describe("Portfolio Page Integration", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    MockEventSource.instances = [];
    vi.mocked(api.getWatchlist).mockResolvedValue([]);
    vi.mocked(api.getPortfolioHistory).mockResolvedValue([]);
    vi.mocked(api.getChatHistory).mockResolvedValue([]);
  });

  it("fetches portfolio data and renders in header", async () => {
    vi.mocked(api.getPortfolio).mockResolvedValue({
      cash_balance: 7500.0,
      total_value: 12500.0,
      positions: [],
    });

    render(<Home />);

    await waitFor(() => {
      expect(api.getPortfolio).toHaveBeenCalled();
    });

    // Portfolio and Cash display different values
    expect(await screen.findByText("$12,500.00")).toBeInTheDocument();
    expect(await screen.findByText("$7,500.00")).toBeInTheDocument();
  });

  it("shows portfolio value with positions", async () => {
    vi.mocked(api.getPortfolio).mockResolvedValue({
      cash_balance: 8165.4,
      total_value: 10000.0,
      positions: [
        {
          ticker: "AAPL",
          quantity: 10,
          avg_cost: 183.46,
          current_price: 183.46,
          unrealized_pnl: 0,
          pnl_percent: 0,
        },
      ],
    });

    render(<Home />);

    expect(await screen.findByText("$8,165.40")).toBeInTheDocument();
    expect(await screen.findByText("$10,000.00")).toBeInTheDocument();
    expect(await screen.findByRole("cell", { name: "AAPL" })).toBeInTheDocument();
  });

  it("refreshes portfolio after trade execution", async () => {
    vi.mocked(api.getPortfolio)
      .mockResolvedValueOnce({
        cash_balance: 10000.0,
        total_value: 10000.0,
        positions: [],
      })
      .mockResolvedValueOnce({
        cash_balance: 8165.4,
        total_value: 10000.0,
        positions: [
          {
            ticker: "AAPL",
            quantity: 10,
            avg_cost: 183.46,
            current_price: 183.46,
            unrealized_pnl: 0,
            pnl_percent: 0,
          },
        ],
      });

    vi.mocked(api.trade).mockResolvedValue({
      id: "test-id",
      ticker: "AAPL",
      side: "buy",
      quantity: 10,
      price: 183.46,
      executed_at: "2026-01-01T00:00:00Z",
    });

    render(<Home />);

    await waitFor(() => {
      expect(api.getPortfolio).toHaveBeenCalledTimes(1);
    });

    // Execute a trade
    const tickerInput = screen.getByPlaceholderText("Ticker");
    const qtyInput = screen.getByPlaceholderText("Qty");
    fireEvent.change(tickerInput, { target: { value: "AAPL" } });
    fireEvent.change(qtyInput, { target: { value: "10" } });
    fireEvent.click(screen.getByText("BUY"));

    await waitFor(() => {
      expect(api.trade).toHaveBeenCalledWith({
        ticker: "AAPL",
        quantity: 10,
        side: "buy",
      });
    });

    // Portfolio and P&L chart should refresh after trade
    await waitFor(() => {
      expect(api.getPortfolio).toHaveBeenCalledTimes(2);
    });
    expect(api.getPortfolioHistory).toHaveBeenCalledTimes(2);
    // The new position
    expect(await screen.findByRole("cell", { name: "AAPL" })).toBeInTheDocument();
  });

  it("handles API failure gracefully", async () => {
    vi.mocked(api.getPortfolio).mockRejectedValue(new Error("Network error"));

    render(<Home />);

    await waitFor(() => {
      expect(api.getPortfolio).toHaveBeenCalled();
    });

    // Should show $0.00 (initial state) without crashing
    const zeros = screen.getAllByText("$0.00");
    expect(zeros.length).toBe(2); // Portfolio and Cash both show $0.00
  });

  it("updates the header total from streamed prices without polling", async () => {
    vi.mocked(api.getPortfolio).mockResolvedValue({
      cash_balance: 8000.0,
      total_value: 10000.0,
      positions: [
        {
          ticker: "AAPL",
          quantity: 10,
          avg_cost: 200.0,
          current_price: 200.0,
          unrealized_pnl: 0,
          pnl_percent: 0,
        },
      ],
    });

    render(<Home />);
    expect(await screen.findByText("$10,000.00")).toBeInTheDocument();

    act(() => {
      MockEventSource.latest().open();
      MockEventSource.latest().emitPrice({ ticker: "AAPL", price: 210.5 });
      // Not held, so it must not affect the total
      MockEventSource.latest().emitPrice({ ticker: "TSLA", price: 999 });
    });

    expect(screen.getByText("$10,105.00")).toBeInTheDocument();
    expect(screen.getByText("$8,000.00")).toBeInTheDocument();
    expect(api.getPortfolio).toHaveBeenCalledTimes(1);
  });

  it("shows the first watchlist ticker in the chart by default", async () => {
    vi.mocked(api.getPortfolio).mockRejectedValue(new Error("Network error"));
    vi.mocked(api.getWatchlist).mockResolvedValue([
      { ticker: "MSFT" },
      { ticker: "AAPL" },
    ]);

    render(<Home />);

    // Once in the watchlist and once as the chart heading
    await waitFor(() => expect(screen.getAllByText("MSFT")).toHaveLength(2));
    expect(screen.getAllByText("AAPL")).toHaveLength(1);
    expect(
      screen.queryByText("Select a ticker from the watchlist")
    ).not.toBeInTheDocument();
  });

  it("refetches the watchlist and portfolio after the AI changes them", async () => {
    vi.mocked(api.getPortfolio).mockRejectedValue(new Error("Network error"));
    vi.mocked(api.getWatchlist)
      .mockResolvedValueOnce([{ ticker: "AAPL" }])
      .mockResolvedValueOnce([{ ticker: "AAPL" }, { ticker: "PYPL" }]);
    vi.mocked(api.chat).mockResolvedValue({
      message: "Done.",
      watchlist_changes: [{ ticker: "PYPL", action: "add", status: "executed" }],
    });

    render(<Home />);
    await waitFor(() => expect(screen.getAllByText("AAPL")).toHaveLength(2));
    expect(screen.queryByText("PYPL")).not.toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText("Message..."), {
      target: { value: "watch PYPL" },
    });
    fireEvent.click(screen.getByText("Send"));

    expect(await screen.findByText("PYPL")).toBeInTheDocument();
    expect(api.getPortfolio).toHaveBeenCalledTimes(2);
    expect(api.getPortfolioHistory).toHaveBeenCalledTimes(2);
  });

  it("ignores a portfolio response that was requested before the trade", async () => {
    const portfolio = (cash_balance: number) => ({ cash_balance, total_value: 1, positions: [] });
    let resolveFirst: (value: PortfolioResponse) => void;
    vi.mocked(api.getPortfolio)
      .mockImplementationOnce(() => new Promise((resolve) => { resolveFirst = resolve; }))
      .mockResolvedValueOnce(portfolio(8000));
    vi.mocked(api.trade).mockResolvedValue({
      id: "test-id",
      ticker: "AAPL",
      side: "buy",
      quantity: 10,
      price: 200,
      executed_at: "2026-01-01T00:00:00Z",
    });

    render(<Home />);
    fireEvent.change(screen.getByPlaceholderText("Ticker"), { target: { value: "AAPL" } });
    fireEvent.change(screen.getByPlaceholderText("Qty"), { target: { value: "10" } });
    fireEvent.click(screen.getByText("BUY"));
    expect(await screen.findByText("$8,000.00")).toBeInTheDocument();

    await act(async () => resolveFirst(portfolio(10000)));
    expect(screen.getByText("$8,000.00")).toBeInTheDocument();
  });
});
