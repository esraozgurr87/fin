"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import Header from "@/components/Header";
import Panel from "@/components/Panel";
import ChatPanel from "@/components/ChatPanel";
import Watchlist from "@/components/Watchlist";
import MainChart from "@/components/MainChart";
import PortfolioHeatmap from "@/components/PortfolioHeatmap";
import PnlChart from "@/components/PnlChart";
import PositionsTable from "@/components/PositionsTable";
import TradeBar from "@/components/TradeBar";
import { useMarketData, type PriceMap } from "@/hooks/useMarketData";
import { api, type PortfolioResponse } from "@/lib/api";

function usePortfolio() {
  const [portfolio, setPortfolio] = useState<PortfolioResponse>({
    cash_balance: 0,
    total_value: 0,
    positions: [],
  });

  const lastRequest = useRef(0);

  const refresh = useCallback(async () => {
    const request = ++lastRequest.current;
    try {
      const data = await api.getPortfolio();
      // A poll sent before a trade must not overwrite the refresh sent after it
      if (request === lastRequest.current) setPortfolio(data);
    } catch {
      // API not available yet
    }
  }, []);

  useEffect(() => {
    const id = setInterval(refresh, 15_000);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- async data fetch on mount
    refresh();
    return () => clearInterval(id);
  }, [refresh]);

  return { portfolio, refresh };
}

/**
 * Cash plus positions at streamed prices. The server total already contains
 * both, so only the price moves since that response are added.
 */
function liveTotalValue(portfolio: PortfolioResponse, prices: PriceMap) {
  return portfolio.positions.reduce((total, { ticker, quantity, current_price }) => {
    const livePrice = prices[ticker]?.price ?? current_price;
    return total + (livePrice - current_price) * quantity;
  }, portfolio.total_value);
}

export default function Home() {
  const { prices, connectionStatus, priceHistory } = useMarketData();
  const [selectedTicker, setSelectedTicker] = useState<string | null>(null);
  const [watchlistKey, setWatchlistKey] = useState(0);
  const [historyKey, setHistoryKey] = useState(0);
  const { portfolio, refresh: refreshPortfolio } = usePortfolio();

  // The backend records a portfolio snapshot with every trade
  const refreshAfterTrade = useCallback(() => {
    refreshPortfolio();
    setHistoryKey((k) => k + 1);
  }, [refreshPortfolio]);

  // The AI can change both the portfolio and the watchlist
  const refreshAfterChat = useCallback(() => {
    refreshAfterTrade();
    setWatchlistKey((k) => k + 1);
  }, [refreshAfterTrade]);

  return (
    <div className="flex h-screen flex-col overflow-hidden">
      <Header
        totalValue={liveTotalValue(portfolio, prices)}
        cashBalance={portfolio.cash_balance}
        connectionStatus={connectionStatus}
      />

      <div className="flex min-h-0 flex-1">
        {/* Main content area. It sizes to its own width, not the viewport, so
            that collapsing the chat sidebar on a tablet frees up columns. */}
        <div className="@container min-w-0 flex-1 overflow-y-auto">
          <div className="grid gap-1 p-1 @xl:h-full @xl:grid-cols-[17rem_minmax(0,1fr)] @xl:grid-rows-[minmax(20rem,1fr)_13rem_auto] @4xl:grid-cols-[17rem_minmax(0,1fr)_20rem] @4xl:grid-rows-[minmax(0,1fr)_auto]">
            {/* Watchlist */}
            <Panel title="Watchlist" className="flex h-80 min-h-0 flex-col @xl:h-auto">
              <Watchlist
                prices={prices}
                priceHistory={priceHistory}
                selectedTicker={selectedTicker}
                onSelectTicker={setSelectedTicker}
                refreshKey={watchlistKey}
              />
            </Panel>

            {/* Main chart */}
            <Panel title="Chart" className="flex h-80 min-h-0 min-w-0 flex-col @xl:h-auto">
              <MainChart
                ticker={selectedTicker}
                priceHistory={priceHistory}
              />
            </Panel>

            {/* Portfolio views: a row on tablets, a column on wide screens */}
            <div className="grid min-h-0 auto-rows-[13rem] gap-1 @xl:col-span-2 @xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_20rem] @4xl:col-span-1 @4xl:auto-rows-[minmax(0,1fr)] @4xl:grid-cols-1">
              <Panel title="Portfolio Heatmap" className="flex min-w-0 flex-col">
                <PortfolioHeatmap positions={portfolio.positions} prices={prices} />
              </Panel>
              <Panel title="P&L" className="flex min-w-0 flex-col">
                <PnlChart refreshKey={historyKey} />
              </Panel>
              <Panel title="Positions" className="min-w-0 overflow-auto">
                <PositionsTable positions={portfolio.positions} prices={prices} />
              </Panel>
            </div>

            {/* Trade bar */}
            <Panel title="Trade" className="flex flex-col @xl:col-span-2 @4xl:col-span-3">
              <TradeBar onTradeExecuted={refreshAfterTrade} />
            </Panel>
          </div>
        </div>

        {/* Chat sidebar */}
        <ChatPanel onDataRefresh={refreshAfterChat} />
      </div>
    </div>
  );
}
