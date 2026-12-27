import { act, renderHook } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { useMarketData } from "@/hooks/useMarketData";
import { MockEventSource } from "./mockEventSource";

vi.stubGlobal("EventSource", MockEventSource);

const { CONNECTING, CLOSED } = MockEventSource;

describe("useMarketData", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    MockEventSource.instances = [];
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("is reconnecting while CONNECTING and connected once open", () => {
    const { result } = renderHook(() => useMarketData());
    expect(MockEventSource.latest().url).toBe("/api/stream/prices");
    expect(result.current.connectionStatus).toBe("reconnecting");

    act(() => MockEventSource.latest().open());
    expect(result.current.connectionStatus).toBe("connected");
  });

  it("leaves retrying to the browser while it is CONNECTING", () => {
    const { result } = renderHook(() => useMarketData());
    act(() => MockEventSource.latest().open());
    act(() => MockEventSource.latest().fail(CONNECTING));

    expect(result.current.connectionStatus).toBe("reconnecting");
    act(() => vi.advanceTimersByTime(60_000));
    expect(MockEventSource.instances).toHaveLength(1);
  });

  it("is disconnected when CLOSED, then retries", () => {
    const { result } = renderHook(() => useMarketData());
    act(() => MockEventSource.latest().fail(CLOSED));
    expect(result.current.connectionStatus).toBe("disconnected");

    act(() => vi.advanceTimersByTime(1_000));
    expect(MockEventSource.instances).toHaveLength(2);
    expect(result.current.connectionStatus).toBe("reconnecting");

    act(() => MockEventSource.latest().open());
    expect(result.current.connectionStatus).toBe("connected");
  });

  it("backs off exponentially up to 30s and resets once connected", () => {
    renderHook(() => useMarketData());

    const expectRetryAfter = (ms: number) => {
      const count = MockEventSource.instances.length;
      act(() => MockEventSource.latest().fail(CLOSED));
      act(() => vi.advanceTimersByTime(ms - 1));
      expect(MockEventSource.instances).toHaveLength(count);
      act(() => vi.advanceTimersByTime(1));
      expect(MockEventSource.instances).toHaveLength(count + 1);
    };

    for (const ms of [1_000, 2_000, 4_000, 8_000, 16_000, 30_000, 30_000]) {
      expectRetryAfter(ms);
    }

    act(() => MockEventSource.latest().open());
    expectRetryAfter(1_000);
  });

  it("closes the stream and stops retrying on unmount", () => {
    const { unmount } = renderHook(() => useMarketData());
    act(() => MockEventSource.latest().fail(CLOSED));
    unmount();

    expect(MockEventSource.latest().close).toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(60_000));
    expect(MockEventSource.instances).toHaveLength(1);
  });

  it("creates new history on each tick, only for the ticker that changed", () => {
    const { result } = renderHook(() => useMarketData());
    const es = MockEventSource.latest();
    act(() => {
      es.emitPrice({ ticker: "AAPL", price: 100 });
      es.emitPrice({ ticker: "MSFT", price: 400 });
    });
    const before = result.current.priceHistory;

    act(() => es.emitPrice({ ticker: "AAPL", price: 101, change_percent: 1 }));
    const after = result.current.priceHistory;

    expect(after.AAPL.map((p) => p.price)).toEqual([100, 101]);
    expect(after.AAPL).not.toBe(before.AAPL);
    expect(after.MSFT).toBe(before.MSFT);
    expect(result.current.prices.AAPL.change_percent).toBe(1);
  });
});
