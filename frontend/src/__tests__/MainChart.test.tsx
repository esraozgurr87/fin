import { render } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import MainChart, { toChartData } from "@/components/MainChart";

const { setData } = vi.hoisted(() => ({ setData: vi.fn() }));

vi.mock("lightweight-charts", () => ({
  createChart: () => ({
    addSeries: () => ({ setData }),
    timeScale: () => ({ fitContent: vi.fn() }),
    applyOptions: vi.fn(),
    remove: vi.fn(),
  }),
  ColorType: { Solid: "solid" },
  LineSeries: "Line",
}));

const tick = (time: string, price: number) => ({
  time: `2026-01-01T00:00:${time}Z`,
  price,
});
const T0 = Date.UTC(2026, 0, 1) / 1000;

describe("toChartData", () => {
  it("keeps the last price of each second", () => {
    expect(
      toChartData([
        tick("00.000", 1),
        tick("00.500", 2),
        tick("01.000", 3),
        tick("01.501", 4),
        tick("02.001", 5),
      ])
    ).toEqual([
      { time: T0, value: 2 },
      { time: T0 + 1, value: 4 },
      { time: T0 + 2, value: 5 },
    ]);
  });

  it("drops ticks that go back in time", () => {
    expect(
      toChartData([tick("05.000", 1), tick("03.000", 2), tick("06.000", 3)])
    ).toEqual([
      { time: T0 + 5, value: 1 },
      { time: T0 + 6, value: 3 },
    ]);
  });
});

describe("MainChart", () => {
  beforeEach(() => {
    setData.mockClear();
  });

  it("redraws only when the selected ticker's history changes", () => {
    const AAPL = [tick("00.000", 1)];
    const { rerender } = render(<MainChart ticker="AAPL" priceHistory={{ AAPL }} />);
    expect(setData).toHaveBeenLastCalledWith([{ time: T0, value: 1 }]);

    rerender(
      <MainChart ticker="AAPL" priceHistory={{ AAPL, MSFT: [tick("00.000", 9)] }} />
    );
    expect(setData).toHaveBeenCalledTimes(1);

    rerender(
      <MainChart ticker="AAPL" priceHistory={{ AAPL: [...AAPL, tick("00.500", 2)] }} />
    );
    expect(setData).toHaveBeenLastCalledWith([{ time: T0, value: 2 }]);
  });
});
