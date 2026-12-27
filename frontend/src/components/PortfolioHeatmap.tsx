"use client";

import { ResponsiveContainer, Treemap, type TreemapNode } from "recharts";
import type { Position } from "@/lib/api";
import type { PriceMap } from "@/hooks/useMarketData";

interface PortfolioHeatmapProps {
  positions: Position[];
  prices: PriceMap;
}

// Tiles smaller than this have no room for their label, only a hover title
const MIN_LABEL_WIDTH = 38;
const MIN_LABEL_HEIGHT = 26;

export default function PortfolioHeatmap({ positions, prices }: PortfolioHeatmapProps) {
  if (positions.length === 0) {
    return (
      <div className="flex h-full items-center justify-center text-xs text-text-secondary">
        No positions
      </div>
    );
  }

  // Largest first, for a better layout. The order uses the prices of the last portfolio
  // response, so that tiles of similar size do not swap places on every tick.
  const items = [...positions]
    .sort((a, b) => b.quantity * b.current_price - a.quantity * a.current_price)
    .map((pos) => {
      const livePrice = prices[pos.ticker]?.price ?? pos.current_price;
      const pnlPct = pos.avg_cost > 0 ? ((livePrice - pos.avg_cost) / pos.avg_cost) * 100 : 0;
      return { name: pos.ticker, value: livePrice * pos.quantity, pnlPct };
    });

  const totalValue = items.reduce((sum, i) => sum + i.value, 0);
  if (totalValue === 0) return null;

  return (
    <div className="min-h-0 flex-1">
      <ResponsiveContainer width="100%" height="100%">
        <Treemap
          data={items}
          isAnimationActive={false}
          content={(node) => <Tile node={node} totalValue={totalValue} />}
        />
      </ResponsiveContainer>
    </div>
  );
}

function Tile({ node, totalValue }: { node: TreemapNode; totalValue: number }) {
  // Recharts also draws the root, which spans the whole chart
  if (node.depth === 0) return null;

  const { x, y, width, height, name, value } = node;
  const pnlPct = node.pnlPct as number;
  const pnlText = `${pnlPct >= 0 ? "+" : ""}${pnlPct.toFixed(1)}%`;
  const intensity = Math.min(Math.abs(pnlPct) / 5, 1);
  const color = pnlPct >= 0 ? "63, 185, 80" : "248, 81, 73";

  return (
    <g>
      <title>{`${name}: ${((value / totalValue) * 100).toFixed(1)}% of holdings, P&L ${pnlText}`}</title>
      <rect
        x={x}
        y={y}
        width={width}
        height={height}
        fill={`rgba(${color}, ${0.15 + intensity * 0.45})`}
        className="stroke-bg-panel"
      />
      {width >= MIN_LABEL_WIDTH && height >= MIN_LABEL_HEIGHT && (
        <text
          x={x + width / 2}
          y={y + height / 2}
          textAnchor="middle"
          className="pointer-events-none fill-text-primary"
        >
          <tspan x={x + width / 2} dy="-0.1em" className="text-[10px] font-bold">{name}</tspan>
          <tspan x={x + width / 2} dy="1.2em" className="text-[9px]">{pnlText}</tspan>
        </text>
      )}
    </g>
  );
}
