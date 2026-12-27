import { describe, it, expect, vi, afterEach } from "vitest";
import { api } from "@/lib/api";

function respond(status: number, body: string) {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(body, { status })));
}

const trade = () => api.trade({ ticker: "AAPL", quantity: 1, side: "buy" });

describe("API errors", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("uses the detail text", async () => {
    respond(400, JSON.stringify({ detail: "Insufficient cash: need $5.00, have $1.00" }));
    await expect(trade()).rejects.toThrow(/^Insufficient cash: need \$5\.00, have \$1\.00$/);
  });

  it("reads validation errors, naming the field if there is one", async () => {
    respond(
      422,
      JSON.stringify({
        detail: [
          { type: "float_type", loc: ["body", "quantity"], msg: "Input should be a valid number" },
          { type: "json_invalid", loc: ["body", 12], msg: "JSON decode error" },
        ],
      })
    );
    await expect(trade()).rejects.toThrow(
      /^quantity: Input should be a valid number; JSON decode error$/
    );
  });

  it.each([
    ["a page that is not JSON", "<html>Bad gateway</html>"],
    ["JSON without a detail", '{"error": {"code": 7}}'],
    ["an empty body", ""],
    ["null", "null"],
  ])("does not show the raw body of %s", async (_, body) => {
    respond(502, body);
    await expect(trade()).rejects.toThrow(/^Request failed \(HTTP 502\)$/);
  });

  it("loads the chat history", async () => {
    respond(200, "[]");
    await expect(api.getChatHistory()).resolves.toEqual([]);
    expect(fetch).toHaveBeenCalledWith("/api/chat/history", expect.anything());
  });
});
