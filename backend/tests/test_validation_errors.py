"""Tests for the 422 answer to request bodies of the wrong shape."""

import pytest


async def post(client, path, body):
    # Sent as raw text: Python's JSON parser accepts NaN, but httpx won't send it.
    return await client.post(
        path, content=body, headers={"Content-Type": "application/json"}
    )


@pytest.mark.parametrize(
    "path, body, loc",
    [
        ("/api/portfolio/trade", '{"quantity": NaN, "side": "buy"}', "ticker"),
        ("/api/portfolio/trade", '{"quantity": Infinity, "side": "buy"}', "ticker"),
        ("/api/portfolio/trade", '{"quantity": -Infinity, "side": "buy"}', "ticker"),
        ("/api/portfolio/trade", '{"quantity": 1e999, "side": "buy"}', "ticker"),
        ("/api/watchlist", '{"ticker": NaN}', "ticker"),
        ("/api/chat", '{"message": NaN}', "message"),
        ("/api/portfolio/trade", r'{"quantity": 1, "side": "\ud800"}', "ticker"),
    ],
)
async def test_unserialisable_input_gives_422(client, path, body, loc):
    resp = await post(client, path, body)
    assert resp.status_code == 422
    assert [e["loc"] for e in resp.json()["detail"]] == [["body", loc]]


async def test_error_format(client):
    resp = await post(client, "/api/watchlist", "{}")
    assert resp.status_code == 422
    assert resp.json() == {
        "detail": [{"type": "missing", "loc": ["body", "ticker"], "msg": "Field required"}]
    }


async def test_malformed_json(client):
    resp = await post(client, "/api/watchlist", "{bad")
    assert resp.status_code == 422
    assert [e["type"] for e in resp.json()["detail"]] == ["json_invalid"]
