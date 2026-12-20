"""Adapter xdataapi.io (`_xdataapi.py`), pengganti twitterapi.io (berhenti 2026-12-19, HTTP 410),
dan jalur `provider=xdataapi` di `tw.search` dan `monitor_x`.

Semua lewat transport HTTP palsu -- tidak ada panggilan ke api.xdataapi.io. Bentuk respons ditulis
mengikuti `GET /v1/tweets/search` di https://api.xdataapi.io/openapi.yaml (`data[]`, `next_cursor`,
error `{"error": {"code", "message"}}`); kecocokan dengan API sungguhan belum diverifikasi live.
"""

from __future__ import annotations

import datetime
from typing import Any

import httpx
import pytest
from cti_scraper.errors import ParseError, TransientFetchError
from cti_scraper.options import credential_for, resolve_options
from cti_scrapers.collectors import _twitter as tw
from cti_scrapers.collectors import _twitterapi
from cti_scrapers.collectors import _xdataapi as xd
from cti_scrapers.collectors.trending_cve import TrendingCve
from cti_scrapers.collectors.tweet_alerts import TweetAlerts1h
from cti_scrapers.feeds.monitor_x import MonitorX

from tests.unit.scraper_helpers import json_response, make_ctx

XDATAAPI = {"provider": "xdataapi"}
SINCE = datetime.datetime(2026, 9, 26, 10, 0, 0)


def tweet(tid: int, text: str, handle: str = "blackorbird", **over: Any) -> dict[str, Any]:
    base = {
        "id": str(tid),
        "text": text,
        "url": f"https://x.com/{handle}/status/{tid}",
        "created_at": "2026-09-26T10:00:00Z",
        "collected_at": "2026-09-26T10:05:00Z",
        "author_id": "42",
        "author": {"id": "42", "handle": handle, "name": "Black Orbird", "followers": 1200},
        "lang": "en",
    }
    return {**base, **over}


def page(tweets: list[dict[str, Any]], next_cursor: str | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {
        "data": tweets,
        "items": len(tweets),
        "credits_charged": len(tweets),
        "balance_remaining": 900,
        "cache": "miss",
        "request_id": "00000000-0000-0000-0000-000000000000",
    }
    if next_cursor:
        body["next_cursor"] = next_cursor
    return body


class Api:
    """Transport palsu: giliran respons per panggilan, mencatat semua request."""

    def __init__(self, *responses: httpx.Response | dict[str, Any]) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        r = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        return r if isinstance(r, httpx.Response) else json_response(r)

    @property
    def params(self) -> list[dict[str, str]]:
        return [dict(r.url.params) for r in self.requests]


@pytest.fixture(autouse=True)
def _sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    slept: list[float] = []
    monkeypatch.setattr(xd.time, "sleep", slept.append)
    return slept


def search(api: Api, spec: tw.TweetSearch | None = None) -> list[tw.Tweet]:
    ctx = make_ctx(TweetAlerts1h, api, options=XDATAAPI)
    return xd.search(ctx, spec or tw.TweetSearch(since=SINCE, accounts=("blackorbird",)))


# --- query & parameter ------------------------------------------------------------------


def test_the_query_is_the_same_as_on_twitterapi_io() -> None:
    spec = tw.TweetSearch(since=SINCE, accounts=("a", "B"), exclude_quotes=True)

    assert xd.compile_query(spec) == _twitterapi.compile_query(spec)


def test_request_targets_v1_search_with_q_latest_and_a_full_page() -> None:
    api = Api(page([]))

    search(api)

    [req] = api.requests
    assert (req.url.host, req.url.path) == ("api.xdataapi.io", "/v1/tweets/search")
    p = api.params[0]
    assert p["q"].startswith("(from:blackorbird) -is:retweet -filter:replies")
    assert (p["product"], p["count"]) == ("Latest", "50")
    assert "cursor" not in p  # halaman pertama tanpa cursor


# --- bentuk respons -> Tweet --------------------------------------------------------------


def test_a_tweet_becomes_a_neutral_tweet() -> None:
    media = [
        {"type": "photo", "url": "https://pbs.twimg.com/media/a.jpg"},
        {
            "type": "video",
            "url": "https://video.twimg.com/v.mp4",
            "preview_image_url": "https://pbs.twimg.com/thumb/v.jpg",
        },
    ]
    raw = tweet(
        7,
        "halo dunia",
        urls=["https://blog.example/p"],
        media=media,
        author={"handle": "blackorbird", "name": "BO", "avatar_url": "https://a/x.jpg"},
    )

    [t] = search(Api(page([raw])))

    assert t == tw.Tweet(
        id="7",
        text="halo dunia",
        username="blackorbird",
        created_at=datetime.datetime(2026, 9, 26, 10, 0, 0),
        url="https://x.com/blackorbird/status/7",
        links=("https://blog.example/p",),
        is_reply=False,
        author_name="BO",
        author_avatar="https://a/x.jpg",
        author_followers=None,  # tidak dikirim -> None, bukan 0
        lang="en",
        media_urls=("https://pbs.twimg.com/media/a.jpg", "https://pbs.twimg.com/thumb/v.jpg"),
    )


def test_created_at_with_an_offset_becomes_naive_utc() -> None:
    assert xd.parse_created_at("2026-09-26T12:00:00+02:00") == datetime.datetime(2026, 9, 26, 10)
    assert xd.parse_created_at("bukan tanggal") is None


def test_a_tweet_without_url_or_author_gets_the_i_status_url() -> None:
    raw = {"id": "9", "text": "x", "created_at": "2026-09-26T10:00:00Z", "is_reply": True}

    [t] = search(Api(page([raw])))

    assert (t.url, t.username, t.is_reply) == ("https://x.com/i/status/9", "", True)


# --- halaman ------------------------------------------------------------------------------


def test_pages_follow_next_cursor_until_it_is_absent() -> None:
    api = Api(page([tweet(3, "c")], next_cursor="C1"), page([tweet(2, "b")]))

    tweets = search(api)

    assert [t.id for t in tweets] == ["3", "2"]
    assert [p.get("cursor") for p in api.params] == [None, "C1"]


def test_pages_stop_at_max_pages() -> None:
    api = Api(page([tweet(1, "a")], next_cursor="C"))

    ctx = make_ctx(TweetAlerts1h, api, options=XDATAAPI)
    xd.search(ctx, tw.TweetSearch(since=SINCE), max_pages=2)

    assert len(api.requests) == 2


# --- error ------------------------------------------------------------------------------------


def test_an_api_error_fails_loudly_with_the_error_code_instead_of_zero_tweets() -> None:
    body = {"error": {"code": "no_credits", "message": "Balance is 0."}, "request_id": "r"}

    with pytest.raises(ParseError, match="HTTP 402: no_credits"):
        search(Api(httpx.Response(402, json=body)))


def test_an_unexpected_body_is_a_parse_error() -> None:
    with pytest.raises(ParseError, match="bukan JSON"):
        search(Api(httpx.Response(200, content=b"<html>")))
    with pytest.raises(ParseError, match="bukan list"):
        search(Api({"tweets": []}))  # bentuk twitterapi.io


def test_a_429_waits_and_retries(_sleep: list[float]) -> None:
    api = Api(httpx.Response(429, json={"error": {"code": "rate_limited"}}), page([tweet(1, "a")]))

    [t] = search(api)

    assert t.id == "1"
    assert _sleep == [xd.RATE_LIMIT_BACKOFF_S]


def test_a_persistent_429_gives_up_with_the_transient_error(_sleep: list[float]) -> None:
    api = Api(httpx.Response(429, json={"error": {"code": "rate_limited"}}))

    with pytest.raises(TransientFetchError, match="HTTP 429"):
        search(api)
    assert len(api.requests) == xd.RATE_LIMIT_RETRIES + 1


# --- pemilihan sumber -----------------------------------------------------------------------------


def test_xdataapi_is_used_only_when_chosen_and_brings_its_own_credential() -> None:
    api = Api(page([]))
    tw.search(make_ctx(TweetAlerts1h, api, options=XDATAAPI), tw.TweetSearch(since=SINCE))
    assert api.requests[0].url.host == "api.xdataapi.io"

    for cls in (TweetAlerts1h, TrendingCve, MonitorX):
        assert resolve_options(cls.meta) == {"provider": "twitterapi_io"}  # default tidak berubah
        assert credential_for(cls.meta, resolve_options(cls.meta, XDATAAPI)) == "xdataapi"


# --- monitor_x --------------------------------------------------------------------------------


def monitor_reference(last_seen: dict[str, str] | None = None) -> dict[str, Any]:
    return {
        "monitored_accounts": ["akun_a", "akun_b"],
        "tweet_last_seen_ids": last_seen or {},
        "techstack": [],
        "threat_actor_groups": [],
        "monitored_people": [],
    }


class AccountApi:
    """xdataapi.io palsu untuk `monitor_x`: balas dengan tweet akun yang ada di `from:<akun>`."""

    def __init__(self, tweets_by_account: dict[str, list[dict[str, Any]]]) -> None:
        self.tweets_by_account = tweets_by_account
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        account = request.url.params["q"].split("from:")[1].split(" ")[0]
        return json_response(page(self.tweets_by_account.get(account, [])))


def test_monitor_x_sends_the_twitterapi_io_query_per_account_with_since_id() -> None:
    api = AccountApi({"akun_a": [tweet(200, "Ransomware hits a bank", "akun_a")], "akun_b": []})
    ctx = make_ctx(MonitorX, api, reference=monitor_reference({"akun_a": "150"}), options=XDATAAPI)

    items = list(MonitorX().fetch(ctx))

    assert {r.url.host for r in api.requests} == {"api.xdataapi.io"}
    queries = [r.url.params["q"] for r in api.requests]
    assert queries[0] == "from:akun_a -is:retweet -filter:replies since_id:150"
    assert queries[1].startswith("from:akun_b -is:retweet -filter:replies since_time:")
    [item] = items
    assert (item.tweet_id, item.author_username, item.notify) == ("200", "akun_a", False)
    assert (item.author_name, item.author_followers) == ("Black Orbird", 1200)
    assert set(item.scan_results) >= {"apac_indicator", "cve_list", "ot_status"}


def test_monitor_x_fails_the_run_when_the_key_is_rejected() -> None:
    body = {"error": {"code": "invalid_key", "message": "Unknown key."}, "request_id": "r"}
    api = Api(httpx.Response(401, json=body))
    ctx = make_ctx(MonitorX, api, reference=monitor_reference(), options=XDATAAPI)

    with pytest.raises(ParseError, match="invalid_key"):
        list(MonitorX().fetch(ctx))
