import { render, screen } from "@testing-library/react";
import { describe, it, expect } from "vitest";
import PositionsTable from "@/components/PositionsTable";

describe("PositionsTable", () => {
  it.each([
    [0.1 + 0.2, "0.3"],
    [1.9, "1.9"],
    [1234, "1234"],
  ])("shows the quantity %s as %s", (quantity, text) => {
    render(
      <PositionsTable
        positions={[
          {
            ticker: "AAPL",
            quantity,
            avg_cost: 100,
            current_price: 110,
            unrealized_pnl: 0,
            pnl_percent: 0,
          },
        ]}
        prices={{}}
      />
    );
    expect(screen.getByRole("cell", { name: text })).toBeInTheDocument();
  });
});
