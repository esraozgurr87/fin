import { render, screen } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import PortfolioHeatmap from "@/components/PortfolioHeatmap";
import type { Position } from "@/lib/api";
import type { PriceMap } from "@/hooks/useMarketData";

const WIDTH = 400;
const HEIGHT = 200;

// jsdom has no layout, so give the real treemap a fixed size
vi.mock("recharts", async (importOriginal) => {
  const recharts = await importOriginal<typeof import("recharts")>();
  return {
    ...recharts,
    ResponsiveContainer: ({ children }: { children: React.ReactNode }) => (
      <recharts.ResponsiveContainer width={WIDTH} height={HEIGHT}>
        {children}
      </recharts.ResponsiveContainer>
    ),
  };
});

function position(ticker: string, quantity: number, avg_cost: number, current_price: number): Position {
  return { ticker, quantity, avg_cost, current_price, unrealized_pnl: 0, pnl_percent: 0 };
}

function tile(ticker: string) {
  const title = screen.getByText(new RegExp(`^${ticker}: `));
  const rect = title.parentElement!.querySelector("rect")!;
  const size = (name: string) => Number(rect.getAttribute(name));
  return {
    title: title.textContent,
    label: title.parentElement!.querySelector("text")?.textContent,
    share: (size("width") * size("height")) / (WIDTH * HEIGHT),
    fill: rect.getAttribute("fill"),
  };
}

describe("PortfolioHeatmap", () => {
  it("shows a message without positions", () => {
    render(<PortfolioHeatmap positions={[]} prices={{}} />);
    expect(screen.getByText("No positions")).toBeInTheDocument();
  });

  it("gives each position an area in proportion to its weight", () => {
    render(
      <PortfolioHeatmap
        positions={[
          position("TINY", 0.2, 100, 100), // 2%
          position("BIG", 7, 100, 100), // 70%
          position("MID", 2.8, 100, 100), // 28%
        ]}
        prices={{}}
      />
    );

    expect(tile("BIG").share).toBeCloseTo(0.7, 1);
    expect(tile("MID").share).toBeCloseTo(0.28, 1);
    expect(tile("TINY").share).toBeGreaterThan(0.01);
    expect(tile("TINY").share).toBeLessThan(0.03);
    expect(tile("BIG").title).toBe("BIG: 70.0% of holdings, P&L +0.0%");
  });

  it("labels tiles only where the label fits", () => {
    render(
      <PortfolioHeatmap
        positions={[position("BIG", 99.9, 100, 100), position("TINY", 0.1, 100, 100)]}
        prices={{}}
      />
    );
    expect(tile("BIG").label).toBe("BIG+0.0%");
    expect(tile("TINY").label).toBeUndefined();
  });

  it("colours by P&L and sizes by value at streamed prices", () => {
    const positions = [position("UP", 1, 100, 100), position("DOWN", 1, 100, 100)];
    const { rerender } = render(<PortfolioHeatmap positions={positions} prices={{}} />);
    expect(tile("UP").share).toBeCloseTo(0.5, 1);

    const quote = (ticker: string, price: number) => ({
      ticker,
      price,
      previous_price: price,
      timestamp: "2026-01-01T00:00:00Z",
      direction: "flat" as const,
    });
    const prices: PriceMap = { UP: quote("UP", 150), DOWN: quote("DOWN", 50) };
    rerender(<PortfolioHeatmap positions={positions} prices={prices} />);

    expect(tile("UP").share).toBeCloseTo(0.75, 1);
    expect(tile("UP").fill).toMatch(/^rgba\(63, 185, 80,/);
    expect(tile("UP").title).toContain("P&L +50.0%");
    expect(tile("DOWN").share).toBeCloseTo(0.25, 1);
    expect(tile("DOWN").fill).toMatch(/^rgba\(248, 81, 73,/);
    expect(tile("DOWN").title).toContain("P&L -50.0%");
  });
});
