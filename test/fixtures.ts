import { test as base, expect, type Locator, type Page } from "@playwright/test";
import { AppContainer } from "./docker";

export { expect };

export const DEFAULT_TICKERS = [
  "AAPL", "GOOGL", "MSFT", "AMZN", "TSLA", "NVDA", "META", "JPM", "V", "NFLX",
];

/** A price that has arrived: the UI shows "--" until then. */
export const PRICE = /^\d+\.\d{2}$/;

/** Every test gets its own app with a fresh database, which `page` and `request` use. */
export const test = base.extend<{ app: AppContainer; workstation: Workstation }>({
  app: async ({}, use, testInfo) => {
    const app = await AppContainer.start(testInfo.testId);
    await use(app);
    if (testInfo.status !== testInfo.expectedStatus) {
      await testInfo.attach("app.log", { body: await app.logs() });
    }
    await app.remove();
  },
  baseURL: async ({ app }, use) => use(app.url),
  workstation: async ({ page }, use) => use(new Workstation(page)),
});

export interface Fill {
  ticker: string;
  quantity: number;
  price: number;
}

/** Dollars as the header shows them: $9,050.00 */
export function dollars(amount: number): string {
  return amount.toLocaleString("en-US", { style: "currency", currency: "USD" });
}

/** The page, by the parts a user sees. All text matches are exact. */
export class Workstation {
  readonly cash: Locator;
  readonly totalValue: Locator;
  readonly connection: Locator;
  readonly tickers: Locator;
  readonly chat: Locator;

  constructor(readonly page: Page) {
    const header = page.getByRole("banner");
    this.cash = header.getByText(/^Cash \$/);
    this.totalValue = header.getByText(/^Portfolio \$/);
    this.connection = header.getByText(/^(connected|reconnecting|disconnected)$/);
    // First cell of each row that can be removed, which leaves out the table header
    this.tickers = this.panel("Watchlist").locator("tbody td:first-child");
    this.chat = page
      .locator("div")
      .filter({ has: page.getByRole("heading", { name: "AI Chat", exact: true }) })
      .filter({ has: page.getByPlaceholder("Message...", { exact: true }) })
      .last();
  }

  /** Open the app and wait until prices are streaming. */
  async open() {
    await this.page.goto("/");
    await expect(this.connection).toHaveText("connected");
  }

  panel(title: string): Locator {
    return this.page
      .locator("div")
      .filter({ has: this.page.locator("> h2").getByText(title, { exact: true }) })
      .last();
  }

  private row(panel: string, ticker: string): Locator {
    return this.panel(panel)
      .getByRole("row")
      .filter({ has: this.page.getByRole("cell", { name: ticker, exact: true }) });
  }

  watched(ticker: string): Locator {
    return this.row("Watchlist", ticker);
  }

  watchedPrice(ticker: string): Locator {
    return this.watched(ticker).getByRole("cell").nth(1);
  }

  /** Cells: ticker, quantity, average cost, price, P&L, percent */
  position(ticker: string): Locator {
    return this.row("Positions", ticker);
  }

  positionQuantity(ticker: string): Locator {
    return this.position(ticker).getByRole("cell").nth(1);
  }

  /** Expect exactly these tickers. SPEC.md does not say in which order (see fin-0up). */
  async expectWatchlist(tickers: string[]) {
    await expect
      .poll(async () => (await this.tickers.allInnerTexts()).sort())
      .toEqual([...tickers].sort());
  }

  /** Expect a price to arrive and then to move, which only the stream can do. */
  async expectStreaming(ticker: string) {
    const price = this.watchedPrice(ticker);
    await expect(price).toHaveText(PRICE);
    await expect(price).not.toHaveText(await price.innerText());
  }

  /** Do something and wait until the server has accepted it. Returns the response body. */
  private async accepted(method: string, path: string, action: () => Promise<void>) {
    const response = this.page.waitForResponse(
      (res) => res.request().method() === method && new URL(res.url()).pathname === path
    );
    await action();
    const res = await response;
    expect(res.status(), `${method} ${path}`).toBe(200);
    return res.json();
  }

  async addTicker(ticker: string) {
    await this.accepted("POST", "/api/watchlist", async () => {
      const input = this.page.getByPlaceholder("Add ticker", { exact: true });
      await input.fill(ticker);
      await input.press("Enter");
    });
  }

  async removeTicker(ticker: string) {
    await this.accepted("DELETE", `/api/watchlist/${ticker}`, () =>
      this.watched(ticker).getByTitle("Remove", { exact: true }).click()
    );
  }

  /** Trade with the trade bar and check its confirmation. */
  async trade(side: "BUY" | "SELL", ticker: string, quantity: number): Promise<Fill> {
    const fill: Fill = await this.accepted("POST", "/api/portfolio/trade", async () => {
      await this.page.getByPlaceholder("Ticker", { exact: true }).fill(ticker);
      await this.page.getByPlaceholder("Qty", { exact: true }).fill(String(quantity));
      await this.page.getByRole("button", { name: side, exact: true }).click();
    });
    await expect(
      this.page.getByText(`${side} ${quantity} ${ticker} @ $${fill.price.toFixed(2)}`, {
        exact: true,
      })
    ).toBeVisible();
    return fill;
  }

  /** Send a chat message. Returns the assistant's response. */
  async say(message: string) {
    return this.accepted("POST", "/api/chat", async () => {
      await this.chat.getByPlaceholder("Message...", { exact: true }).fill(message);
      await this.chat.getByRole("button", { name: "Send", exact: true }).click();
    });
  }
}
