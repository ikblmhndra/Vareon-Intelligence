"""monitorX -- BESPOKE, subclass `BaseScraper` langsung. Nge-`yield`
`TweetJobItem` per tweet dari akun yang dipantau
(`monitored_accounts`, `credential="twitter"` lewat twitterapi.io), gantiin
`ScraperNews/monitorX.py`.

Bandingkan sama script lama:
- Auth twitterapi.io lewat header manual `X-API-Key` + `cfg['twitter']
  ['api_key']` -- di sini `meta.credential="twitter"` (Fase 4), scraper gak
  pernah pegang key-nya sendiri.
- Regex scan (`_scan_tweet`, `nlp.py:33-90 dan monitorX.py:95-127` --
  DUA salinan PERSIS keyword list yang sama) -- di sini
  `cti_enrich.stages.score.score_with_lists()` (Fase 5, SATU implementasi).
  Dipanggil `title=text, body=""` -- `_scan_tweet` lama emang single-pass
  (gak ada NER, gak import spacy sama sekali), setara title-pass `score()`.
  Efek samping konsolidasi: regex zero-day di sini ikut FIX bareng
  `nlp.py:421` (score.py pakai versi bener), padahal monitorX.py PUNYA regex
  zero-day sendiri yang beda lagi (`r"(zero|0).day"`, tanpa `\b`, titik-bukan-
  literal) -- bukan bug yang sama, tapi ilang begitu SATU implementasi dipakai.
- Validasi LLM (`articleValidator(text)`) -- TIDAK lagi di `fetch()`: scraper cuma meng-yield
  `TweetJobItem` (`notify=False`); sink menulis job `tweet` di `enrich_jobs` dan worker yang
  memanggil `cti_enrich.stages.classify.classify_tweet`. LLM yang down = job menunggu, bukan
  tweet yang disimpan tanpa verdict (dulu `classify()` gagal -> baris `tweets` tanpa field LLM).
- `state.json` (`load_state`/`save_state`, file lokal per-proses) -- gantiin
  `reference_data="tweet_last_seen_ids"` (MAX tweet_id per akun dari
  Postgres, di-resolve Runner SEBELUM `fetch()` -- state gak ilang kalau
  container di-restart, beda dari file lokal).
- Lockfile `/tmp/monitorX.lock` (cegah concurrent cron run) -- gak
  dibutuhin, `Runner` (Fase 3) udah nolak run konkuren per `scraper_id`
  lewat mekanisme sendiri.
- `time.sleep(5)`/`time.sleep(1)` manual antar-request -- `meta.rate_limit`
  (token bucket per-domain, Fase 3) yang urus, bukan sleep hardcode.
- Backoff 429 (Fase 10.G): free tier twitterapi.io ~1 request/5 dtk, sedangkan scraper ini satu
  query PER AKUN (18 akun berturut-turut) -> di staging tiap run kena `HTTP 429` dan gagal
  `fetch_error`. Sekarang lewat `_twitterapi._get_with_backoff` (tunggu 6 dtk, ulang maks 3x) --
  helper yang sama dengan `tweet_alerts`/`trending_cve`. Sengaja TIDAK dipindah ke lapisan sumber
  netral (`collectors/_twitter.py`): scraper ini bergantung pada `since_id` per akun dan field
  tambahan (avatar, followers, media) yang tak ada di `Tweet` netral.
- Pacing proaktif + `rate_limit` disamakan (Fase 10.G2, permintaan user "kasih delay biar gak kena
  rate limit"): dua bug ketemu di staging. (1) `rate_limit="15/minute"` beda dari 3 scraper lain
  yang mukul domain SAMA (`tweet_alerts_1h`/`tweet_alerts_30m`/`trending_cve`, semua "10/minute")
  -- melanggar invarian modul `cti_scraper.ratelimit` sendiri ("dua scraper yang mukul host sama
  harus berbagi budget yang sama"), jadi disamakan ke "10/minute". (2) 18 akun berturut-turut
  TANPA jeda menghabiskan budget lokal SEBELUM server sempat balas 429 sama sekali -- run selesai
  status `rate_limited` di akun pertama, backoff 429 gak pernah ke-trigger. Sekarang jeda `window_s
  / capacity` (dari `rate_limit` yang sama -- SATU sumber, bukan angka baru) DI ANTARA akun,
  proaktif sebelum limitnya abis, bukan cuma reaktif sesudahnya (itu tetap ada di
  `_get_with_backoff`, buat kasus limit tetap abis walau sudah dijeda -- concurrent run
  `tweet_alerts`/`trending_cve` di domain yang sama, di luar kendali loop akun ini).
- Opsi `provider` (2026-10-16): twitterapi.io (utama, perilaku di atas TIDAK berubah) atau X API resmi
  (cadangan, dipilih dari control plane seperti `tweet_alerts_*`). Pemicunya prod: kunci twitterapi.io
  ditolak (HTTP 401) sejak 2026-10-02 dan `monitor_x` -- satu-satunya scraper Twitter tanpa opsi ini --
  mati dua minggu, sementara `tweet_alerts_*`/`trending_cve` sudah pindah ke X resmi dan jalan terus.
  Di X resmi loop-nya sama (satu pencarian PER AKUN, jeda `rate_limit` antar akun) tapi lewat adapter
  bersama (`_twitter.search`): X resmi tidak punya `since_id` di `TweetSearch`, jadi tiap akun dibaca
  dengan jendela `_OFFICIAL_WINDOW` (2x jadwal, supaya satu run terlewat tidak menghilangkan tweet) lalu
  tweet yang id-nya <= `tweet_last_seen_ids` dibuang SEBELUM scan (tanpa itu tiap tweet di jendela
  yang tumpang-tindih diproses ulang). Baris yang disimpan tanpa nama/avatar/followers/media: X resmi
  hanya mengirim username (lihat `_x_official.py`).
- Opsi `provider=xdataapi` (2026-12-19): twitterapi.io berhenti hari itu (semua panggilan HTTP 410).
  xdataapi.io memakai kueri per akun yang SAMA dengan jalur twitterapi.io (`_account_query`, dengan
  `since_id`, jadi hanya tweet baru yang dibaca) lewat `_xdataapi.search_query`, dan tweet netralnya
  membawa nama, avatar, followers dan media penulis. Error API = `ParseError` (gagal keras).
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from datetime import date, datetime, timedelta
from functools import partial
from typing import Any

from cti_enrich.stages.score import ScoreResult, score_with_lists
from cti_scraper.base import BaseScraper, ScrapeContext, ScraperMeta
from cti_scraper.errors import ParseError
from cti_scraper.items import TweetJobItem
from cti_scraper.ratelimit import parse_rate

from cti_scrapers.collectors import _tweet_item, _twitterapi, _xdataapi
from cti_scrapers.collectors import _twitter as tw

_MAX_PAGES_PER_ACCOUNT = 3
_ACCOUNT_WIDE_ERRORS = frozenset({401, 402, 403})
_FIRST_RUN_WINDOW = timedelta(hours=3)
_OFFICIAL_WINDOW = timedelta(hours=6)
"""Jendela baca per akun di X resmi = 2x jadwal (`8 */3 * * *`), pola yang sama dengan `tweet_alerts_*`.
Tweet yang sama di hari UTC yang sama tidak ditagih dua kali oleh X, jadi tumpang-tindih murah."""

PROVIDER_OPTION = tw.provider_option(
    "twitterapi.io BERHENTI sejak 2026-12-19 (semua panggilan HTTP 410). xdataapi.io = "
    "penggantinya: kueri per akun sama, kunci sendiri (XDATAAPI__API_KEY); search maksimal 9 "
    "panggilan/menit. X resmi = CADANGAN pay-per-use: tiap tweet yang dibaca ditagih (sekitar "
    "$0,005; tweet yang sama di hari UTC yang sama tidak ditagih dua kali). Di X resmi tiap akun "
    "dibaca dengan jendela 6 jam dan tweet yang sudah tersimpan dilewati; barisnya tanpa nama, "
    "avatar, followers, dan media penulis (X hanya mengirim username). Pasang batas belanja di X "
    "Developer Console."
)

Candidate = tuple[str, str, Callable[[ScoreResult], TweetJobItem]]
"""`(tweet_id, teks, pembangun TweetJobItem)` satu tweet, apa pun sumbernya. Pembangun dipanggil sesudah
scan; dua sumber punya bentuk mentah berbeda (dict twitterapi.io vs `_twitter.Tweet`)."""


def _parse_created_at(raw: str) -> datetime | None:
    # "Mon May 11 13:00:57 +0000 2026"
    try:
        return datetime.strptime(raw, "%a %b %d %H:%M:%S +0000 %Y")
    except ValueError:
        return None


def _account_query(ctx: ScrapeContext, account: str, since_id: str | None) -> str:
    """Kueri satu akun, sama untuk twitterapi.io dan xdataapi.io (operator pencarian X)."""
    query = f"from:{account} -is:retweet -filter:replies"
    if since_id:
        query += f" since_id:{since_id}"
    else:
        since_time = ctx.now - _FIRST_RUN_WINDOW
        query += f" since_time:{int(since_time.timestamp())}"
    return query


def _fetch_tweets_for_account(
    ctx: ScrapeContext, account: str, since_id: str | None
) -> list[dict[str, Any]]:
    query = _account_query(ctx, account, since_id)
    params: dict[str, str] = {"query": query, "queryType": "Latest"}
    all_tweets: list[dict[str, Any]] = []
    next_cursor: str | None = None

    for _page in range(_MAX_PAGES_PER_ACCOUNT):
        if next_cursor:
            params["cursor"] = next_cursor
        resp = _twitterapi._get_with_backoff(ctx, params)
        if resp.status_code in _ACCOUNT_WIDE_ERRORS:
            # 401/402/403 = key ditolak / kredit habis: berlaku ke SEMUA akun, bukan satu akun.
            # Staging 2026-10-01: kredit twitterapi.io habis, 18 akun x 15 menit di-`break` diam-diam
            # di bawah -> 262 run/hari berstatus `empty` tanpa satu pesan error (kelihatan "gak ada
            # tweet baru"). Gagal keras, sama kayak `tweet_alerts_*`/`trending_cve` (`ParseError`).
            raise ParseError(f"twitterapi.io HTTP {resp.status_code}: {resp.text[:200]}")
        if resp.status_code != 200:
            # Port cek eksplisit `monitorX.py:280-281` -- `ScraperHttpClient`
            # gak auto-raise di 4xx (cuma 429/5xx, lihat http.py), dan
            # twitterapi.io balikin 401/dst dengan body `{"error": ...}`
            # yang KALAU gak dicek bakal ke-`.get("tweets", [])` jadi `[]`
            # diam-diam -- auth invalid keliatan kayak "gak ada tweet baru".
            ctx.log.warning(
                "monitor_x: API error",
                account=account,
                status=resp.status_code,
                body=resp.text[:200],
            )
            break
        data = resp.json()
        tweets = data.get("tweets", [])
        if tweets:
            all_tweets.extend(tweets)
        if data.get("has_next_page") and data.get("next_cursor"):
            next_cursor = data["next_cursor"]
        else:
            break

    return all_tweets


def _build_tweet_item(tweet: dict[str, Any], scan: ScoreResult) -> TweetJobItem:
    author = tweet.get("author", {})
    media_urls = [
        m["media_url_https"]
        for m in tweet.get("extendedEntities", {}).get("media", [])
        if m.get("media_url_https")
    ]
    return TweetJobItem(
        tweet_id=str(tweet["id"]),
        url=tweet.get("url", ""),
        text=tweet.get("text", ""),
        author_username=author.get("userName", ""),
        author_name=author.get("name"),
        author_avatar=author.get("profilePicture"),
        author_followers=int(author.get("followers", 0) or 0),
        posted_on=_parse_created_at(tweet.get("createdAt", "")),
        lang=tweet.get("lang", "en"),
        media_urls=media_urls,
        scan_results=_tweet_item.scan_results(scan),
        routing=_tweet_item.routing_fields(scan),
        notify=False,
    )


def _twitterapi_candidates(
    ctx: ScrapeContext, account: str, since_id: str | None
) -> list[Candidate]:
    raw_tweets = _fetch_tweets_for_account(ctx, account, since_id)
    raw_tweets.sort(key=lambda t: int(t["id"]))
    return [(str(t["id"]), t.get("text", ""), partial(_build_tweet_item, t)) for t in raw_tweets]


def _xdataapi_candidates(ctx: ScrapeContext, account: str, since_id: str | None) -> list[Candidate]:
    """xdataapi.io: kueri per akun yang sama dengan jalur twitterapi.io (`since_id` di kueri, jadi
    tidak ada saring ulang). `ParseError` kalau API menolak (kunci/kredit) -- tidak pernah "nol
    tweet" diam-diam. Terlama dulu."""
    query = _account_query(ctx, account, since_id)
    found = tw.by_id(_xdataapi.search_query(ctx, query, max_pages=_MAX_PAGES_PER_ACCOUNT))
    return [(t.id, t.text, partial(_tweet_item.tweet_job_item, t, notify=False)) for t in found]


def _official_candidates(ctx: ScrapeContext, account: str, since_id: str | None) -> list[Candidate]:
    """X resmi lewat adapter bersama. `ParseError` kalau API menolak (kunci/kredit/akses) -- tidak
    pernah "nol tweet" diam-diam. Terlama dulu, dan id <= `since_id` dibuang sebelum scan/LLM."""
    spec = tw.TweetSearch(since=ctx.now - _OFFICIAL_WINDOW, accounts=(account,))
    found = tw.by_id(tw.search(ctx, spec))
    if since_id:
        found = [t for t in found if int(t.id) > int(since_id)]
    return [(t.id, t.text, partial(_tweet_item.tweet_job_item, t, notify=False)) for t in found]


class MonitorX(BaseScraper):
    meta = ScraperMeta(
        id="monitor_x",
        added=date(2026, 9, 18),
        content_kind="social",
        source="X/Twitter Intel Monitor",
        source_url="https://x.com",
        # Rundeck asli: `0/3` jam (`docs/legacy/rundeck-jobs-map.json`). Dulu `*/15` -- 12x lebih sering,
        # kredit twitterapi.io (dibagi 4 scraper) habis ~3 jam sesudah kunci baru (staging 2026-10-01).
        # Menit 8 = offset hasil `spread()` lama, supaya gak numpuk bareng trending_cve (:00/:15/...).
        schedule="8 */3 * * *",
        rate_limit="10/minute",  # SAMA dengan tweet_alerts_1h/30m + trending_cve -- domain dibagi
        max_items=200,
        credential="twitter",
        options=(PROVIDER_OPTION,),
        reference_data=(
            "monitored_accounts",
            "tweet_last_seen_ids",
            "techstack",
            "threat_actor_groups",
            "monitored_people",
        ),
        tags=("migrated", "bespoke"),
        legacy_label=None,  # monitorX lama gak pernah push_job/label Telegram khusus
        legacy_script="monitorX",
    )

    def fetch(self, ctx: ScrapeContext) -> Iterator[TweetJobItem]:
        accounts: list[str] = ctx.reference["monitored_accounts"]
        if not accounts:
            ctx.log.warning("monitor_x: gak ada monitored_accounts aktif, skip run")
            return

        last_seen: dict[str, str] = ctx.reference["tweet_last_seen_ids"]
        techstack: list[str] = ctx.reference["techstack"]
        group_list: list[str] = ctx.reference["threat_actor_groups"]
        apac_people_list: list[str] = ctx.reference["monitored_people"]

        capacity, window_s = parse_rate(self.meta.rate_limit)
        account_delay_s = window_s / capacity
        """Jeda proaktif ANTAR akun -- spasi rata di dalam jendela rate limit, diturunkan dari
        `rate_limit` yang sama (bukan angka baru), supaya berubah otomatis kalau limit-nya diubah.
        Bukan pengganti `_get_with_backoff`: itu tetap jaring pengaman reaktif kalau limit tetap
        abis (run lain di domain sama, jam jatuh di kelipatan 15 menit yang sama)."""

        provider = ctx.options.get(tw.PROVIDER_KEY, tw.TWITTERAPI_IO)
        candidates_for = {
            tw.X_OFFICIAL: _official_candidates,
            tw.XDATAAPI: _xdataapi_candidates,
        }.get(provider, _twitterapi_candidates)

        found = 0
        for i, account in enumerate(accounts):
            if found >= self.meta.max_items:
                return
            if i > 0:
                time.sleep(account_delay_s)

            # `last_seen` berkunci lowercase (lihat `_resolve_tweet_last_seen_ids`); handle di
            # `monitored_accounts` yang diseed dari dump lama bisa saja bercampur huruf.
            candidates = candidates_for(ctx, account, last_seen.get(account.lower()))

            for _tweet_id, text, build in candidates:
                if found >= self.meta.max_items:
                    return

                scan = score_with_lists(
                    title=text,
                    body="",
                    techstack=techstack,
                    group_list=group_list,
                    apac_people_list=apac_people_list,
                )
                if scan.funding_keyword:
                    continue  # noise pendanaan, bukan sinyal TI -- port funding_status lama

                found += 1
                yield build(scan)
