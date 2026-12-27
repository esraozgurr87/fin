"use client";

import { useEffect, useRef } from "react";
import {
  createChart,
  type IChartApi,
  type ISeriesApi,
  type UTCTimestamp,
  ColorType,
  LineSeries,
} from "lightweight-charts";

interface MainChartProps {
  ticker: string | null;
  priceHistory: Record<string, { price: number; time: string }[]>;
}

/**
 * Convert ticks to chart points. Ticks arrive about every 500ms but the chart
 * needs strictly ascending times in whole seconds, so the last price in each
 * second wins and ticks that go back in time are dropped.
 */
export function toChartData(history: { price: number; time: string }[]) {
  const data: { time: UTCTimestamp; value: number }[] = [];
  for (const { price, time } of history) {
    const seconds = Math.floor(new Date(time).getTime() / 1000) as UTCTimestamp;
    const last = data[data.length - 1];
    if (last && seconds === last.time) {
      last.value = price;
    } else if (!last || seconds > last.time) {
      data.push({ time: seconds, value: price });
    }
  }
  return data;
}

export default function MainChart({ ticker, priceHistory }: MainChartProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Line"> | null>(null);

  // Create chart once
  useEffect(() => {
    if (!containerRef.current) return;

    const chart = createChart(containerRef.current, {
      layout: {
        background: { type: ColorType.Solid, color: "transparent" },
        textColor: "#8b949e",
        fontFamily: "monospace",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: "rgba(48, 54, 61, 0.5)" },
        horzLines: { color: "rgba(48, 54, 61, 0.5)" },
      },
      crosshair: {
        vertLine: { color: "#30363d" },
        horzLine: { color: "#30363d" },
      },
      rightPriceScale: {
        borderColor: "#30363d",
      },
      timeScale: {
        borderColor: "#30363d",
        timeVisible: true,
        secondsVisible: true,
      },
    });

    const series = chart.addSeries(LineSeries, {
      color: "#209dd7",
      lineWidth: 2,
      priceFormat: { type: "price", precision: 2, minMove: 0.01 },
    });

    chartRef.current = chart;
    seriesRef.current = series;

    const handleResize = () => {
      if (containerRef.current) {
        chart.applyOptions({
          width: containerRef.current.clientWidth,
          height: containerRef.current.clientHeight,
        });
      }
    };

    const observer = new ResizeObserver(handleResize);
    observer.observe(containerRef.current);

    return () => {
      observer.disconnect();
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
    };
  }, []);

  const history = ticker ? priceHistory[ticker] : undefined;

  // Update data when ticker or history changes
  useEffect(() => {
    if (!seriesRef.current || !ticker) return;

    const data = toChartData(history ?? []);
    seriesRef.current.setData(data);

    if (data.length > 0) {
      chartRef.current?.timeScale().fitContent();
    }
  }, [ticker, history]);

  return (
    <div className="relative flex min-h-0 flex-1 flex-col">
      {ticker && (
        <div className="mb-1 text-sm font-semibold text-accent-yellow">{ticker}</div>
      )}
      <div ref={containerRef} className="min-h-0 flex-1" />
      {!ticker && (
        <div className="absolute inset-0 flex items-center justify-center text-sm text-text-secondary">
          Select a ticker from the watchlist
        </div>
      )}
    </div>
  );
}
