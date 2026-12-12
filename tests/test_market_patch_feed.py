# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from poe2brain import http, mcp_server
from poe2brain.cli import app
from poe2brain.config import DEFAULT_LEAGUE
from poe2brain.knowledge import patch_feed
from poe2brain.trade.economy import EconomyService
from poe2brain.trade.economy_sources import _build_league_snapshot


@pytest.fixture(autouse=True)
def isolated_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("POE2BRAIN_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("POE2BRAIN_NO_UPDATE_CHECK", "1")
    monkeypatch.setenv("POE2BRAIN_NO_AUTO_UPDATE", "1")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(http, "DEFAULT_GGG_RATE_LIMITER", http.GGGRateLimiter())


def _cli(*args: str) -> dict:
    res = CliRunner().invoke(app, [*args, "--json"])
    assert res.exit_code == 0, res.stdout
    return json.loads(res.stdout)


def test_price_history_sources_and_gaps(monkeypatch: pytest.MonkeyPatch) -> None:
    stamp = "2026-12-11T20:00:00Z"
    items = [
        {"ItemId": 1, "ApiId": "exalted", "Text": "Exalted Orb"},
        {"ItemId": 2, "ApiId": "divine", "Text": "Divine Orb"},
        {"ItemId": 3, "ApiId": "chaos", "Text": "Chaos Orb"},
        {"ItemId": 4, "CategoryApiId": "accessory", "Text": "Headhunter"},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        prefix = f"/poe2/Leagues/{DEFAULT_LEAGUE}/"
        assert request.url.path.startswith(prefix)
        path = request.url.path.removeprefix(prefix)
        if path.startswith("Currencies/Pairs/"):
            assert request.url.params["limit"] == "48"
            assert path in {"Currencies/Pairs/22/21/History", "Currencies/Pairs/23/21/History"}
            rows = [{"Time": stamp, "RelativePrice": 123, "Quantity": 7}] if "/22/" in path else []
            return httpx.Response(200, json={"History": rows})
        if path.startswith("Currencies/"):
            cid = {"divine": 22, "exalted": 21, "chaos": 23}[path.split("/")[1]]
            return httpx.Response(200, json={"CurrencyItemId": cid})
        assert request.url.params["logCount"] == "48"
        assert path in {"Items/1/History", "Items/3/History", "Items/4/History"}
        return httpx.Response(
            200,
            json={
                "PriceHistory": [
                    {"Time": stamp, "Price": 5},
                    {"Time": "2026-12-11T19:00:00Z", "Price": 0},
                    {"Time": "2026-12-04T19:00:00Z", "Price": 9},
                ]
            },
        )

    client = http.Poe2HttpClient(sync_transport=httpx.MockTransport(handler))
    now = datetime.fromisoformat(stamp).timestamp()
    svc = EconomyService(client=client, now_fn=lambda: now)
    svc._snapshots[DEFAULT_LEAGUE] = _build_league_snapshot(
        league=DEFAULT_LEAGUE, fetched_at=now, scout_refs=[], scout_items=items, ninja_payloads={}
    )
    monkeypatch.setattr(mcp_server, "get_economy_service", lambda: svc)
    try:
        pair = mcp_server.poe2_currency_price("Divine Orb", league="sc", history=True, days=2)
        assert pair["league"] == DEFAULT_LEAGUE
        assert pair["reference_rates"] == {"exalted": 1.0}
        assert pair["source"] == "poe2scout_pair_history"
        assert pair["history"] == [{"timestamp": stamp, "price_exalted": 123, "quantity": 7}]
        assert _cli("econ", "history", "div", "--days", "2")["history"] == pair["history"]
        item = _cli("econ", "history", "Headhunter", "--days", "2")
        assert item["source"] == "poe2scout_item_history"
        assert len(item["history"]) == 2
        assert item["history"][0] == {"timestamp": stamp, "price_exalted": 5, "quantity": None}
        assert item["history"][1]["price_exalted"] is None
        derived = mcp_server.poe2_currency_price("chaos", history=True, days=2)
        assert derived["source"] == item["source"]
        assert derived["history"] == item["history"]
        base = mcp_server.poe2_currency_price("Exalted Orb", history=True, days=2)
        assert base["history"][0]["price_exalted"] == 1.0
        assert base["history"][1]["price_exalted"] is None
        assert mcp_server.poe2_currency_price("divine", history=True, days=0)["error"]
        assert mcp_server.poe2_currency_price("no such item", history=True)["error"]
    finally:
        client.close()


def test_rate_limits_across_processes_and_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _cli("econ", "rate-limits")["rate_limits"] == []
    assert "rate_limits" not in mcp_server.poe2_status()
    now = 1800000000
    monkeypatch.setattr(http.time, "time", lambda: now)
    limiter = http.GGGRateLimiter(clock=lambda: now)
    monkeypatch.setattr(http, "DEFAULT_GGG_RATE_LIMITER", limiter)
    limiter.update_from_headers(
        {"X-Rate-Limit-Ip": "5:10:60,15:60:120", "X-Rate-Limit-Ip-State": "2:10:0,14:60:0"},
        url="https://www.pathofexile.com/api/trade2/search/poe2/Test",
    )
    limiter.update_from_headers(
        {"X-Rate-Limit-Ip": "3:20:60", "X-Rate-Limit-Ip-State": "3:20:0", "Retry-After": "25"},
        url="https://api.pathofexile.com/some/path",
    )
    rows = mcp_server.poe2_status(rate_limits=True)["rate_limits"]
    assert len(rows) == 2
    blocked, search = rows
    assert search["host"] == "www.pathofexile.com"
    assert search["bucket"] == "trade-search-request-limit"
    assert search["remaining"] == 1
    assert datetime.fromisoformat(search["next_available_at"]).timestamp() == now
    assert blocked["host"] == "api.pathofexile.com"
    assert blocked["remaining"] == 0
    assert datetime.fromisoformat(blocked["next_available_at"]).timestamp() == now + 26
    now += 1
    limiter.record_request(search["bucket"])
    assert limiter.inspect_limits()[1]["remaining"] == 0
    # New process, same cache. Inspection must neither wait nor spend requests.
    monkeypatch.setattr(http, "DEFAULT_GGG_RATE_LIMITER", http.GGGRateLimiter())
    assert _cli("econ", "rate-limits")["rate_limits"][0] == blocked
    now += 27
    assert _cli("econ", "rate-limits")["rate_limits"][0]["remaining"] == 3


def test_rate_limit_unknown_state_and_ban() -> None:
    limiter = http.DEFAULT_GGG_RATE_LIMITER
    url = "https://www.pathofexile.com/api/trade2/fetch/test"
    limiter.update_from_headers({"X-Rate-Limit-Ip": "8:10:60"}, url=url)
    assert limiter.inspect_limits()[0]["remaining"] is None
    limiter.update_from_headers(
        {"X-Rate-Limit-Ip": "8:10:60", "X-Rate-Limit-Ip-State": "2:10:20"}, url=url
    )
    row = limiter.inspect_limits()[0]
    assert row["remaining"] == 0
    assert row["windows"][0]["remaining"] == 6
    delay = datetime.fromisoformat(row["next_available_at"]) - datetime.fromisoformat(
        row["observed_at"]
    )
    assert delay.total_seconds() == pytest.approx(21, abs=0.1)


def test_official_patch_feed_and_search(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls = []
    listing = "/forum/view-forum/2212"
    pages = {
        listing: """
            <tr><td><a href="/forum/view-thread/500">1.0.0b Hotfix 2</a>
            <span class="post_date">Dec 12, 2026, 8:01:20 PM</span></td></tr>
            <tr><td><a href="/forum/view-thread/499">1.0.0a Patch Notes</a>
            <time datetime="2026-12-11T09:12:44Z"></time></td></tr>
            <tr><td><a href="/forum/view-thread/201">Read this first</a></td></tr>
            <a href="/forum/view-forum/2212/page/2">Next</a>""",
        f"{listing}/page/2": """
            <tr><td><a href="/forum/view-thread/498">1.0.0 Patch Notes</a>
            <span class="post_date">Dec 10, 2026</span></td></tr>
            <tr><td><a href="/forum/view-thread/497">0.5.5 Hotfix</a>
            <span class="post_date">Nov 20, 2026</span></td><td>Dec 12, 2026</td></tr>""",
        "/forum/view-thread/500": """
            <div class="content"><ul><li>Fixed <b>Freezing Trap</b> &amp; its tooltip.</li>
            <li>Unrelated fix.</li></ul></div><div class="content">Freezing Trap reply</div>""",
        "/forum/view-thread/499": """
            <div class="content">Changed Frost Wall.</div>
            <div class="content">Freezing Trap reply</div>""",
        "/forum/view-thread/498": """
            <div class="content"><div>Skills</div><br/>Added Freezing Trap.</div>""",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "www.pathofexile.com"
        calls.append(request.url.path)
        return httpx.Response(200, text=pages[request.url.path])

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        patch_feed, "Poe2HttpClient", lambda: http.Poe2HttpClient(sync_transport=transport)
    )
    since = "2026-12-10"
    feed = _cli("wiki", "patches", "--since", since)
    assert [r["patch"] for r in feed["results"]] == ["1.0.0b", "1.0.0a", "1.0.0"]
    assert calls == [listing, f"{listing}/page/2"]
    search = _cli("wiki", "patches", "--since", since, "freezing trap")
    assert search["count"] == 2
    first, second = search["results"]
    assert first["kind"] == "hotfix"
    assert first["date"] == "2026-12-12"
    assert first["url"] == "https://www.pathofexile.com/forum/view-thread/500"
    assert first["changes"] == ["Fixed Freezing Trap & its tooltip."]
    assert second["changes"] == ["Added Freezing Trap."]
    assert second["date"] == since
    assert (tmp_path / "patch_feed" / "notes.sqlite").is_file()
    version = mcp_server.poe2_search_knowledge("1.0.0a", patch_feed=True, since=since)
    assert version["count"] == 1
    assert version["results"][0]["changes"] == ["Changed Frost Wall."]
    assert len(calls) == 5
    alias = mcp_server.poe2_search_knowledge("急冻陷阱", patch_feed=True, since=since)
    assert alias["results"] == search["results"]
    newer = mcp_server.poe2_search_knowledge("Freezing Trap", patch_feed=True, since="2026-12-11")
    assert newer["results"] == [first]
    assert mcp_server.poe2_search_knowledge(patch_feed=True, since="2026-02-30")["error"]
    assert len(calls) == 5
