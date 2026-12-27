import { act, render, screen, fireEvent, within, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import Watchlist from "@/components/Watchlist";

// Mock recharts to avoid canvas rendering issues
vi.mock("recharts", () => ({
  ResponsiveContainer: ({ children }: { children: React.ReactNode }) => children,
  LineChart: ({ children }: { children: React.ReactNode }) => <svg>{children}</svg>,
  Line: () => null,
  YAxis: () => null,
}));

// Mock api
vi.mock("@/lib/api", () => ({
  api: {
    getWatchlist: vi.fn().mockResolvedValue([]),
    addTicker: vi.fn().mockResolvedValue({ ticker: "TEST" }),
    removeTicker: vi.fn().mockResolvedValue(undefined),
  },
  apiFetch: vi.fn(),
}));

import { api } from "@/lib/api";

const basePrices = {
  AAPL: {
    ticker: "AAPL",
    price: 150.25,
    previous_price: 149.0,
    timestamp: "2026-01-01T00:00:00Z",
    direction: "up" as const,
  },
};

describe("Watchlist", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.getWatchlist).mockResolvedValue([]);
  });

  it("renders add ticker input", () => {
    render(
      <Watchlist
        prices={{}}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={vi.fn()}
      />
    );
    expect(screen.getByPlaceholderText("Add ticker")).toBeInTheDocument();
  });

  it("renders the add button", () => {
    const { container } = render(
      <Watchlist
        prices={{}}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={vi.fn()}
      />
    );
    const btn = within(container).getByRole("button", { name: "+" });
    expect(btn).toBeInTheDocument();
  });

  it("renders price data when available", async () => {
    vi.mocked(api.getWatchlist).mockResolvedValue([{ ticker: "AAPL" }]);

    render(
      <Watchlist
        prices={basePrices}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={vi.fn()}
      />
    );

    expect(await screen.findByText("AAPL")).toBeInTheDocument();
    expect(screen.getByText("150.25")).toBeInTheDocument();
  });

  it("adds a ticker via input", async () => {
    const { container } = render(
      <Watchlist
        prices={{}}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={vi.fn()}
      />
    );

    const input = screen.getByPlaceholderText("Add ticker");
    fireEvent.change(input, { target: { value: "tsla" } });
    // Wait for React to re-render with updated state before clicking
    await waitFor(() => expect(input).toHaveValue("tsla"));
    const addBtn = within(container).getByRole("button", { name: "+" });
    fireEvent.click(addBtn);

    expect(await screen.findByText("TSLA")).toBeInTheDocument();
    expect(api.addTicker).toHaveBeenCalledWith("TSLA");
  });

  it("calls onSelectTicker when clicking a row", async () => {
    vi.mocked(api.getWatchlist).mockResolvedValue([{ ticker: "AAPL" }]);
    const onSelect = vi.fn();

    render(
      <Watchlist
        prices={basePrices}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={onSelect}
      />
    );

    const row = await screen.findByText("AAPL");
    fireEvent.click(row);
    expect(onSelect).toHaveBeenCalledWith("AAPL");
  });

  it("renders table column headers", () => {
    const { container } = render(
      <Watchlist
        prices={{}}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={vi.fn()}
      />
    );
    const thead = container.querySelector("thead")!;
    expect(within(thead).getByText("Ticker")).toBeInTheDocument();
    expect(within(thead).getByText("Price")).toBeInTheDocument();
    expect(within(thead).getByText("Chg%")).toBeInTheDocument();
  });

  describe("daily change", () => {
    async function renderRow(
      item: { ticker: string; price?: number; change_percent?: number },
      prices: React.ComponentProps<typeof Watchlist>["prices"]
    ) {
      vi.mocked(api.getWatchlist).mockResolvedValue([item]);
      render(
        <Watchlist
          prices={prices}
          priceHistory={{}}
          selectedTicker={null}
          onSelectTicker={vi.fn()}
        />
      );
      return (await screen.findByText("AAPL")).closest("tr")!;
    }

    it("shows change_percent from the stream, not the tick change", async () => {
      const row = await renderRow(
        { ticker: "AAPL", change_percent: 9 },
        { AAPL: { ...basePrices.AAPL, change_percent: -1.5 } }
      );
      // The tick itself is an uptick of 0.84%
      expect(within(row).getByText("-1.50%")).toHaveClass("text-red");
    });

    it("shows the watchlist response until the first tick", async () => {
      const row = await renderRow(
        { ticker: "AAPL", price: 151, change_percent: 2.345 },
        {}
      );
      expect(within(row).getByText("151.00")).toBeInTheDocument();
      expect(within(row).getByText("+2.35%")).toHaveClass("text-green");
    });

    it.each([undefined, null])("shows -- when it is %s", async (change_percent) => {
      const row = await renderRow(
        { ticker: "AAPL" },
        { AAPL: { ...basePrices.AAPL, change_percent } }
      );
      expect(within(row).getByText("150.25")).toBeInTheDocument();
      expect(within(row).getByText("--")).toBeInTheDocument();
    });
  });

  describe("price flash", () => {
    const noop = () => {};
    const watchlist = (price: number) => (
      <Watchlist
        prices={{ AAPL: { ...basePrices.AAPL, price } }}
        priceHistory={{}}
        selectedTicker={null}
        onSelectTicker={noop}
      />
    );

    async function renderAt(price: number) {
      vi.mocked(api.getWatchlist).mockResolvedValue([{ ticker: "AAPL" }]);
      const { rerender } = render(watchlist(price));
      const row = (await screen.findByText("AAPL")).closest("tr")!;
      vi.useFakeTimers();
      return { row, setPrice: (p: number) => rerender(watchlist(p)) };
    }

    afterEach(() => {
      vi.useRealTimers();
    });

    it("flashes on consecutive upticks", async () => {
      const { row, setPrice } = await renderAt(100);
      expect(row).not.toHaveClass("flash-up");

      for (const price of [101, 102, 103]) {
        setPrice(price);
        expect(row).toHaveClass("flash-up");
        expect(row).not.toHaveClass("flash-fade");

        vi.advanceTimersByTime(50);
        expect(row).not.toHaveClass("flash-up");
        expect(row).toHaveClass("flash-fade");
      }
    });

    it("flashes red on a downtick", async () => {
      const { row, setPrice } = await renderAt(100);
      setPrice(99);
      expect(row).toHaveClass("flash-down");
      expect(row).not.toHaveClass("flash-up");
    });

    it("does not flash when the price is repeated, and still fades", async () => {
      const { row, setPrice } = await renderAt(100);
      setPrice(100);
      expect(row).not.toHaveClass("flash-up");

      setPrice(101);
      vi.advanceTimersByTime(20);
      setPrice(101);
      vi.advanceTimersByTime(30);
      expect(row).not.toHaveClass("flash-up");
      expect(row).toHaveClass("flash-fade");
    });
  });

  it("selects the first ticker only when none is selected", async () => {
    vi.mocked(api.getWatchlist).mockResolvedValue([
      { ticker: "AAPL" },
      { ticker: "MSFT" },
    ]);
    const onSelect = vi.fn();
    // The selection happens in an effect that can run after the rows appear, so
    // use act() to load the watchlist and flush effects before asserting.
    const renderLoaded = (selectedTicker: string | null) =>
      act(async () =>
        render(
          <Watchlist
            prices={{}}
            priceHistory={{}}
            selectedTicker={selectedTicker}
            onSelectTicker={onSelect}
          />
        )
      );

    const { unmount } = await renderLoaded(null);
    expect(screen.getByText("AAPL")).toBeInTheDocument();
    expect(onSelect.mock.calls).toEqual([["AAPL"]]);
    unmount();

    onSelect.mockClear();
    await renderLoaded("MSFT");
    expect(screen.getByText("AAPL")).toBeInTheDocument();
    expect(onSelect).not.toHaveBeenCalled();
  });

  it("refetches when refreshKey changes", async () => {
    vi.mocked(api.getWatchlist)
      .mockResolvedValueOnce([{ ticker: "AAPL" }])
      .mockResolvedValueOnce([{ ticker: "PYPL" }]);
    const watchlist = (refreshKey: number) => (
      <Watchlist
        prices={{}}
        priceHistory={{}}
        selectedTicker="AAPL"
        onSelectTicker={vi.fn()}
        refreshKey={refreshKey}
      />
    );

    const { rerender } = render(watchlist(0));
    expect(await screen.findByText("AAPL")).toBeInTheDocument();

    rerender(watchlist(1));
    expect(await screen.findByText("PYPL")).toBeInTheDocument();
    expect(screen.queryByText("AAPL")).not.toBeInTheDocument();
  });
});
