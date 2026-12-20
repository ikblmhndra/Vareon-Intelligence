# Vareon Intelligence

A Cyber Threat Intelligence platform. About 100 scrapers (RSS, websites, APIs, X/Twitter, GitHub) collect news
and threat signals; an NLP + LLM pipeline enriches them (relevance, threat actors, MITRE ATT&CK TTPs, IOCs,
countries, Admiralty confidence); the results are served by a web UI and an API and pushed to Telegram. It
replaces the old `ScraperNews` + `ScraperNewsWeb` systems. Current version: see `CHANGELOG.md` (also shown in the UI).

**What is in the UI**: Dashboard and Exec view, Newsroom (curated articles) and Intelligence (threat actors,
entities, indicators, hunting packs), CVE Tracker (monitored tech, CVE DB, tickets), X Intel, weekly Recap,
monthly Newsletter, Scrapers and Data Health (pipeline status), and Admin (clients, users, third-party keys).

```
beat (cron) -> scrape.* queues -> scraper fetch() -> dedup -> sink
            -> enrich queue -> classify, fetch text, summarize, IOCs, TTPs, score -> Postgres
            -> Telegram alerts / email;  FastAPI <- Next.js (BFF proxy) <- browser
```

Details: `docs/ARCHITECTURE.md`.

| Part | Contents |
|---|---|
| `apps/api` | FastAPI (REST, auth, multi-tenant, scraper control, machine API) |
| `apps/web` | Next.js (UI); the browser only talks to its `/api/proxy` |
| `apps/worker` | Celery: `worker` (RSS/API/notify/maintenance), `worker-cve`, `worker-browser` (Playwright), `worker-nlp` (enrichment), `beat` (schedule) |
| `packages/*` | `cti-core` (settings, models, LLM, IOCs), `cti-scraper` (framework + CLI), `cti-enrich`, `cti-alerts` |
| `scrapers/` | the scraper plugins, one file per source (auto-discovered) |
| `alembic/` | database migrations |
| `docker/`, `docker-compose.yml` | images, nginx (TLS), example compose-level env |
| `tools/ops`, `tools/seed` | operations scripts (deploy, backup, rollback) and seeding |
| `docs/` | see [Documentation](#documentation) |

## Deploy from scratch

For a new host with no existing data. The deploy script is idempotent: it is safe to re-run and **never**
deletes volumes or data.

### Prerequisites

- Linux with **Docker + the `docker compose` plugin**, `python3` (>= 3.9), `curl`, `git`.
- Outbound internet access: image registries (base images, PyPI during seeding), `raw.githubusercontent.com`/
  GitHub (ATT&CK catalog), scraper source sites, the LLM endpoint, `api.telegram.org`.
- About 6-9 GB of disk for the images (plus build cache) and RAM for `worker-nlp` (spaCy) + `worker-browser`
  (Chromium). The stack comes up in 4 GB of RAM at `*_CONCURRENCY=1`; plan for more with the default
  concurrency and real load.

### Steps

```bash
git clone https://github.com/ikblmhndra/Vareon-Intelligence.git cti-platform && cd cti-platform

cp .env.prod.template .env              # 1. fill in the values (key table below); chmod 600 .env
cp docker/stack.env.example docker/stack.env   # 2. change POSTGRES_PASSWORD, NGINX_TLS_HOSTS, ports

make fresh-deploy                       # 3. build + secret check + migrations + seed + admin + workers + beat + web + nginx
```

Rules for the files:

- `.env` = **application** configuration; `docker/stack.env` = **compose**-level variables (ports, tags,
  Postgres password). Do not mix them: the application rejects unknown keys and fails to start.
- The Postgres password in `docker/stack.env` **must match** the one in `DATABASE__URL` and
  `DATABASE__SYNC_URL`. Replace every `GANTI_INI` in `.env`. The script checks this before building.
- Never paste secret values into chat, tickets or logs; type them directly in an editor on the server.
- `AUTH__JWT_SECRET` and `AUTH__SESSION_SECRET_KEY` may be left empty: the script generates random values.

Options: `make fresh-deploy ARGS='--skip-build'` (images already built), `--skip-secret-check`,
`--skip-nginx` (if you already have your own reverse proxy; template: `docker/ops/nginx-cti.conf.example`).
`make fresh-status` shows the container status.

### Required keys

| Key in `.env` | Status | Notes |
|---|---|---|
| `LLM__API_KEY`, `LLM__URL`, `LLM__MODEL` | **required** | OpenAI-compatible endpoint; tested with `GET /models` (no generation) |
| `TELEGRAM__BOT_TOKEN`, `TELEGRAM__CHAT_ID`, `TELEGRAM__THREAD_IDS` | **required** | tested with `getMe`/`getChat` (no message is sent). `THREAD_IDS` = 23 topics (see `.env.example`); `thread_id` 0 = the main chat, so fill in each topic's id (Copy Link on the topic in Telegram, the last number) if you want them separate. `check_secrets` prints a NOTE if they are still piled together |
| `NVD__API_KEY` | optional | without a key you hit NVD's much lower public limit |
| `GITHUB__TOKEN` | optional | used by the GitHub scrapers (PoC, TTP) |
| `TWITTER__API_KEY` | optional | twitterapi.io, used by 4 Twitter scrapers that **share one credit balance**. twitterapi.io stopped on 2026-12-19 (every call returns HTTP 410) |
| `X__BEARER_TOKEN` | optional | official X API, only a fallback for twitterapi.io |
| `XDATAAPI__API_KEY` | optional | xdataapi.io, a replacement for twitterapi.io (same search syntax, its own key from https://xdataapi.io/dashboard). Choose it per scraper in the Scrapers tab (`provider` = `xdataapi`). Search is limited to 9 calls a minute |
| `OTX__API_KEY` | optional | |
| `GRAPH__*` | optional | email delivery (newsletter, CVE) via Microsoft Graph |
| `OIDC__*` | optional | SSO |
| `SECRETS_ENCRYPTION_KEYS` | optional | master key (Fernet, comma-separated: the first encrypts, all decrypt) for the keys managed on the admin page **Third-party Keys**. Empty turns that feature off and every key stays in `.env`. Generate with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` and keep it apart from the database backups |
| `SECRETS_LLM_URL_ALLOWED_HOSTS` | optional | hostnames (comma-separated) the admin page may set as a custom LLM URL outside `ENVIRONMENT=dev`; empty means no custom URL |

The script runs `tools/ops/check_secrets.py` (a read-only probe against each provider that never prints a
secret) before starting anything. Empty optional keys are reported as `SKIP`, not as failures.

Once `SECRETS_ENCRYPTION_KEYS` is set, a superadmin can change the third-party keys from
**Admin > Third-party Keys** without a restart; the `.env` values stay as the fallback (see
`docs/ARCHITECTURE.md` section 3.8). `check_secrets.py` still reads `.env` only.

### What the script does

1. Checks prerequisites and the contents of `.env`/`docker/stack.env`. 2. Builds the images. 3. Checks
secrets. 4. Postgres + Redis, schema migration, API. 5. Seeds the default reference data
(`tools/seed/reference/`: ~4000 threat actor names, APAC demonyms, IOC allowlist). 6. Creates the first admin
through `POST /api/auth/init`; the random password is written to `secrets/admin_password` (mode 600, never
printed). 7. Syncs the MITRE ATT&CK catalog. 8. Workers, then **beat last** (beat is what fires the schedule).
9. Web + nginx (self-signed certificate generated automatically).

### After it is up

1. Open `https://<first host in NGINX_TLS_HOSTS>`, log in as `admin` with the password from
   `secrets/admin_password`, **change the password in the UI, then delete that file**. The `auth/init`
   endpoint only works while there are no users; run the script before the host is exposed to the network.
2. Enter data through the UI. Without it some scrapers are idle by design:
   - **Admin**: clients + countries, other users;
   - **CVE → Techstack**: without a techstack, `new_cve` produces nothing;
   - **X Intel → Monitored Accounts**: without accounts, `monitor_x` skips its runs. This list feeds only
     the X Intel tab; the Telegram tweet alerts (`tweet_alerts_*`) use their own account lists (see
     `docs/ARCHITECTURE.md`, "X Intel vs tweet alerts").
3. The first time a scraper runs it uses *cold start* mode (at most 5 items per scraper). The Scrapers tab
   shows each scraper's status; scrapers missing their required data (point 2) show as `empty`/idle, which is
   expected.
4. Install the Postgres backup timer (`docker/ops/cti-pg-backup.*`) and run `verify`
   once. There is no scheduled backup by default.
5. Monitor: the Scrapers tab and `docs/SCRAPER_MAINTENANCE.md` (status meanings, troubleshooting).

### Deploy with a database from a backup (moving hosts)

For a new host whose database should be filled from a `tools/ops/pg_backup.py` backup instead of starting
empty:

```bash
# on the old host: create a backup (dump + .sha256, mode 600) and verify it
PG="docker compose --env-file docker/stack.env --profile app exec -T postgres"
python3 tools/ops/pg_backup.py --pg-exec "$PG" backup --dir ~/backups
python3 tools/ops/pg_backup.py --pg-exec "$PG" verify --file ~/backups/cti-<UTC>.dump

# copy the dump AND its .sha256 to the new host (the dump contains password hashes: never over an open channel)
scp ~/backups/cti-<UTC>.dump* user@new-host:/secure/path/

# on the new host, after .env and docker/stack.env are filled in:
make fresh-deploy ARGS='--restore-from /secure/path/cti-<UTC>.dump'
```

- The restore runs at step 3, after Postgres is up and **before** the API. A dump from an older migration
  revision is upgraded to the latest automatically when the API starts. A dump from a revision NEWER than the
  code is rejected by the migrations (run the same or newer code than the one that created the dump).
- It only runs against an **empty** database. If the database already has data, the script stops without
  changing anything. To overwrite an existing database add `--replace-db` (deletes all data; when run
  interactively it asks you to type `timpa`).
- No new admin is created: log in with a user from the backup. The script prints the list of usernames.
- Carried over as-is: old passwords, test data, and scraper overrides (`scraper_config`: schedule,
  `max_items`). Change passwords and clean up test data before production use.
- Scraper dedup (`scraper_seen`) lives in Postgres and is carried over, so there is no flood of "cold start"
  items. Redis is not part of the backup (its contents are transient).
- The Postgres password on the new host may differ from the old one: the backup does not carry database
  roles or passwords.

### Full reset (deletes ALL data)

There is deliberately no `make` target for this. If you really need to start over on a practice host:

```bash
docker compose --env-file docker/stack.env --profile app down -v   # -v = delete the Postgres/Redis volumes
rm -rf secrets                                                     # old admin password
```

## Documentation

| File | What it is for |
|---|---|
| `docs/ARCHITECTURE.md` | runtime topology, data flows, access patterns, code paths, design decisions and known risks |
| `docs/CI_CD.md` | CI and **automatic CD to production** (self-hosted runner, `make deploy`, automatic rollback) |
| `docs/prod-upgrade/<version>.md` | per-release upgrade notes: migrations, new `.env` keys, manual steps, rollback |
| `docs/ADDING_A_SCRAPER.md` | adding a new scraper |
| `docs/SCRAPER_MAINTENANCE.md` | keeping running scrapers healthy: statuses, diagnosis, fixes |
| `docs/CVE_END_TO_END.md` | the CVE pipeline end to end (start here for anything CVE) |
| `docs/CVE_TRACKER_FLOW.md` | CVE Tracker tables, tickets, API rules and invariants |
| `docs/CVE_TECH_MATCHING.md` | the Tech column in the CVE Tracker: problem, root cause, solution, limits |
| `docs/ROADMAP.md` | open, live and parked roadmap items (`ROADMAP #N` in code) |
| `docs/superpowers/specs/` | design specs of shipped features (P2-P7, redesign, logbook) |
| `docs/openapi.json` | generated API contract (`tools/export_openapi.py`) |

## Updating production

Merging to `main` deploys automatically once CI is green (`docs/CI_CD.md`); `make deploy` does the same by hand
(backup, build, migrate, health check, rollback on failure). Before merging a release, read its
`docs/prod-upgrade/<version>.md` and set any new required `.env` keys on the host first, or the app refuses to start.

## Local development

Python 3.12 + [uv](https://docs.astral.sh/uv/); the web app uses pnpm (Node 22).

```bash
uv sync --extra dev --locked
docker compose up -d                                  # Postgres + Redis only; the app runs on the host
cp .env.example .env                                  # local config; point the postgres/redis hosts at localhost
uv run alembic upgrade head
uv run uvicorn cti_api.main:app --reload              # API on :8000
cd apps/web && pnpm install --frozen-lockfile && pnpm dev   # UI on :3000
```

Checks (the same as CI):

```bash
uv run pytest tests/unit tests/contract packages      # fast, no Docker
uv run pytest tests/integration                       # needs Docker (testcontainers), ~7 minutes
uv run ruff check . && uv run ruff format --check .
uv run mypy packages/cti-core/src packages/cti-scraper/src
cd apps/web && pnpm lint && pnpm exec next typegen && pnpm exec tsc --noEmit && pnpm build
```

After changing an endpoint or response schema, regenerate the API contract (CI fails on drift):
`uv run python tools/export_openapi.py`, then `cd apps/web && pnpm run gen:api`.

Scrapers: `uv run cti-scraper list | dry-run <id> | run <id>`; adding one is in `docs/ADDING_A_SCRAPER.md`.

Pre-commit installs `gitleaks` (`.pre-commit-config.yaml`): commits containing secret patterns are rejected.
