import { DEFAULT_TICKERS, dollars, expect, test, type Fill } from "./fixtures";

const STARTING_CASH = 10_000;

test.describe("Fresh start", () => {
  test("shows the ten default tickers and $10,000", async ({ workstation }) => {
    await workstation.open();
    await workstation.expectWatchlist(DEFAULT_TICKERS);
    await expect(workstation.cash).toHaveText("Cash $10,000.00");
    await expect(workstation.totalValue).toHaveText("Portfolio $10,000.00");
    await expect(workstation.panel("Positions")).toContainText("No positions");
  });

  test("streams a price for every default ticker", async ({ workstation }) => {
    await workstation.open();
    await Promise.all(DEFAULT_TICKERS.map((ticker) => workstation.expectStreaming(ticker)));
  });
});

test.describe("Watchlist", () => {
  test("removes a default ticker and adds it back", async ({ page, workstation }) => {
    const others = DEFAULT_TICKERS.filter((ticker) => ticker !== "NFLX");
    await workstation.open();

    await workstation.removeTicker("NFLX");
    await workstation.expectWatchlist(others);
    await page.reload();
    await workstation.expectWatchlist(others);

    await workstation.addTicker("NFLX");
    await workstation.expectWatchlist([...others, "NFLX"]);
    await page.reload();
    await workstation.expectWatchlist([...others, "NFLX"]);
  });

  test("adds a ticker outside the defaults, which gets a price", async ({
    page,
    workstation,
  }) => {
    await workstation.open();
    await workstation.addTicker("PYPL");
    await workstation.expectWatchlist([...DEFAULT_TICKERS, "PYPL"]);
    await workstation.expectStreaming("PYPL");

    await workstation.removeTicker("PYPL");
    await workstation.expectWatchlist(DEFAULT_TICKERS);
    await page.reload();
    await workstation.expectWatchlist(DEFAULT_TICKERS);
  });
});

test.describe("Trading", () => {
  test("buying takes cash and opens a position", async ({ workstation }) => {
    await workstation.open();
    const { price } = await workstation.trade("BUY", "AAPL", 5);
    expect(price).toBeGreaterThan(0);

    await expect(workstation.cash).toHaveText(`Cash ${dollars(STARTING_CASH - 5 * price)}`);
    const cells = workstation.position("AAPL").getByRole("cell");
    await expect(cells.nth(1)).toHaveText("5");
    await expect(cells.nth(2)).toHaveText(`$${price.toFixed(2)}`);
  });

  test("selling returns cash and shrinks, then closes, the position", async ({
    workstation,
  }) => {
    await workstation.open();
    const bought = await workstation.trade("BUY", "AAPL", 5);
    let cash = STARTING_CASH - 5 * bought.price;
    await expect(workstation.cash).toHaveText(`Cash ${dollars(cash)}`);

    const some = await workstation.trade("SELL", "AAPL", 2);
    cash += 2 * some.price;
    await expect(workstation.cash).toHaveText(`Cash ${dollars(cash)}`);
    await expect(workstation.positionQuantity("AAPL")).toHaveText("3");

    const rest = await workstation.trade("SELL", "AAPL", 3);
    cash += 3 * rest.price;
    await expect(workstation.cash).toHaveText(`Cash ${dollars(cash)}`);
    await expect(workstation.position("AAPL")).toHaveCount(0);
    await expect(workstation.panel("Positions")).toContainText("No positions");
  });
});

test.describe("Portfolio visualization", () => {
  test("the heatmap is green for a profit and red for a loss", async ({
    app,
    request,
    workstation,
  }) => {
    for (const ticker of ["AAPL", "JPM"]) {
      const trade = { ticker, quantity: 5, side: "buy" };
      expect((await request.post("/api/portfolio/trade", { data: trade })).ok()).toBe(true);
    }
    // Move the costs, since nothing can make the simulated prices go a given way. The
    // distance is more than the simulator's largest jump, 5%.
    await app.sql("UPDATE positions SET avg_cost = avg_cost * 0.8 WHERE ticker = 'AAPL'");
    await app.sql("UPDATE positions SET avg_cost = avg_cost * 1.2 WHERE ticker = 'JPM'");
    await workstation.open();

    const tile = (ticker: string) =>
      workstation
        .panel("Portfolio Heatmap")
        .locator("g")
        .filter({ has: workstation.page.locator("> title", { hasText: `${ticker}: ` }) })
        .last();
    await expect(tile("AAPL").locator("title")).toHaveText(/P&L \+\d+\.\d%$/);
    await expect(tile("AAPL").locator("rect")).toHaveCSS("fill", /^rgba\(63, 185, 80, /);
    await expect(tile("JPM").locator("title")).toHaveText(/P&L -\d+\.\d%$/);
    await expect(tile("JPM").locator("rect")).toHaveCSS("fill", /^rgba\(248, 81, 73, /);
  });

  test("the P&L chart has a point for every snapshot", async ({ page, workstation }) => {
    const panel = workstation.panel("P&L");
    // The chart draws what the latest of these responses holds
    let snapshots = 0;
    page.on("response", async (res) => {
      if (new URL(res.url()).pathname !== "/api/portfolio/history") return;
      snapshots = (await res.json()).length;
    });
    const expectPoints = async (atLeast: number) => {
      await expect.poll(() => snapshots).toBeGreaterThanOrEqual(atLeast);
      // One path command per point: a move, then a line or curve to each of the others
      await expect
        .poll(async () => {
          const path = await panel.locator("path.recharts-line-curve").getAttribute("d");
          return path?.match(/[MLC]/g)?.length === snapshots;
        })
        .toBe(true);
    };

    // One snapshot is taken at startup and one with each trade
    await workstation.open();
    await expect(panel).toContainText("Waiting for data...");
    await workstation.trade("BUY", "AAPL", 1);
    await expectPoints(2);
    await workstation.trade("BUY", "NVDA", 1);
    await expectPoints(3);
  });
});

test.describe("AI chat", () => {
  test("a trade is executed and shown inline", async ({ workstation }) => {
    await workstation.open();
    const response = await workstation.say("buy 3 MSFT");
    const [trade]: Fill[] = response.trades;

    await expect(workstation.chat.getByText("buy 3 MSFT", { exact: true })).toBeVisible();
    await expect(
      workstation.chat.getByText("Buying 3 shares of MSFT for you.", { exact: true })
    ).toBeVisible();
    await expect(workstation.chat.getByText("Bought 3 MSFT", { exact: true })).toBeVisible();

    await expect(workstation.positionQuantity("MSFT")).toHaveText("3");
    await expect(workstation.cash).toHaveText(
      `Cash ${dollars(STARTING_CASH - 3 * trade.price)}`
    );
  });

  test("the panel collapses and expands", async ({ page, workstation }) => {
    await workstation.open();
    const title = page.getByRole("heading", { name: "AI Chat", exact: true });
    await expect(title).toBeVisible();
    await page.getByRole("button", { name: "Collapse chat", exact: true }).click();
    await expect(title).toBeHidden();
    await page.getByRole("button", { name: "Expand chat", exact: true }).click();
    await expect(title).toBeVisible();
  });
});

test("the price stream reconnects after the server goes away", async ({
  app,
  workstation,
}) => {
  await workstation.open();
  await workstation.expectStreaming("AAPL");

  await app.stop();
  await expect(workstation.connection).toHaveText("reconnecting");

  // No reload: the page has to recover by itself
  await app.resume();
  await expect(workstation.connection).toHaveText("connected");
  await workstation.expectStreaming("AAPL");
});

for (const [name, method] of [
  ["a container restart", "restart"],
  ["a new container on the same volume", "replace"],
] as const) {
  test(`data survives ${name}`, async ({ app, page, workstation }) => {
    await workstation.open();
    await workstation.removeTicker("NFLX");
    await workstation.addTicker("PYPL");
    const { price } = await workstation.trade("BUY", "AAPL", 5);
    await workstation.say("hello");
    const watchlist = [...DEFAULT_TICKERS.filter((ticker) => ticker !== "NFLX"), "PYPL"];

    await app[method]();
    await page.reload();

    await expect(workstation.connection).toHaveText("connected");
    await workstation.expectWatchlist(watchlist);
    await expect(workstation.cash).toHaveText(`Cash ${dollars(STARTING_CASH - 5 * price)}`);
    await expect(workstation.positionQuantity("AAPL")).toHaveText("5");
    await expect(workstation.chat.getByText("hello", { exact: true })).toBeVisible();
    await workstation.expectStreaming("PYPL");
  });
}
