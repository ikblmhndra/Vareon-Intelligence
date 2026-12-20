# Architecture

How Vareon Intelligence moves data from ~95 sources to the analyst's screen and to Telegram. It covers the
runtime topology, the three main data flows, who reads and writes which store, the code path to read for each
flow, and the design decisions and open risks a reviewer should know about.

Everything here was read from the code at `e44d4bc` (2026-10-10). Code references name the file and the
symbol, not line numbers, so they survive edits. When the code changes, update this file.

Related: `CLAUDE.md` (commands and conventions), `docs/CVE_TRACKER_FLOW.md` (CVE Tracker in depth),
`docs/ADDING_A_SCRAPER.md`, `docs/CI_CD.md`.

## 1. Overview

The system is a one-way pipeline glued together by **Celery on Redis**, with **Postgres** as the only durable
store.

1. **Ingest.** Scrapers (RSS, HTML, APIs, X/Twitter, GitHub) run on a cron schedule and yield typed items.
2. **Enrich.** Articles go through an NLP + LLM pipeline: classification, full text, summary, IOCs, MITRE
   ATT&CK TTPs, threat actor / country / industry scoring.
3. **Serve and alert.** FastAPI serves the data to a Next.js UI. Telegram receives routed alerts, and
   Microsoft Graph sends mail (newsletter, CVE).

Ingest is fast (seconds per run). Enrichment is slow (~10-13 s plus LLM time per article). The two halves
therefore run on different queues and worker images, with backpressure between them (section 3.1).

## 2. Components and runtime topology

### Workspace packages

| Package | Path | Role |
|---|---|---|
| `cti-core` | `packages/cti-core` | Settings, SQLAlchemy models and repositories, LLM client, IOC extractor, CVE mirror and promotion. Every other package depends on it. |
| `cti-scraper` | `packages/cti-scraper` | Scraper framework: `BaseScraper`, `ScraperMeta`, registry, `Runner`, dedup, sinks, rate limiting, CLI. |
| `cti-scrapers` | `scrapers/` | The scraper plugins: `feeds/` (one file per source) and `collectors/` (bespoke). Auto-discovered. |
| `cti-enrich` | `packages/cti-enrich` | Enrichment pipeline and its stages. The `nlp` extra (spaCy, sumy) is installed only in the `worker-nlp` image. |
| `cti-alerts` | `packages/cti-alerts` | Telegram and Microsoft Graph mail. |
| `cti-api` | `apps/api` | FastAPI: thin `routers/` → `services/` → `cti_core` repositories. |
| `cti-worker` | `apps/worker` | Celery app, tasks, beat. **Depends on `cti-api`** (section 7, note 6). |
| web | `apps/web` | Next.js 16 App Router UI. Never calls `cti-api` from the browser directly. |

### Compose services

| Service | Command / queues | Notes |
|---|---|---|
| `postgres`, `redis` | | Redis runs with AOF (`--appendonly yes`). |
| `migrate` | `alembic upgrade head` | The only process that migrates. API and workers never do. |
| `api` | uvicorn, several processes | `lifespan` bootstraps reference rows under a Postgres advisory lock. |
| `worker` | `-Q scrape.rss,scrape.api,notify,maintenance` | Light scrapers, notifications, periodic maintenance. |
| `worker-cve` | `-Q cve -c 1` | CVE ingest (`cve.mirror_sync`, `cve.mirror_reconcile`, `cve.mirror_purge`, `cve.promote_entry`), isolated so long scraper runs cannot starve it. |
| `worker-browser` | `-Q scrape.browser` | Scrapers with `runtime="browser"` (Playwright/Chromium). |
| `worker-nlp` | `-Q enrich` | Enrichment. Image includes spaCy and sumy. |
| `beat` | `python -m cti_worker.beat_main` | Singleton: holds a Redis lock (`cti:beat:lock`) and renews it. |
| `web`, `nginx` | | Next.js server and the TLS reverse proxy. |

One Celery app (`cti_worker.celery_app`) serves every worker. The `-Q` flag picks the role. Tasks use
`acks_late`.

## 3. Data flows

### 3.1 Scrape → enrich → alert

```mermaid
flowchart LR
  beat["beat<br/>build_beat_schedule"] -->|"cron tick<br/>expires after 1 interval"| q["scrape.rss / scrape.api / scrape.browser<br/>queue_for(meta)"]
  q --> run["scrape.run → Runner.execute<br/>scraper_runs row"]
  run -->|per yielded item| dedup{"scraper_seen<br/>reserve lease"}
  dedup -->|duplicate / lease held| drop((drop))
  dedup -->|reserved| sink{"sink by item type"}
  sink -->|non-article items| direct["direct-write sinks<br/>ransomware, CVE, PoC, IOC feed,<br/>tweets, notices"]
  sink -->|ArticleItem| bp{"LLEN enrich<br/>≥ max depth?"}
  bp -->|full: release lease,<br/>run = backpressure| run
  bp -->|send_task| enrich["enrich.article<br/>(worker-nlp)"]
  enrich --> story["fetch text + story resolver<br/>(STORY__ENABLED)"]
  story --> cls{"relevance known without the LLM?<br/>Tier 0, story inheritance, gate"}
  cls -->|"no: LLM needed"| job[("enrich_jobs<br/>kind classify")]
  job -.->|"enrich.llm_dispatch (1 min,<br/>circuit breaker)"| llm["enrich.llm"]
  llm -->|related_cyber false| rej[("rejected_articles")]
  cls -->|"no (not cyber)"| rej
  cls -->|yes| stages["summarize → IOCs<br/>→ Tier 1 → score → route"]
  llm -->|related_cyber true| stages
  stages --> persist[("articles + IOCs<br/>commit")]
  persist -->|after commit| tg(("Telegram topics"))
  persist -.->|"TTP LLM applies"| tjob[("enrich_jobs<br/>kind ttp")]
  tjob -.-> llm
```

**Scheduling.** `cti_worker.beat.build_beat_schedule` runs once, at import. It reads the scraper registry and
the `scraper_config` rows, skips scrapers that are disabled or superseded (`cti_scraper.supersede.
effective_enabled`), and adds one `scrape.run` entry per scraper. The queue comes from
`cti_scraper.queues.queue_for`: `scrape.browser` for `runtime="browser"`, `scrape.api` for scrapers with a
`credential`, `scrape.rss` otherwise. Each tick expires after one schedule interval (`_tick_expiry_s`).

**A run.** `scrape.run` (`apps/worker/src/cti_worker/tasks/scrape.py`) builds a `Runner` and calls
`execute()`. The runner re-reads `scraper_config` (so disabling takes effect at once), writes a
`scraper_runs` row, resolves credentials and `reference_data`, and iterates over `scraper.fetch(ctx)`. A scraper
with no `scraper_seen` rows is "cold": only its newest `scraper.cold_start_max_items` (5) items are
dispatched and the rest are marked seen.

**Per item** (`Runner._handle_item`):

1. `DedupStore.reserve` inserts or steals a `scraper_seen` lease (`in_flight`, 15 minutes). A row that is
   `done`, or `in_flight` with a live lease, means drop.
2. `sinks.dispatch` picks the sink registered with `@sink_for(<ItemType>)`.
3. The session commits, then `DedupStore.commit` marks the key `done` with `dedup_ttl_days`, and commits again.
4. On a sink error the lease is released, so the next run retries the item.

**Article sink.** `_article_sink` does not touch Postgres. It checks `ensure_enrich_capacity` (Redis `LLEN
enrich` against `scraper.enrich_queue_max_depth`) and then `send_task("enrich.article")`. When the queue is
full it raises `BackpressureError`: the runner releases the lease and stops the run with status
`backpressure`.

**Other sinks** (ransomware victims, CVEs, PoCs, malware trends, IOC feeds, tweets, CVE mentions, notices)
write Postgres directly from the scrape worker.

**X Intel vs tweet alerts.** Two separate scraper families read X/Twitter, and only one of them feeds the X
Intel tab:

| | `monitor_x` | `tweet_alerts_1h` / `tweet_alerts_30m` |
|---|---|---|
| Accounts | the active rows of `monitored_accounts` (X Intel → Monitored Accounts) | two hardcoded lists in `collectors/tweet_alerts.py` (10 + 11 accounts) |
| Item type / sink | `TweetJobItem` (`notify=False`) → `enrich_jobs` kind `tweet`; the enrich worker writes `tweets` (no Telegram) | `TweetJobItem` (`notify=True`) → `enrich_jobs` kind `tweet` (see "Tweet flow" below); Telegram and `tweets` are written by the enrich worker |
| Enrichment | regex scan in `fetch()`; the LLM verdict (`classify_tweet` or the tweet gate) comes later from the enrich worker; saves author, media and LLM fields | regex scan, topic routing and per-account filters in `fetch()`; the LLM verdict comes later from the enrich worker (job `tweet`) |
| Provider | twitterapi.io (default; stopped on 2026-12-19), X official or xdataapi.io, chosen per scraper in the Scrapers tab | same |

**Tweet flow (persist-first).** Tweets join the persist-first path of articles; the LLM is no longer in the tweet
scrapers' `fetch()`:

`tweet_alerts_*` or `monitor_x` scraper → `TweetJobItem` → sink writes an `enrich_jobs` row of kind `tweet` (one job
per tweet id; skipped when the tweet is already in `tweets` or `tweet_verdicts`) → `enrich.llm_dispatch`
(beat, every minute, behind the same circuit breaker) → `enrich.llm` in `worker-nlp` → `cti_enrich.tweet_job`: a tweet
already in `tweets` is dropped as a duplicate; otherwise the local tweet relevance gate (relevance model kind `tweet`,
active only after `tweet_verdicts` has 1,000 examples and 100 per class) answers without the LLM, or `classify_tweet`
(short dedicated prompt) is called → one row in `tweet_verdicts` for every tweet, rejected ones included (training
data) → relevant tweets are stored in `tweets` → after the commit, one Telegram notice per topic (only when the tweet
is at most 6 hours old). Alerts therefore leave the enrich worker about 2 minutes after the scrape. Tweets answered by
the gate have no countries. A job that fails for good (bad JSON three times, unexpected error) is deleted without an
analyst alert. Rolling the image back to 0.8.11-0.8.18 requires `DELETE FROM enrich_jobs WHERE kind='tweet'` and
retiring an active tweet relevance model (see `docs/prod-upgrade/0.8.19.md`, "Rollback");
`tools/ops/requeue_enrich_jobs.py` is only for rollbacks to images without `enrich_jobs` (0.8.10 or older).

`tweets.source` records the scraper that stored a row first (`monitor_x`, `tweet_alerts_1h`, `tweet_alerts_30m`);
the sink is insert-only, so a tweet both families see keeps the first writer's row and `source` does not mean
"was alerted". Rows from the alert scrapers have no author name or followers when the provider is X official
(the adapter only requests `username`), and no media; the UI hides those fields. The alert scrapers also
leave a `scraper_items` row per notice (title `@user: text[:100]`, URL, accepted or not), purged after
`worker.scraper_item_retention_days` (30), plus the `scraper_seen` dedup key.

`monitor_x`, `tweet_alerts_*` and `trending_cve` all have the `provider` option (`monitor_x` gained it on
2026-10-16, after an invalid twitterapi.io key stopped it for two weeks while the alert scrapers kept running
on X official). The twitterapi.io path of `monitor_x` is unchanged (one search per account, `since_id`). On
X official it keeps the per-account loop and the `rate_limit` pause between accounts, but reads each account
through the shared adapter with a 6 h window (X official has no `since_id` in `TweetSearch`) and drops tweet
ids at or below the stored maximum before the scan and the LLM call; rows have no author name, avatar,
followers or media. On xdataapi.io (added after twitterapi.io stopped on 2026-12-19, every call HTTP 410) it sends the
same per-account query as the twitterapi.io path (with `since_id`) through `_xdataapi.search_query`, and rows keep
the author name, avatar, followers and media.

`monitor_x` resolves `since_id` per account from the highest stored `tweet_id` of its
own rows (`reference_data._resolve_tweet_last_seen_ids`: `source = 'monitor_x'`, lowercase keys because
`tweets.author_username` keeps the casing the API returns). Alert rows are excluded; otherwise a newer alert
tweet would move `since_id` past tweets the alert filters rejected.

**Enrichment** (`cti_enrich.pipeline.run_pipeline`):

0. **Story step** (`STORY__ENABLED`, default on; off = the 0.8.6 order below). `fetch_text` runs first, key CVEs are read
   from title and body, and `cti_enrich.story.resolver.resolve` matches the article against recent `stories` (shared CVE,
   identical title, or similar title from another source; window `STORY__WINDOW_HOURS`, story age `STORY__MAX_AGE_DAYS`).
   The lookup runs in its own short session under a Postgres advisory lock (a no-match creates the story there), so
   concurrent workers see one story per wave and the URL-lock transaction is not committed early. On a match whose story
   has `classify` set, the article inherits that `ClassifyResult` (audit `inherited_from_story`) and skips the classify
   and TTP LLM calls; everything else (summarize, IOCs, score, routing, alert) runs per article. `persist` sets
   `articles.story_id`/`story_match` and updates the story counts, `cve_ids`, lead and `classify` after the article row is
   flushed. Tier 0 members never fill or inherit `classify`; a rejected lead keeps its story.
1a. **Relevance gate** (P5, `stages/relevance.run_relevance`, before the LLM classify, skipped for inherited and Tier 0 articles):
   a local model scores the title (word and char TF-IDF plus MiniLM embeddings, logistic regression over `reject` /
   `best_practice` / `threat_news`, trained weekly by `relevance.train` per instance and stored in `relevance_models`).
   With the gate on and `p(threat_news) >= RELEVANCE__ACCEPT_THRESHOLD` (0.85) the article skips the classify call, except a
   deterministic `RELEVANCE__AUDIT_RATE` (0.2) share that still calls the LLM to keep agreement measurable; gated decisions
   (`audit["skipped"]`) never become training labels. In shadow the LLM is always called and the decision is only recorded in
   `raw_enrichment.relevance`. `relevance.evaluate` (hourly) turns the gate on at >= 95% agreement over 200 titles and off
   below 92% over 50 audits; `RELEVANCE__MODE=shadow|off` overrides it. Any failure falls back to the LLM. The embedder
   (`relevance/embedder.py`) imports `fastembed` lazily and loads the model from `FASTEMBED_CACHE_PATH` with
   `local_files_only` (baked into the `worker-nlp` image), so `cti_enrich.pipeline` still imports without the `nlp` extra.
   The same embedder feeds the optional story title rule `STORY__EMBEDDING_SIMILARITY` (default 0, off).
1. The classify verdict: inherited from step 0, Tier 0, the relevance gate, or **the LLM**. Since P7g (0.8.11) `enrich.article` never calls the LLM itself: when the verdict needs the model it stores a `classify` row in `enrich_jobs` (fetched text and story context included, so the job resumes without a second fetch) and returns; `enrich.llm` completes it later (see the P7g paragraph below). If `related_cyber` is false, write a light `rejected_articles` row and return.
   Sources whose `ScraperMeta.content_kind` is structured (`cisa_kev`, `exploitdb`, `cis`; `default_relevance="always"`)
   skip classify and TTP extraction.
2. `fetch_text` → `summarize` → `extract_iocs` and the C2 check.
2b. **Tier 1** (`stages/tier1.run_tier1`, no LLM, always runs on an accepted article, over `text or summary`):
   threat actors and malware are looked up in the full text from the ATT&CK dictionary plus `threat_actor_groups`
   (alias to canonical name; a context-word rule guards common-word names); explicit TTPs are `T####` ids found in the text;
   keyword TTPs come from a map of about 60 techniques; industries come from a keyword taxonomy and are used only when the
   LLM returned just "General"; a confirmed-incident rule runs in shadow mode (written to `raw_enrichment`, no behaviour).
   Best-practice articles run Tier 1 for malware and industry only: no TTPs and no stored Tier 1 actors (actors reach
   `mentioned_group` only on the scored path). Keyword TTPs give no confidence bonus. Tweet tagging (`monitor_x`,
   `tweet_alerts`) keeps the 0.8.x behaviour, without the context-word rule.
3. If `security_tech_best_practice`, skip TTPs and scoring: persist and alert on the `best_practice` topic.
4. Otherwise `score` and `routing.route` run on the Tier 1 TTPs; the LLM `extract_ttps` (normalised against the ATT&CK catalog) is **not** part of the first persist any more: the article is stored with `llm_ttp_status='pending'` and a `ttp` job in the same transaction, and the job merges the LLM result later (below). Tier 1 complements the LLM
   and does not replace it. `tier1.merge.merge_ttps` merges per technique id with the priority explicit > llm > keyword
   (keyword hits are not sent to the TTP LLM call); Tier 1 actors join the scorer's `mentioned_group`, so some new
   articles move from "Global Article" to "TA Group Article" and the Telegram alert gains a "Related Threat Actor" line.
5. `persist` upserts `articles` by `url_hash` and writes countries, industries (sectors), threat actors, malware/tools,
   TTPs and CVEs as `entity_mentions` (each name resolved to its entity, section 3.10), plus IOCs (CVE ids no longer go
   into `indicators`), and stores the capped summary excerpt in `articles.summary`. IOC values are stored in canonical form
   (`cti_core.ioc.canonical.canonical`: refang, lowercase; URL path and query keep their case) and the web shows them defanged.
   An IOC that matches the infrastructure allowlist (a curated domain seed; a URL with a path never matches) is not
   dropped but flagged `auto_suppressed` with reason `allowlist:<type>:<entry> (infrastructure-abuse)`; suppressed
   IOCs stay out of STIX export, stats, campaigns, recap counts and the FP queue, and `GET /api/iocs` hides them
   unless `include_suppressed=true`. Article confidence is computed by `cti_core.confidence.assess`
   (not the LLM self-rating): reliability is the source's Admiralty grade (a default per `content_kind` unless an analyst
   set one, `origin` on `source_reliability`), credibility 1-6 comes from the article's story corroboration, primary vs
   aggregator source and artefacts (CVE, non-suppressed IOC, explicit TTP), and `confidence_score` (10-90) plus relevance
   signals gives the uncapped `priority_score` used by `sort=priority`. Older story members are re-assessed by
   `confidence.refresh_stories` (10 min).
   It also deletes any `rejected_articles` row for the same URL.
6. **Commit**, track CVE mentions (new articles only), then `route_alerts` sends one Telegram message per
   topic.

**Persist first, LLM later (P7g, 0.8.11).** `cti_enrich.pipeline` is split into `prepare` (URL lock, fetch, story, Tier 0,
story inheritance, relevance gate: no LLM) and `complete` (summarize, IOCs, Tier 1, score, route, persist, alert), and
`cti_enrich.jobs.run_job` runs the LLM part in between. Work the model must do is a row in **`enrich_jobs`** (unique per
`(kind, url_hash)`): `classify` for a title that needs the relevance verdict, `ttp` for the LLM TTP extraction of an article
that is already stored (`articles.llm_ttp_status` `pending` until done, `skipped` for paths that never call it). A row is
deleted when its work is done; `llm_calls` keeps the history.

- **`enrich.llm(job_id, decision=None)`** (queue `enrich`, no Celery retry) calls the LLM outside any transaction. Gateway
  errors (5xx, timeout, 429, empty reply, 400/401/403/404) and DB/network errors reschedule the job (`attempts+1`,
  `next_attempt_at = now + min(60 min, 2^attempts min)`, no cap). Broken JSON three times or any other exception turns a
  `classify` job `failed` (waits for an analyst); a failing `ttp` job ends as `llm_ttp_status='failed'` and the article keeps
  its Tier 1 TTPs. A `ttp` job writes through `apply_ttps` and leaves analyst/legacy TTP mentions alone. An analyst
  `decision` (`accept`/`reject`, from `POST /api/enrich-jobs/{id}/accept|reject`) replaces the verdict and feeds P5 labels as
  an analyst decision; `retry` puts a `failed` job back to `pending`.
- **`enrich.llm_dispatch`** (queue `maintenance`, every minute, `cti_worker.tasks.llm_dispatch`) picks due `pending` jobs,
  `classify` before `ttp`, oldest first, and sends them behind a **circuit breaker** (`cti_core.llm.breaker`, computed from
  the latest `llm_calls` of tasks `classify`/`ttp`, no Redis state): closed up to 20 jobs, bounded by the free room in the
  `enrich` queue; open after 3 consecutive failures for `min(30 min, 2 min * 2^(n-3))`; then half-open sends exactly one
  canary. A claimed job gets a 15 minute lease in `next_attempt_at` before the send, so a crash cannot re-send forever. A new
  job is sent at once when the breaker is closed.
- **Alerts** (`WORKER__ENRICH_FAILURE_ALERT_COOLDOWN_MIN`, Redis dedupe, best effort): "LLM gateway down, N waiting" only while
  jobs wait, and one alert when a job turns `failed` (permanent `enrich.article` failures too).
- **`enrich.article` failure policy** (`apps/worker/src/cti_worker/tasks/enrich.py`): Celery retries remain only for DB and
  network errors (`OperationalError`, `InterfaceError`, `httpx.TransportError`; 30 s to 10 min backoff with jitter); the final
  failure of the task records a `failed` `classify` job with `input_text` NULL (the job then runs `prepare` itself), not a
  `[enrichment_failed]` row. `rejected_articles` now holds classifier rejections only (the old `failure_kind`,
  `auto_replay_count` and `last_auto_replay_at` columns are unused).
- **No replay tooling.** `enrich.auto_replay`, `cti_core.enrich_replay`, `make replay-failed-enrichment` and
  `POST /api/filtered-articles/{id}/replay` are gone; the Newsroom "Enrichment queue" (`/api/enrich-jobs`) is the analyst's
  view. The Newsroom "Restore" button still only creates a "Manually Restored" article without enrichment.
- **Rollback.** `tools/ops/requeue_enrich_jobs.py [--apply]` (host side, database only) moves `classify` jobs back to
  `rejected_articles` as `transient` and drops `ttp` jobs before the images are rolled back.

**Tier 1 provenance and backfill.** Mentions carry their origin in `entity_mentions.method` (`explicit`/`llm`/`keyword`
for TTPs, `dictionary` for Tier 1 actors and malware) and `evidence`; before 0.8.11 the same lived in
`article_ttps.source`, `article_threat_actors.source`, `article_industries.source` and `article_malware`, which are now
compatibility views. Inferred TTPs are not stored: `GET /api/articles/{id}/inferred-ttps` computes them on read from the ATT&CK
relationships of the article's actors and malware. The article list and the MITRE heatmap accept `ttp_source`.
`python -m cti_enrich.backfill_tier1 [--since] [--limit] [--sleep] [--dry-run]` runs Tier 1 over stored articles by hand;
it only adds rows and makes no LLM call. `tools/eval/tier1_eval.py` is the evaluation harness.
`python -m cti_enrich.canonicalise_actors` was the 0.8.8 one-off remap of alias-form actor names; since 0.8.11 the entity
model resolves alias forms itself and the command is a no-op that says so.

**Story settings** (`Settings.story`, all optional; a change needs a worker restart):

| Key | Default | Meaning |
|---|---|---|
| `STORY__ENABLED` | `true` | `false` restores the 0.8.6 pipeline (classify before fetch, no story writes). |
| `STORY__WINDOW_HOURS` | `72` | A story is a candidate only if it was active within this window. |
| `STORY__MAX_AGE_DAYS` | `7` | Maximum story age since its first article; also the purge age for empty stories. |
| `STORY__MAX_KEY_CVES` | `5` | An article with more CVEs is a roundup and gives no CVE key. |
| `STORY__CVE_OVERLAP` | `0.5` | Share of the article's key CVEs that must already be in the story. |
| `STORY__TITLE_SIMILARITY` | `0.5` | TF-IDF cosine threshold against a member title from a different source. |

`python -m cti_enrich.story_backfill [--dry-run] [--since YYYY-MM-DD]` groups already stored articles with the same resolver
(using `article_cves`); it writes only `stories`, `story_id` and `story_match`, makes no LLM call and is idempotent.

### 3.2 Read path: UI → API → Postgres

```mermaid
sequenceDiagram
  participant B as Browser
  participant G as Next proxy.ts
  participant R as Route Handler /api/proxy
  participant A as FastAPI deps
  participant X as Redis
  participant D as Repo (asyncpg)
  B->>G: page navigation
  G-->>B: no session cookie → redirect /login (no JWT check)
  B->>R: fetch /api/proxy/api/... + X-Client-ID
  R->>A: forward with Authorization: Bearer <httpOnly cookie>
  A->>X: decode JWT, MGET revoked_user:<sub>, revoked_jti:<jti>
  X-->>A: revoked → 401
  A->>D: router → service → repository
  D-->>B: JSON, or raw bytes for xlsx/docx exports, relayed as-is
```

- `apps/web/src/proxy.ts` is an **optimistic** guard: it only checks that the `cti_session` cookie exists.
- `apps/web/src/app/api/proxy/[...path]/route.ts` is the only way client components reach the API. It reads
  the httpOnly cookie server-side, adds `Authorization: Bearer`, forwards `X-Client-ID` and the client IP
  headers, and relays the body as raw bytes.
- `cti_api.deps.get_current_user` does the real enforcement: JWT decode, Redis revocation check
  (`token_revocation.is_revoked`), and the force-password-change gate.
- **Tenancy.** `deps.effective_client_id` picks the active client from `X-Client-ID` (any value for
  superadmin; otherwise only one of the user's `client_ids`). `deps.ensure_client_access` answers 404, not
  403, for another client's object. Only routers that call these are tenant-scoped (section 7, note 4).
- Roles: `require_auth`, `require_admin` (admin or superadmin), `require_superadmin`.

### 3.3 CVE Tracker ingest

`techstack_entries` (per client) decides which CVEs reach `cve_tracker`. Two ingest paths exist:

```mermaid
flowchart LR
  tech[("techstack_entries<br/>per client")]
  tech -->|reference_data| newcve["new_cve scraper<br/>hourly, scrape.api"]
  newcve --> sup{"superseded<br/>by mirror?"}
  sup -->|no| cvesink["_cve_sink<br/>upsert (cve_id, client_id)"]
  cvesink --> tracker[("cve_tracker<br/>+ references, affected")]
  mirror["cve.mirror_sync<br/>every 5 min, cve"] --> apply["apply_record<br/>cve_records + catalog resolve"]
  apply -->|created / updated| mode{"CVE_MIRROR__PROMOTE"}
  tech -.->|load_entries| mode
  mode -->|shadow| shadow[("cve_promotion_shadow")]
  mode -->|live| live["_promote_live"]
  live --> tracker
  tracker -->|rows created this run| notify(("new-CVE<br/>Telegram summary"))
  sweep["cve.enrichment_sweep<br/>every 3 h: KEV, Exploit-DB, EPSS"] -.-> tracker
  monitor["cve.promote_entry<br/>enqueued by API on Monitor"] -.-> live
```

- **Legacy path.** `new_cve` (`scrapers/src/cti_scrapers/feeds/new_cve.py`) searches NVD and Tenable per tech
  name, fetches MITRE detail per candidate, applies a relevance gate, and yields one `CveItem` per affected
  client. `_cve_sink` upserts on `(cve_id, client_id)` and collects newly created rows. `finish_run` sends one
  summary at the end of the run.
- **Mirror path.** `cve.mirror_sync` (`cti_core.cve_mirror_sync.sync_once`) takes a session-level Postgres
  advisory lock, reads the cvelistV5 delta log, keeps a cursor and a retry queue in `job_state`, and applies
  each record to `cve_records` with catalog resolution. Promotion runs in the same savepoint.
- **Modes.** `off`: mirror only. `shadow`: write `cve_promotion_shadow` to compare against `new_cve`. `live`:
  upsert `cve_tracker` and suspend `new_cve` (`supersede.superseded_by_mirror`). Rollback is the flag. See
  `docs/CVE_END_TO_END.md` section 3.
- **Enrichment.** `cve.enrichment_sweep` calls `cti_api.services.cve_lookup` (CISA KEV, Exploit-DB, EPSS) and
  writes the result to every client's row for that `cve_id`.

Full detail, including ticketing and the tech matchers: `docs/CVE_TRACKER_FLOW.md`.

### 3.4 Periodic jobs

Beat also schedules non-scraper tasks (`cti_worker.beat._periodic_schedule`, `_report_schedule`):

| Task | Queue | Does |
|---|---|---|
| `scraper.purge_expired_items`, `scraper.purge_expired_seen` | maintenance | Delete expired `scraper_items` and `scraper_seen` rows. |
| `scraper.purge_old_runs` | maintenance | 03:05 UTC. Delete `scraper_runs` older than `WORKER__SCRAPER_RUN_RETENTION_DAYS` (90, never below the item retention because `scraper_items.run_id` cascades); never a `running` row. |
| `scraper.reap_stale_runs` | maintenance | Every 30 min. Close runs still `running` after `WORKER__SCRAPER_RUN_STALE_HOURS` (2) as `timeout` with a reaper note; `finished_at` stays NULL so the row never looks like the latest result in `/api/cve/freshness`. |
| `enrich.llm_dispatch` | maintenance | Every minute. Sends due `enrich_jobs` to `enrich.llm` behind the LLM circuit breaker (above). |
| `scraper.health_digest` | notify | One Telegram message summarising unhealthy scrapers; silent when all are fine. |
| `pir.check_p1_alerts`, `pir.check_all_alerts` | notify | Match new articles against PIRs and alert. |
| `attack.sync_check`, `ioc.decay_sweep` | maintenance | Re-sync the ATT&CK catalog when older than `worker.attack_sync_interval_days` (the sync also upserts ATT&CK entities, aliases, relationships and campaigns), IOC confidence decay. |
| `entity.alias_sync` | maintenance | Sunday 05:00 UTC. Fetch the MISP Galaxy `threat-actor`, `ransomware` and `malpedia` clusters (30 s timeout), reject a broken file or one that shrank by more than 20 %, store the copy in `reference_snapshots`, then run the Galaxy alias merge in apply mode (section 3.10). Off with `ENTITY__ALIAS_SYNC_ENABLED=false`. |
| `sigma.sync` | maintenance | Sunday 03:30 UTC. Download the latest SigmaHQ release asset `sigma_all_rules.zip` from GitHub (60 s timeout, 20 MB cap), refuse fewer than 1,000 unique rules or fewer than 80 % of the stored count (old rules stay, `last_error` recorded), then replace `sigma_rules` (section 3.11). Off with `SIGMA__SYNC_ENABLED=false`. |
| `ioc.enrich_pending` | maintenance | Every 15 minutes: reputation lookups for IOCs at AbuseIPDB, VirusTotal and OTX (the ones whose key is set), written to `indicators.enrichment`. No-op without a key. Section 3.7. |
| `recap.generate_weekly` | maintenance | Monday 00:15 UTC (07:15 WIB): the weekly recap for the Monday-Sunday week (UTC dates) that ended the day before, one LLM call from aggregates, none for a week without articles, tweets or CVEs. There is no scheduled daily recap; a single day is still generated by hand with `POST /api/recap/generate?kind=daily`. |
| `newsletter.prepare_monthly` | maintenance | Every weekday 02:00 UTC (09:00 WIB). Returns at once except on the first Monday-Friday of the month and the next 7 days, and only while the previous month has no suggestion: then it builds the suggested content and the Executive Summary (one LLM call, none without weekly recaps). Section 3.5. |
| `exec.brief_daily` | maintenance | Hourly from 06:00 to 18:00 Jakarta time (UTC hours derived from `WORKER__REPORT_UTC_OFFSET_HOURS`; `expires` 55 min). Generates the shared executive brief for today's Jakarta date when `exec_briefs` has no row: a cheap check first (row present returns without a lock or LLM call), then a Redis lock `exec_brief:<date>` (15 min), one LLM call with the default filters (90 days), insert `ON CONFLICT DO NOTHING`. A failure logs `exec_brief_daily_failed`, stores nothing and the next hour retries. |
| `exec.purge_briefs` | maintenance | Daily 03:45 UTC. Delete `exec_briefs` older than 30 days. |
| `story.purge_empty` | maintenance | Daily. Delete `stories` with no member articles that are older than `STORY__MAX_AGE_DAYS`. |
| `confidence.refresh_stories`, `confidence.recompute_all` | maintenance | Every 10 minutes: re-assess (Admiralty code and priority) the articles of stories updated since the last successful run (watermark in Redis). Daily 03:20: re-assess every article, to pick up KEV/PoC, IOC suppression and `content_kind` changes. |
| `cve.enrichment_sweep` | maintenance | Section 3.3. |
| `cve.mirror_sync`, `cve.mirror_reconcile`, `cve.mirror_purge`, `cve.promote_entry` | cve | Section 3.3. |
| `report.*` (daily counters, news of the day, logbook, feeds logbook (monthly), weekly top CVE, trending CVE, threat actor trend) | notify | Scheduled Telegram reports. |

Tasks that need business logic call the async `cti_api.services.*` functions through
`cti_worker.tasks.periodic._run_async`, which wraps `asyncio.run` and resets the async engine afterwards.

### 3.5 Monthly newsletter preparation

`newsletter.prepare_monthly` makes the newsletter prepare itself; nothing is ever sent by it. On the first working day
of the month (the first Monday-Friday; public holidays are not tracked) it builds one `newsletter_suggestions` row for
the **previous calendar month** (WIB): the ranked articles with their section, tier and reasons
(`services/newsletter_suggestion.py`), and the **Executive Summary**, one Indonesian paragraph condensed from the weekly
recaps by a single LLM call (`services/newsletter_summary.py`). The decision is `newsletter_schedule.should_prepare`:
today is within 7 days of the first weekday **and** the previous month has no suggestion yet. The days after the first
weekday are the catch-up if the worker was down; after that window only the manual rebuild applies. A second run finds
the row and does nothing, so a duplicate delivery costs at most one extra LLM call.

Runbook:

- **Where it appears**: `GET /api/newsletter/suggestion` (the latest edition, or `?period_start=&period_end=`). The
  composer loads it when its queue is empty (PR 9).
- **Rebuild by hand**: `POST /api/newsletter/suggestion/rebuild` (no body = the previous month in WIB, or give both
  dates). It overwrites the whole row for that window and **regenerates the summary**, so it is also the fix when a
  Monday recap arrived after the scheduled run.
- **When the LLM call fails** (gateway down, timeout): the ranked items are still stored, `summary_text` is empty and
  `summary_meta.error` holds only the exception class and HTTP status (`RateLimitError (HTTP 429)`), never the message,
  which can echo a key; the message is in the server log `newsletter_summary_failed` as `detail`. The task returns
  `prepared: true` and `newsletter_prepared` carries `summary_error`. On the following weekdays of the catch-up window
  the task repeats only the summary step and clears `error` once it works (`newsletter_summary_retried`). A rebuild
  during an outage answers 200 with the same `error` instead of failing, so the composer can warn the analyst.
- **What the summary covers**: only weekly recaps that exist and overlap the month, never raw articles. No recap means an
  empty summary and no LLM call. Weeks are used whole, so the first and last week may stick out of the month. When the
  month does not end on a Sunday its last days fall in a week that is not finished on the first working day (November
  2026 ends on Monday 30 Nov, that week ends 6 Dec), so they are **not in the summary** (they are still in the ranked
  articles); no daily recap is generated to fill the gap. `summary_meta.weeks`, `covered_start`/`covered_end` and
  `uncovered` say exactly what was and was not covered.
- **Reading the log**: one `newsletter_prepared` line per build (scheduled or manual) with the window, `candidates` and
  `suggested` counts, `weeks_used`, `uncovered`, `token_usage`, `grounding_dropped` and `parse_failed`. A CVE id the model
  invented is replaced by `[CVE tidak terverifikasi]` in the paragraph and listed in `summary_meta.dropped`.
  `newsletter_summary_unparsed` means the model returned no usable paragraph (the field is empty; rebuild to retry).
- **Rollback**: remove the `newsletter-prepare-monthly` entry in `beat.py` and restart `beat`; the composer works without
  a suggestion.

### 3.6 Newsletter composer (web)

The composer (`apps/web/src/components/newsletter/*`; the pure logic is in `apps/web/src/lib/newsletter/composer.ts` and
`summary.ts`) is where an analyst reviews the suggestion from 3.5 before anything reaches Outlook. Nothing in it sends mail:
the end of the flow is an Outlook draft created through Microsoft Graph.

- **On open**: an empty queue (the "+ Newsletter" list kept in the browser's `localStorage`) loads the suggestion and fills
  Highlights, Asia Pacific, Global and Indonesia (full cards plus the compact "Also Noted" rows), each article with the
  reasons it was suggested. When the analyst already has a queue, a banner offers **Use suggestion** (replaces the
  composer and takes the summary; articles placed by the suggestion leave the queue, articles the analyst had placed that
  the suggestion does not hold go back to it) or **Merge** (adds the suggestion and leaves the summary alone). When the
  server answers 404 there is no suggestion yet and **Build suggestion** calls the rebuild endpoint.
- **Tiers**: promote, demote, move between sections, swap with a suggested or queued article, remove. The limits (3
  highlights, 4 full cards and 15 compact rows per section, constants in `schemas/newsletter.py`) are checked in the
  composer, which names the slot that is full instead of moving another article, and again by the API. The request only has
  the tier fields (`highlights`, `<section>_full`, `<section>_compact`), `period_start`/`period_end`, `language` (`id` by
  default) and `custom_intro`; the older `highlight`/`apac`/`global_news`/`indonesia` fields were removed in PR 9.
- **Executive Summary**: `summary_text` fills `custom_intro` (escaped, wrapped in `<p>`), which stays one editable field.
  The composer reads `summary_meta` to say why the field may be empty or incomplete: the LLM call failed (`error`), the
  reply was unusable (`parse_failed`), there was no recap, or nothing is known. `uncovered` (the tail of a month whose
  last week is not finished) is a warning, not an error. A `[CVE tidak terverifikasi]` marker left by the grounding check
  is flagged with a "Find next" button, and rebuilding asks before it overwrites a summary the analyst edited.
- **Draft**: only from the preview dialog. It shows, above the preview, the email size warning from the server (about
  90 KB; Gmail clips a message above roughly 102 KB) and the unverified-CVE marker check from the composer. A card whose
  summary came from the article's metadata instead of its page (`body_sources` = `metadata` in the preview response,
  usually a paywall) carries a badge and a "Re-summarise" toggle. The dialog title, the toasts and the history use the
  month label and range (`period_label`, `period_range`, for example "September 2026"; old rows still show "Week N").
- **The email has no dark mode** (decision 2026-10-14, after the first real draft in Outlook). The template declares
  `color-scheme: light only`, which Apple Mail and similar clients honour, but Outlook (web, the new Outlook, the Mac app)
  inverts colours on its own and ignores it. What works there is the override Outlook documents: it marks what it changed
  and a rule `[data-ogsc] <selector> { color: ... !important; }` (text) or `[data-ogsb] <selector> { background-color: ...
  !important; }` puts the original colour back. The rules live in one table at the top of `newsletter_email.html`
  (`dm_text`, `dm_bg`), keyed by classes the template already has so that a card or a row costs no extra bytes (the
  heaviest edition went from 95 to 101 KB, still under Gmail's clip). Every inline colour must be covered by a rule with the
  same value: `tests/unit/test_newsletter_template.py` fails when a new colour is added without one. Gmail's apps invert on
  their own and cannot be pinned from the email.
- **Not persisted**: the composer state lives in the page. A reload fills it again from the suggestion and drops the
  analyst's edits (storing it in `localStorage` is a listed follow-up, ROADMAP #22).

### 3.7 IOC enrichment

`ioc.enrich_pending` (`cti_worker.tasks.periodic`) is a periodic task and not a pipeline stage: the article pipeline already
costs 10-13 s plus an LLM call per article, and a slow or dead reputation service must not hold articles back. It opens a
session, builds the providers whose key is set (`ioc_enrichment.build_specs`; no key, no work) and calls `enrich_pending`:

```mermaid
flowchart LR
  beat["beat<br/>every 15 min"] --> task["ioc.enrich_pending<br/>maintenance queue"]
  task --> pick["AsyncIOCRepo.list_needing_enrichment<br/>type, not suppressed,<br/>no card or card older than TTL,<br/>newest first, max 25 per provider"]
  pick --> each{"per IOC"}
  each -->|"private / invalid IP"| skip["'skipped' card, no call"]
  each -->|"budget left?<br/>Redis fixed window"| call["refang, then one GET<br/>(ioc_providers.lookup_*)"]
  call -->|"ok"| card["card -> indicators.enrichment.providers[]<br/>+ checked_at, updated_at; commit"]
  call -->|"401 / 403 / 429, 3 failures or 5 rejections in a row"| stop["provider stops for this run"]
  call -->|"other 4xx (e.g. 400)"| rej["'unknown' card 'rejected by provider',<br/>not retried until the TTL"]
  call -->|"5xx, network, bad payload"| next["no card, retried next run"]
```

- **Cards**: one per provider in `indicators.enrichment.providers`, in the shape `ioc-detail-dialog.tsx` already renders (`key`, `name`,
  `verdict` malicious | suspicious | clean | unknown, optional `score`, `raw`, `tags`, `malware_families`); `checked_at` drives the TTL.
  Writing a card replaces the one with the same `key` and leaves other providers' cards alone. A 404 from a provider is a valid
  answer ("not seen"), stored as an `unknown` card.
- **Budget**: `allow(provider, rate)` is a `TokenBucket` call (`<PROVIDER>__RATE`, per hour); `cti_api` only receives the callable,
  because the API package must not import `cti_scraper`. VirusTotal also waits at least 15 s between calls.
- **Failure handling**: a 4xx that is about the IOC itself (400 first of all) stores an `unknown` card (`raw.skipped` = "rejected by
  provider (HTTP 400)") so the IOC is not picked again at the head of the queue on every run (that stalled OTX on prod before
  0.6.1); five rejections in a row stop the provider, because if everything is rejected the request shape is wrong and no card
  with a TTL should be written for every IOC. 5xx, network errors and odd payloads leave no card and are retried next run (three
  in a row stop the provider). Only the exception class, the status code, `ioc_id` and `ioc_type` are logged, never the message
  (it can echo a key) or the IOC value.
- **Values** are re-fanged before they are sent (`cti_core.ioc.extractor.refang`); only lookups are made, nothing is submitted or scanned.

### 3.8 Third-party keys (runtime secrets)

The third-party keys (LLM, Telegram, Graph, NVD, GitHub, twitterapi.io, X, xdataapi.io, OTX, AbuseIPDB, VirusTotal) can be changed from
the admin page **Third-party Keys** (superadmin only) and apply without a restart. The deployment-level secrets (database,
Redis, JWT/session, OIDC and the master key itself) stay in `.env`: they are needed before the database can be read.

```mermaid
flowchart LR
  ui["Admin page<br/>Third-party Keys"] -->|"PUT /api/secrets/{provider}<br/>fields + current password"| api["routers/secrets.py<br/>superadmin, 5 writes/min"]
  api --> reauth{"password OK?"}
  reauth -->|"no"| deny["403 + audit<br/>secret_reauth_failed"]
  reauth -->|"yes"| probe["secret_probes.run_probe<br/>candidate = .env + new override"]
  probe -->|"FAIL"| rej["422, nothing saved"]
  probe -->|"OK / NOTE / SKIP"| save["Fernet encrypt -> runtime_secrets<br/>audit secret_set, overlay.invalidate()"]
  use["Runner, get_llm_client, telegram,<br/>mailer, ioc.enrich_pending"] --> eff["overlay.effective_settings()<br/>get_settings() + overrides, 30 s cache"]
  save -.-> eff
```

- **Storage**: one `runtime_secrets` row per provider (platform scope, `client_id` NULL; the column exists so per-workspace keys
  can follow). Every overridden field, secret or not, sits in one Fernet token (`secrets_enc`) bound to the provider and the
  `client_id`, so no plaintext column can change behaviour (for example by pointing `llm.url` at another host). The master key
  is `SECRETS_ENCRYPTION_KEYS` (several keys allowed: the first encrypts, all decrypt). With it empty the feature is off and
  the code behaves exactly as before.
- **Read path**: consumers call `overlay.effective_settings()` instead of `get_settings()`. It returns `get_settings()` itself
  when there is nothing to apply. The loader is synchronous (`sync_session()`, 5-second connect timeout) and cached per process
  for 30 seconds, so a new key reaches every process within about 30 seconds; the process that wrote it sees it at once.
- **Failure behaviour**: it never raises and it serves stale instead of reverting. If the database cannot be read it keeps the
  last healthy overrides (a blip never brings back a key that was already revoked) and retries after 10 seconds; only a
  process that has never had a healthy snapshot falls back to `.env`. A row that cannot be decrypted skips that provider and
  keeps its previous override if there was one. Logged as `runtime_secrets_load_failed`, `runtime_secret_decrypt_failed`,
  `runtime_secret_invalid_row`, with the exception class only (a DSN or key can sit in the message).
- **Guards on writes**: the current password (a stolen session cookie must not be enough to rotate a key to the attacker's own).
  Wrong passwords are counted per username **together with `POST /api/auth/change-password`** (same counter, 5 in 15 minutes):
  past the limit the endpoints answer 429 and every session of that account is revoked, so a stolen cookie cannot guess the
  password through the one endpoint that used to have no limit. A probe of the candidate settings before saving (a mistyped key
  never goes live; a vendor outage also blocks the save, and the fallback is `.env` or trying again later), an `llm` override
  that always carries provider, model and url together, and for `llm.url` outside `dev` only https, port 443 hosts listed in
  `SECRETS_LLM_URL_ALLOWED_HOSTS` (checked again on every `llm` write, except a value equal to `LLM__URL` in `.env`, which the
  operator already trusts). Writes and clears of one provider are serialised with a Postgres advisory lock, so two admins
  cannot overwrite each other's fields while a probe runs. Resending a value that is already stored changes nothing (no probe,
  no audit row). The `PUT` response carries the probe result: a key saved with status other than `OK` is stored but unverified.
  Secret values never appear in responses, logs or the audit trail (the audit rows hold field names and the values of the
  non-secret fields, such as the new `llm.url`).
- **Probes** (`cti_api.services.secret_probes`, shared with `tools/ops/check_secrets.py`): one read-only call per provider, with
  a 45-second total limit; any exception becomes `FAIL "probe error (<type>)"` instead of a 500. AbuseIPDB and VirusTotal use a
  real lookup of `8.8.8.8` through the production code (`ioc_providers.lookup_*`), so a test costs one lookup from that
  provider's quota (hence a 30-second cooldown per provider on the Test endpoint). OTX is different: its indicator lookup is
  public (a fake key also gets HTTP 200), so it is probed with `GET /api/v1/users/me`, which rejects a fake key with 403.
- **Scrub**: `overlay.scrub_candidates()` returns the `.env` values and the overridden ones (and the master keys), longest
  first; `_scrub_secrets` and `newsletter_summary._log_detail` use it.

### 3.9 Machine API (P7b)

SIEM/TIP clients read indicators without a web login. Two read-only surfaces in `cti-api`, both token-only: the REST feed
`GET /api/v2/indicators` and the TAXII 2.1 server under `/taxii2/` (collection `indicators`; P7c adds `intel`, section
3.10). They share one
service layer and build STIX objects at read time (no stored object table). Auth is a bearer or Basic-password token from
`api_tokens` (sha256 hash, shown once, scope `indicators:read`, optional expiry, `max_tlp` filters what the token sees);
admins manage tokens at `/api/api-tokens` through the web proxy (Admin page, permission `manage_api_tokens`).
Pagination and TAXII `added_after` use a dedicated clock, `indicators.feed_changed_at`, kept by Postgres triggers on
`indicators` and `indicator_tags` so every write path moves it, and not by confidence or enrichment updates. The clock is
`clock_timestamp()` (statement time of the write), and a 60 s settle lag covers write -> commit. STIX ids are
`uuid5(NAMESPACE_DNS, "<type>:<value>")`, stored in `indicators.stix_id` and shared with the snapshot export. nginx forwards
`/taxii2/` and `/api/` to `api:8000` (since 0.8.22, see 3.9.1); the web BFF keeps only its own routes. Known
limitations (spec risks R7-R9): a hard delete is not a retraction (revoke via FP instead); un-revoking re-publishes the same
`indicator--` id without `revoked`; expiry is time-based and does not move the clock, so consumers evaluate `valid_until`.
Spec: `docs/superpowers/specs/2026-10-29-p7b-machine-api-design.md`.

#### 3.9.1 Personal access tokens (0.8.22)

A logged-in user can mint a personal access token (PAT) to call the whole `/api/*` surface from curl, Postman or a script,
acting as themselves. This is separate from the machine tokens above (`vrn_`, `api_tokens`, `/api/v2/*`, TAXII), which are
unchanged.

- Format `vrp_` + `secrets.token_urlsafe(32)`. Only the sha256 hex is stored in `personal_access_tokens` (migration
  `c4f1a9e2d7b3`) plus `token_prefix` (first 12 chars) for display; the plaintext appears once, in the create response,
  and never in logs or audit.
- `access` is `read` (GET/HEAD only, anything else is `403 "Read-only token"`, including read-only POSTs such as
  `/api/cve/cisa-lookup`) or `full`. Expiry is required: 1-365 days, default 90. At most 20 active (not revoked, not
  expired) tokens per user, else `409`.
- `get_current_user` has a `vrp_` branch next to the JWT path: it loads the user from Postgres on every request and builds
  the same `AuthedUser`, so role, permissions, client list (same fallback as login when the user has no `user_clients`
  rows) and the force-password-change state are live, not frozen at creation. A role change applies to the next call.
  Invalid, revoked, expired or user-missing tokens give `401 "Invalid or expired token"`, the same text as the JWT path.
- A PAT cannot manage PATs, change the password or log out (`403 "Not allowed with a personal access token"`). The user's
  own password change and an admin password reset revoke all of that user's PATs; role and client changes do not.
- Management: own tokens at `/api/auth/tokens` (JWT session only); admins list and revoke at `/api/admin/personal-tokens`
  (`manage_users`). Audit actions `pat_create` and `pat_revoke`. Web UI: avatar menu, "Personal access tokens"
  (`/account/tokens`); admin list under `/admin/tokens`.
- Routing: nginx sends `/api/` to cti-api, except `/api/proxy/` and `^/api/auth/(login|logout|me)$`, which stay on web
  (they read the httpOnly session cookie), and `= /api/auth/init`, which returns 404 publicly. Consequence: on the public
  host `/api/auth/me` with a PAT is answered by web and returns 401; test a PAT with e.g. `/api/articles`. Without nginx
  (dev) a Next `fallback` rewrite forwards the rest of `/api/` to `API_BASE_URL`, which also exposes `/api/auth/init`
  (dev only).
- `/api-docs` is stock Swagger UI (`swagger-ui-dist`) in its own tab. With Authorize filled with a PAT, requests go
  straight to `/api/...` and the shown curl is copyable; with Authorize empty they go through `/api/proxy` with the session.

### 3.10 Entity model (P7c)

One id per real-world thing: actors (`intrusion-set`), malware, tools, ATT&CK techniques (`attack-pattern`, identity =
technique id), CVEs (`vulnerability`), ATT&CK campaigns, sectors (`identity`, class) and ransomware victims (`identity`,
organization), countries (`location`). Tables (migration `1387fae00908`):

- `entities`: `type`, `name`, `external_id`, `stix_id` (fixed at creation; uuid5 of type and name for non-ATT&CK rows),
  `source`, `tlp`, `suppressed` (replaces the TA whitelist), `merged_into_id` (a merged tombstone), first/last seen.
- `entity_aliases`: unique per `(entity_type, alias_norm)`; `alias_norm` lowercases and collapses whitespace the same way
  in Python (`cti_core.entity.alias_norm`) and SQL.
- `relationships`: STIX SROs (`uses`, `targets`, `attributed-to`, ...) with `provenance` (`attack`, `analyst`,
  `ransomware`), `confidence` and `revoked_at`.
- `entity_mentions`: the only link table. An article, indicator or CVE mentions an entity with a `method`
  (`dictionary`, `llm`, `keyword`, `explicit`, `analyst`, `legacy`), the `matched_alias`, a `role` (countries) and
  `evidence`. `Article.mentions` and `mention_rows(*types)` are the reader helpers.
- `entity_watches` (per client), `entity_profiles` (LLM actor profile), `reference_snapshots` (Galaxy copies).

Writes go through `cti_core.entity.resolve` (alias lookup following `merged_into_id`, else create; safe under concurrent
workers); the SQL twin `entity_resolve` serves the compatibility views. Merge, split and suppress live in
`cti_core.entity.merge`: a merge repoints aliases, mentions, watches and relationships to the target and leaves a
tombstone; split restores the recorded aliases and mentions exactly; every operation is audit-logged. `cti-entity
merge-aliases` (`cti_core.entity.galaxy`) plans Galaxy merges with guards (two ATT&CK entities in one cluster, ambiguous
words, owned aliases, analyst-undone merges) and applies them through the same merge code. The Tier 1 dictionary is
built from the aliases of live entities.

The old tables `article_threat_actors`, `article_malware`, `article_ttps`, `article_cves`, `article_countries`,
`article_industries`, `indicator_threat_actors`, `cve_threat_actors`, `cve_ttps`, `ta_watchlist`, `ta_profiles` and
`ta_whitelist` are views over these tables, with `INSTEAD OF` triggers where 0.8.2/0.8.10 code writes them, so a code
rollback keeps working; the original tables are kept as `_legacy_*` until the release after 0.8.11. v1 endpoints read
mentions and keep their response shapes (names are entity names, industries are sector display names).

**Web (P7c-2).** Two pages replace TA Room and ATT&CK DB (their URLs redirect permanently, and the routes that only they
used were removed): `/intelligence/entities` (tabs per type, alias search, watched/suppressed, New entity, Navigator layer;
the ATT&CK sync card now lives on the MITRE heatmap page) and `/intelligence/entities/[id]` (hero KPIs, Overview with profile and relationship preview,
Relationships, Stories, Indicators, CVEs, Timeline, ATT&CK; Edit, Aliases, Merge with preview, Split, Suppress; a merged id
redirects). Every entity name elsewhere in the web is an `EntityChip` that links to `/intelligence/entities/[id]`. When a
response carries no id (older shapes, free text), the chip links to the resolve route, which calls
`GET /api/entities/resolve` (alias, external id, then name; follows `merged_into_id`) and redirects. **Rule W2: every value
that comes from an entity mention carries its `entity_id` end to end (API response fields such as `ArticleOut.entities`,
trending/spike `entity_id`, MITRE `row_ids`); resolving by name is only for text with no entity behind it.** Resolving by
name picks a different entity when two share a spelling, so a name lookup must never replace an id the API already has.
The PIR `malware` criterion matches malware and tool entities across all of an article's mentions, and the PIR form
picks entities by autocomplete.

Feed clocks follow P7b: triggers keep `feed_changed_at` on `entities`, `relationships` and `stories` (also on alias and
mention inserts, deletes and repointing updates, and on suppress/merge/TLP changes of an entity for the relationships and
stories that reference it). `/api/entities` and `/api/relationships` (web JWT, permission `manage_entities` for writes)
serve the analyst side; tokens with scope `intel:read` read `GET /api/v2/entities`, `GET /api/v2/relationships` and the
TAXII collection `intel` (entities, relationships, one `report` per story, indicators; refs filtered to objects the
token's TLP can see; merged and suppressed entities published `revoked`). Spec:
`docs/superpowers/specs/2026-10-29-p7c-entity-model-design.md`.

### 3.11 Hunting packs (P7e)

A hunting pack is built on demand for a story or an entity (`cti_api.services.hunt_pack`): the ATT&CK techniques and active
indicators of the anchor become template Splunk SPL over the CIM data models (no LLM), plus the Sigma rules from
`sigma_rules` whose ATT&CK tags match the techniques, downloadable as a zip. `GET /api/hunt-packs/...` serves the web
(`view_ioc`), `GET /api/v2/hunt-packs/...` serves tokens with scope `hunt:read` (TLP per token). An analyst can ask the LLM
(task `hunt_hypothesis`, no indicator values sent) for a hypothesis draft, stored in `hunt_hypotheses`. `sigma_rules` is
filled from the SigmaHQ snapshot committed in `cti-core` (loaded by the API bootstrap when the table is empty, or with
`cti-sigma import`) and refreshed by the weekly Celery task `sigma.sync` (maintenance queue, Sunday 03:30), which keeps the old
rules when the download fails its guards. Spec: `docs/superpowers/specs/2026-11-04-p7e-hunting-packs-design.md`.

### 3.12 Intelligence pages: PIR campaigns, exports, entity ordering (0.8.16)

- **PIR campaign match.** `GET /api/pir?include_campaigns=true` attaches the matching campaigns to each PIR by running the
  uncached campaign pipeline. The PIR page fetches the plain `GET /api/pir` first and the `include_campaigns=true` variant in
  the background, so coverage is computed twice per page load. PIR to campaign links carry `&days=30`, which the Campaign
  clusters page reads as `?days=`.
- **Exports.** `GET /api/sr/entries/export` and `GET /api/iocs/export` return CSV; both require `export_data`, write an
  audit row (`AsyncAuditLogRepo.write`, then commit) and neutralise cells that start with a formula character. The IOC export
  stops at 50 000 rows and sets `X-Export-Truncated` when cut; the Source reliability export is capped at 5 000 rows (one row
  per source) and has no truncation header.
- **Entities `sort=mentions`.** The list orders by the number of mentions in the last 30 days (descending); ties are broken
  by name, then id. `total` is returned on the first page only (`null` once a cursor is sent). The 30-day count scans `entity_mentions`, so its cost grows with the total number of mentions (about 50 ms per page with 200 000
  mentions on a local copy, no extra index).
- `PUT /api/rfi/{id}` and `PUT /api/pir/{id}` treat an explicit `null` as "clear" for nullable fields; a `null` on a required
  field is ignored.

## 4. Data stores and access patterns

Postgres is reached through two drivers: **sync psycopg** in Celery and the CLI (`cti_core.db.engine.
sync_session`), and **async asyncpg** in FastAPI (`deps.get_db`). The schema has about 70 tables; the hot ones:

| Table | Key | Written by | Read by |
|---|---|---|---|
| `scraper_config` | `scraper_id` | API (control plane) | beat (once, at import), `Runner` (every run), API |
| `scraper_runs` | `run_id` | `Runner.execute` (start, finish) | API (`/scrapers`), `scraper.health_digest` |
| `scraper_seen` | `dedup_key` = sha256(`scraper_id`, raw key) | `Runner` via `DedupStore` (reserve, commit, release) | `Runner` |
| `articles` | `url_hash` (unique) | `enrich.article` (`ArticleRepo.upsert`) | API, reports, PIR alerts |
| `entities` (+ `entity_aliases`, `relationships`, `entity_watches`, `entity_profiles`) | `id`; aliases unique per `(entity_type, alias_norm)` | resolver (persist, ATT&CK sync, ransomware sink), `entity.alias_sync`, entity API | API (v1 readers, `/api/entities`, `/api/v2`, TAXII `intel`), Tier 1 dictionary |
| `entity_mentions` (replaces `article_countries`, `_industries`, `_threat_actors`, `_ttps`, `_malware`, `article_cves` and the indicator/CVE actor links, which are compatibility views since 0.8.11) | `id`; unique per article/indicator/CVE, entity and role | `enrich.article` persist, Tier 1 backfill, IOC tags, CVE links | API, reports, PIR, dashboards |
| `rejected_articles` | `url_hash` | `enrich.article` / `enrich.llm` (classifier rejects only since 0.8.11) | API (Filtered Articles: restore) |
| `enrich_jobs` | `(kind, url_hash)` unique | `enrich.article` (`classify`), `complete` (`ttp`), `enrich.llm` (reschedule, fail), `enrich.llm_dispatch` (lease), API (retry) | `enrich.llm`, `enrich.llm_dispatch`, API (`/api/enrich-jobs`, Data health queue); rows deleted when done |
| `llm_calls` | `id` | LLM client (one row per call: task, model, prompt version, tokens, latency, status `ok`/`empty`/`error`; purged after 90 days by `llm.purge_calls`) | API (`/data-health` LLM block) |
| `exec_briefs` | `brief_date` (Jakarta calendar date, one platform-wide row, no `client_id`) | `exec.brief_daily`, `POST /api/exec/brief` (replaces the day's row); purged after 30 days by `exec.purge_briefs` | API (`GET /api/exec/brief`, `/brief/dates`), Exec page |
| `indicators` (+ `indicator_sources`, `indicator_tags`, `indicator_threat_actors`, `indicator_feedback`; was `iocs*` before 0.8.11) | `(type, value)` | `enrich.article`, IOC feed sink, `ioc.enrich_pending` (the `enrichment` column) | API, `ioc.decay_sweep` |
| `techstack_entries` | `(name, client_id)` | API (techstack, catalog) | `new_cve` (`reference_data`), promotion, API |
| `cve_tracker` (+ `cve_references`, `cve_affected`, ...) | `(cve_id, client_id)` | `_cve_sink`, `_promote_live`, `cve.enrichment_sweep` | API (CVE tab, dashboards, export) |
| `cve_records` (+ `cve_record_products`) | `cve_id` | `cve.mirror_sync` | promotion, API (CVE DB) |
| `job_state` | key | `cve.mirror_sync` (cursor, pending retries) | `cve.mirror_sync` |
| `runtime_secrets` | `provider` (platform scope: `client_id` NULL) | API (`/api/secrets`) | `overlay.effective_settings()` in every process (30 s cache) |

Redis plays four roles at once:

| Key | Role | Written by | Read by |
|---|---|---|---|
| lists `scrape.*`, `enrich`, `notify`, `maintenance`, `cve` | Celery broker | beat, API (manual trigger, promote entry), `_article_sink` | workers; `_article_sink` (`LLEN enrich`) |
| `revoked_user:<sub>`, `revoked_jti:<jti>` | JWT revocation | API (logout, password/role/client change) | API, on every authenticated request |
| `cti:ratelimit:<domain>` | per-domain token bucket | `ScraperHttpClient` via `TokenBucket` | same |
| `cti:ratelimit:ioc-enrich:<provider>` | hourly lookup budget per reputation provider | `ioc.enrich_pending` via `TokenBucket` | same |
| `cti:beat:lock` | beat singleton | `beat_main` (acquire, renew) | `beat_main` |

## 5. Code paths to read

Read these in order. Each starts at a real entry point.

**1. Beat tick → one scraper run**

1. `apps/worker/src/cti_worker/beat.py`: `build_beat_schedule`
2. `apps/worker/src/cti_worker/tasks/scrape.py`: `run_scraper` (task `scrape.run`), via the `scrape.*` queue
3. `packages/cti-scraper/src/cti_scraper/runner.py`: `Runner.execute` → `_run_body` → `_handle_item`
4. `packages/cti-scraper/src/cti_scraper/sinks.py`: `dispatch` → `_article_sink` / other sinks

**2. `enrich.article` → stored article and alerts**

1. `apps/worker/src/cti_worker/tasks/enrich.py`: `enrich_article`, `_EnrichTask.on_failure`
2. `packages/cti-enrich/src/cti_enrich/pipeline.py`: `prepare`, `complete`; `jobs.py`: `run_job` (LLM jobs, `enrich.llm`); `apps/worker/src/cti_worker/tasks/llm_dispatch.py`: `dispatch`; `packages/cti-core/src/cti_core/llm/breaker.py`
3. `packages/cti-enrich/src/cti_enrich/stages/`: `classify`, `fetch_text`, `summarize`, `extract_iocs`,
   `extract_ttps`, `score`
4. `packages/cti-enrich/src/cti_enrich/routing.py`: `route`
5. `packages/cti-enrich/src/cti_enrich/stages/persist.py`: `persist` → `ArticleRepo.upsert`
6. `packages/cti-enrich/src/cti_enrich/stages/alert.py`: `route_alerts` → `cti_alerts.telegram.send_alert`

**3. Analyst opens a page → API → Postgres**

1. `apps/web/src/proxy.ts`: route guard
2. `apps/web/src/app/api/proxy/[...path]/route.ts`: cookie → Bearer
3. `apps/api/src/cti_api/deps.py`: `get_current_user`, `effective_client_id`, `ensure_client_access`
4. A router, e.g. `apps/api/src/cti_api/routers/articles.py`: `list_articles`
5. A repository, e.g. `packages/cti-core/src/cti_core/db/repositories/article.py`:
   `AsyncArticleRepo.list_filtered`

**4. CVE mirror sync**

1. `apps/worker/src/cti_worker/tasks/cve_mirror.py`: `cve_mirror_sync`
2. `packages/cti-core/src/cti_core/cve_mirror_sync.py`: `sync_once` → `_sync_locked` → `_process` →
   `apply_record`
3. `packages/cti-core/src/cti_core/cve_promotion.py`: `promote_record` → `_promote_live` / `_promote_shadow`

## 6. Design decisions

- **Lease-based dedup, marked after success.** `scraper_seen` rows start `in_flight` with a lease and become
  `done` only after the sink commits. A worker that crashes mid-item leaves an expired lease, and the next
  run takes the item again. The old system marked items before processing and lost them on failure.
- **Retry the whole run, not each request.** `ScraperHttpClient` does not retry. `Runner` turns
  `TransientFetchError` and `RateLimited` into a run status, and `scrape.run` retries the run with
  60 s → 600 s backoff (never shorter than `retry_after`). Retried runs are recorded as `beat_retry` /
  `manual_retry`. `ParseError` (the site changed) is never retried.
- **Stale ticks expire.** A scrape tick that waited longer than one schedule interval is dropped. This stops
  a thundering herd (and source bans) when a worker comes back after an outage. Other periodic tasks do not
  expire: late is better than lost.
- **Backpressure between ingest and enrichment.** Scrapers stop sending articles once the `enrich` queue is
  at `scraper.enrich_queue_max_depth`, instead of letting Redis grow without bound.
- **Commit before alerting.** The pipeline commits the article before calling `route_alerts`, so a Telegram
  failure cannot roll back stored intelligence.
- **Nothing that passed dedup is lost silently.** Classifier rejects land in `rejected_articles`, where analysts can
  review and restore them. Work that needs the LLM waits in `enrich_jobs` (P7g) instead of being parked as a failure: an
  outage means fields arrive later, the circuit breaker keeps the model to a few canaries, and the backlog drains without
  anyone pressing a button.
- **Sink chosen by item type.** Scrapers only yield typed items; `@sink_for` in one file decides where each
  type is stored. `fetch()` has no DB access, so scrapers stay testable with recorded HTTP fixtures.
- **One business-logic implementation.** Periodic tasks call the same `cti_api.services` functions as the API
  buttons, instead of duplicating them in the worker.
- **Strict configuration.** `Settings` uses `extra="forbid"` at every level: an unknown or misspelled key
  stops the process at start-up.

## 7. Known risks and open questions

1. **Cross-source repeats pay for full enrichment and re-alert.** Dedup keys are namespaced per scraper
   (`dedup.compute_dedup_key`), so the same URL from two feeds runs the whole LLM pipeline twice.
   `ArticleRepo.upsert` only increments `seen_count`, and `route_alerts` runs regardless of `seen_count`
   (only CVE-mention tracking checks it). Decide whether the second Telegram post is intended.
2. **An alert that fails after commit is dropped, not retried.** `send_alert` lets
   `telegram.error.NetworkError` propagate. That class derives from `TelegramError`, not
   `httpx.TransportError`, so it is not in `_TRANSIENT_ERRORS`. The task fails, `on_failure` sees the article
   already exists, and only a log line (`enrich_failed_after_persist`) remains. With several topics, the ones
   sent before the failure went out and the rest are lost. The article itself is safe.
3. **Backpressure counts queued messages only.** `LLEN enrich` excludes messages that workers have prefetched
   but not yet acknowledged. The default limit (2000) is described in the code as a first guess.
4. **Tenancy is per router, not per table.** Articles, IOCs and the article dashboard (`/api/dashboard`) are
   global. Only routers that call `effective_client_id` are scoped: cve, techstack, pir, rfi, pkg_vuln,
   ta_groups, catalog, cve_db, exec_dashboard, intelligence. Confirm that shared news and IOCs are meant to
   be visible to every tenant.
5. **Redis is on both the auth path and the ingest path.** Every authenticated request does a revocation
   `MGET`, and the same Redis is the broker, the rate limiter and the beat lock. A Redis outage takes down
   the UI and scraping together.
6. **The worker depends on the API package.** Periodic tasks import `cti_api.services` and run them with
   `asyncio.run`, which needs an engine reset after each call to avoid asyncpg pools bound to a closed loop
   (`_run_async`). The worker image ships the API code.
7. **The schedule is static.** Schedule and `enabled` overrides apply only after beat restarts.
   `Runner` re-checks `enabled` at run time, so disabling takes effect immediately; enabling a scraper or
   changing its schedule does not. The `/scrapers` page needs an API restart for new scrapers.
8. **CVE enrichment cost grows linearly.** `cve.enrichment_sweep` re-checks every true-positive CVE every
   3 hours with no freshness filter (Exploit-DB is the heaviest: per-CVE HTTP in batches of 5).
9. **Two CVE ingest paths coexist** with different matchers until cutover. Shadow mode exists to compare
   them; see `docs/CVE_END_TO_END.md` section 3.
10. **Keys managed from the admin page are read with a synchronous database call.** `effective_settings()` runs one small query
    per process every 30 seconds, also from the API event loop. The sync engine has a 5-second `connect_timeout` for that reason
    (it applies to every sync connection, Celery included), but a database that answers slowly still blocks the loop for that
    query.
11. **A revoked key left in `.env` comes back.** The `.env` value is the fallback for a process that starts while the database
    cannot be read, for a lost or changed master key, and for "Revert to .env". Rotating a key from the page does not touch
    `.env`: keep it equal to the active key, or blank, never the revoked one.
12. **Master key rotation is manual.** Put the new key first in `SECRETS_ENCRYPTION_KEYS` and keep the old one until every row
    has been saved again (nothing re-encrypts rows yet); dropping the old key early makes those rows undecryptable and the
    providers fall back to `.env`. An old token replayed from a backup is accepted (the payload has no version).
13. **`tools/ops/check_secrets.py` reads `.env` only.** After a key was changed from the page, use the Test button (it probes
    the effective value); the CLI keeps reporting the `.env` one (it now prints a note when the master key is set).
14. **The LLM probe proves reachability and the model, not always the key.** It calls `GET /models`, which some gateways serve
    without authentication (OpenRouter does), so a mistyped key can pass there.
15. **The production OpenAI client follows redirects** (`follow_redirects=True` is the SDK default), while the probe does not.
    An allow-listed gateway that answers 307/308 with another host would be sent the request body (article text); the
    `Authorization` header is dropped across origins. Left as is: turning redirects off could break gateways that rely on them.
16. **The `llm.url` allowlist is off when `ENVIRONMENT=dev`, which is also the default.** A prod `.env` that forgets
    `ENVIRONMENT=prod` loses the guard (`.env.prod.template` sets it). In `dev` the probe can also be used as a blind SSRF
    oracle by a superadmin.
17. **Two Intelligence reads grow with data.** `include_campaigns=true` on `/api/pir` is uncached, and `sort=mentions` on
    `/api/entities` scans `entity_mentions` for the 30-day count. Both are fine at current sizes; watch them if mentions or
    PIRs grow by an order of magnitude (a per-day mention rollup would be the next step).
