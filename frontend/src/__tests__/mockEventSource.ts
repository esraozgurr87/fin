import { vi } from "vitest";
import type { PriceUpdate } from "@/hooks/useMarketData";

/** Controllable EventSource. Wrap calls that change React state in act(). */
export class MockEventSource {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSED = 2;

  static instances: MockEventSource[] = [];
  static latest() {
    return MockEventSource.instances[MockEventSource.instances.length - 1];
  }

  readyState: number = MockEventSource.CONNECTING;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  private listeners: Record<string, ((e: MessageEvent) => void)[]> = {};

  constructor(public url: string) {
    MockEventSource.instances.push(this);
  }

  addEventListener(type: string, listener: (e: MessageEvent) => void) {
    (this.listeners[type] ??= []).push(listener);
  }

  close = vi.fn(() => {
    this.readyState = MockEventSource.CLOSED;
  });

  open() {
    this.readyState = MockEventSource.OPEN;
    this.onopen?.();
  }

  /** Fail with CONNECTING (browser retries) or CLOSED (browser gave up). */
  fail(readyState: number) {
    this.readyState = readyState;
    this.onerror?.();
  }

  emitPrice(update: Partial<PriceUpdate> & { ticker: string; price: number }) {
    const data = JSON.stringify({
      previous_price: update.price,
      timestamp: "2026-01-01T00:00:00Z",
      direction: "flat",
      ...update,
    });
    this.listeners.price?.forEach((l) => l(new MessageEvent("price", { data })));
  }
}
