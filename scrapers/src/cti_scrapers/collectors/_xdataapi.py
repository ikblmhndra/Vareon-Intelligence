"""Adapter xdataapi.io -- PENGGANTI twitterapi.io (berhenti 2026-12-19, semua panggilan dijawab
HTTP 410), dipilih per-scraper lewat opsi `provider` (lihat `_twitter.py`). Modul BUKAN scraper;
awalan `_` menandai helper internal paket.

Autentikasi: header `x-api-key` dengan kunci xdataapi.io SENDIRI (`credential="xdataapi"`,
`XDATAAPI__API_KEY`), dipasang `Runner`; modul ini tidak pernah memegang kunci. Kunci twitterapi.io
lama tidak dipakai di sini.

Perbedaan dari twitterapi.io yang dijembatani di sini (`GET /v1/tweets/search`):
  - parameter `q` + `product=Latest` (bukan `query` + `queryType`); operator pencarian X SAMA
    (`since_time:`, `since_id:`, `-filter:replies`), jadi `compile_query` dipakai bersama;
  - item SELALU di `data` (bukan `tweets`); halaman berikut lewat `next_cursor` saja (tidak ada
    `has_next_page`), halaman pertama tanpa `cursor`;
  - `created_at` ISO 8601 UTC (bukan "Mon May 11 13:00:57 +0000 2026");
  - penulis: `handle`/`avatar_url` (bukan `userName`/`profilePicture`); URL dan media ada di tweet
    itu sendiri (`urls`, `media`), bukan di `entities`/`extendedEntities`;
  - error: status HTTP + `error.code` di body (`{"error": {"code", "message"}}`).

Batas laju search: 9 panggilan/menit dengan kunci berbayar (6/menit dan 5/jam sebelum pembelian
pertama). Karena itu pencarian beberapa akun tetap digabung jadi SATU query `(from:a OR from:b ...)`
dan satu halaman diminta sebesar mungkin (`PAGE_SIZE`).
"""

from __future__ import annotations

import datetime
import time
from typing import Any

import httpx
from cti_scraper.base import ScrapeContext
from cti_scraper.errors import ParseError, RateLimited, TransientFetchError
from cti_scraper.ratelimit import parse_rate

from cti_scrapers.collectors._twitter import Tweet, TweetSearch
from cti_scrapers.collectors._twitterapi import compile_query

SEARCH_URL = "https://api.xdataapi.io/v1/tweets/search"
PAGE_SIZE = 50
"""`count` maksimum per halaman search."""
MAX_PAGES = 5
RATE_LIMIT_BACKOFF_S = 10.0
"""Jeda sebelum mengulang request yang kena 429 (search: 9 panggilan/menit)."""
RATE_LIMIT_RETRIES = 3


def _get_with_backoff(ctx: ScrapeContext, params: dict[str, str]) -> httpx.Response:
    """`ctx.http.get` yang menunggu dan mengulang kalau kena batas laju, sama seperti
    `_twitterapi._get_with_backoff`: 429 dari server (`TransientFetchError` "HTTP 429") ditunggu
    `RATE_LIMIT_BACKOFF_S`, budget lokal (`RateLimited`) ditunggu sampai jendelanya reset.
    Error transien lain (5xx, timeout) tetap urusan retry Runner."""
    for attempt in range(RATE_LIMIT_RETRIES + 1):
        try:
            return ctx.http.get(SEARCH_URL, params=params)
        except RateLimited:
            if attempt == RATE_LIMIT_RETRIES:
                raise
            _, window_s = parse_rate(ctx.meta.rate_limit)
            ctx.log.info(
                "xdataapi: budget lokal abis, menunggu jendela reset",
                attempt=attempt + 1,
                wait_s=window_s,
            )
            time.sleep(window_s)
        except TransientFetchError as e:
            if "HTTP 429" not in str(e) or attempt == RATE_LIMIT_RETRIES:
                raise
            ctx.log.info("xdataapi: kena 429, menunggu lalu mengulang", attempt=attempt + 1)
            time.sleep(RATE_LIMIT_BACKOFF_S)
    raise AssertionError("tak tercapai")  # pragma: no cover


def search(ctx: ScrapeContext, spec: TweetSearch, *, max_pages: int = MAX_PAGES) -> list[Tweet]:
    """Semua tweet hasil `spec` (terbaru dulu), sampai `max_pages` halaman."""
    return search_query(ctx, compile_query(spec), max_pages=max_pages)


def search_query(ctx: ScrapeContext, query: str, *, max_pages: int = MAX_PAGES) -> list[Tweet]:
    """Tweet hasil `query` mentah (sintaks pencarian X), terbaru dulu. Dipakai `search` dan
    `monitor_x` (kuerinya sendiri, per akun dengan `since_id`).

    Status selain 200 = `ParseError` dengan `error.code` dari body (401 `invalid_key`, 402
    `no_credits`, 400 `bad_request`, ...) -- BUKAN diam-diam nol tweet. 429 dan 5xx sudah jadi
    `TransientFetchError` di `ScraperHttpClient`."""
    params: dict[str, str] = {"q": query, "product": "Latest", "count": str(PAGE_SIZE)}
    tweets: list[Tweet] = []
    for _ in range(max_pages):
        resp = _get_with_backoff(ctx, params)
        if resp.status_code != 200:
            raise ParseError(f"xdataapi.io HTTP {resp.status_code}: {_error_summary(resp)}")
        try:
            payload = resp.json()
        except ValueError as e:
            raise ParseError(f"xdataapi.io: respons bukan JSON valid -- {e}") from e
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list):
            raise ParseError(f"xdataapi.io: 'data' bukan list -- {str(payload)[:200]}")
        tweets.extend(to_tweet(raw) for raw in data)
        next_cursor = payload.get("next_cursor")
        if not next_cursor:
            break
        params["cursor"] = str(next_cursor)
    return tweets


def _error_summary(resp: httpx.Response) -> str:
    """`error.code` + `error.message` dari body; teks mentah kalau bentuknya lain."""
    try:
        body = resp.json()
    except ValueError:
        return resp.text[:200]
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict) and err.get("code"):
        return f"{err['code']} -- {str(err.get('message', ''))[:200]}"
    return resp.text[:200]


def parse_created_at(raw: str) -> datetime.datetime | None:
    """ "2026-12-19T10:00:00Z" (ISO 8601, UTC) -> naif UTC."""
    try:
        parsed = datetime.datetime.fromisoformat(raw)
    except (ValueError, TypeError):
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(datetime.UTC).replace(tzinfo=None)
    return parsed


def to_tweet(raw: dict[str, Any]) -> Tweet:
    author = raw.get("author") or {}
    user = str(author.get("handle", ""))
    links = tuple(str(u) for u in raw.get("urls") or [] if u)
    # Gambar: `url` untuk foto, `preview_image_url` (gambar diam) untuk video/GIF -- padanan
    # `media_url_https` twitterapi.io.
    media = tuple(
        str(m.get("preview_image_url") or m.get("url"))
        for m in raw.get("media") or []
        if m.get("preview_image_url") or m.get("url")
    )
    return Tweet(
        id=str(raw["id"]),
        text=str(raw.get("text", "")),
        username=user,
        created_at=parse_created_at(raw.get("created_at", "")),
        url=str(raw.get("url") or f"https://x.com/{user or 'i'}/status/{raw['id']}"),
        links=links,
        is_reply=bool(raw.get("is_reply")),
        author_name=author.get("name") or None,
        author_avatar=author.get("avatar_url") or None,
        author_followers=int(author.get("followers") or 0) if "followers" in author else None,
        lang=raw.get("lang") or None,
        media_urls=media,
    )
