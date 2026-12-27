import { act, render } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import PnlChart from "@/components/PnlChart";

vi.mock("@/lib/api", () => ({
  api: { getPortfolioHistory: vi.fn() },
}));

import { api } from "@/lib/api";

describe("PnlChart", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.clearAllMocks();
    vi.mocked(api.getPortfolioHistory).mockResolvedValue([]);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("refetches at once when refreshKey changes, and every 30 seconds", async () => {
    const { rerender } = render(<PnlChart refreshKey={0} />);
    expect(api.getPortfolioHistory).toHaveBeenCalledTimes(1);

    rerender(<PnlChart refreshKey={1} />);
    expect(api.getPortfolioHistory).toHaveBeenCalledTimes(2);

    await act(() => vi.advanceTimersByTimeAsync(30_000));
    expect(api.getPortfolioHistory).toHaveBeenCalledTimes(3);
  });
});
