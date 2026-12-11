# Plan: Home screen, phase 1 (market data and watchlist)

Status: **in progress**. Steps 1 to 6 are done; the table below tracks each step.

Phase 1 of [home-screen-analysis.md](home-screen-analysis.md), which holds the design. This file only orders the
work. Phase 1 is backend only: it ends at tested endpoints (`GET /coins`, `GET /coins/{id}`, the `/watchlist`
routes) and a running sync process.

## How the work is split

- **One step = one branch = one PR**, merged into `master` in the order below. A step starts from an
  up-to-date `master`, after the previous step is merged.
- **Tests first**, as `AGENTS.md` asks: write or update the tests, see them fail for the expected reason, then
  implement until they pass.
- **Definition of done, for every step:** `just test` (from step 1 on) and `uv run pre-commit run --all-files`
  pass locally, and the docs the step affects are updated (`README.md`, `api/README.md`, `AGENTS.md`, the
  `fastapi-router` skill). CI doesn't run tests yet (open decision 8 in the design), so the local run is the
  only gate.
- PRs are opened on GitHub (`gh` isn't installed locally).
- **Each step is written as a Linear issue.** Its title, Goal, Scope, Acceptance and Tests are the issue's
  content, plus an optional **Decided design** section when the step's key decisions are worth having in the
  issue itself. They stand alone, naming files and design sections in plain text instead of linking them. The
  line under the title maps to the issue's fields (branch, blocking relations). **Release** is plan context:
  post it on the issue as a comment.

| # | Issue title | Branch | Blocked by | Manual release step | Status |
| --- | --- | --- | --- | --- | --- |
| 1 | Step 1 · Database tests against Postgres | `home/1-test-db` | — | — | done |
| 2 | Step 2 · Coin catalogue and price history | `home/2-coin-catalogue` | 1 | — | done |
| 3 | Step 3 · Price sync process | `home/3-sync-process` | 2 | **Yes:** start `sync` on the server | done |
| 4 | Step 4 · Price series | `home/4-price-series` | 2 | — | done |
| 5 | Step 5 · Watchlist domain and tables | `home/5-watchlist-storage` | 2 | — | done |
| 6 | Step 6 · Default watchlist at sign-up | `home/6-default-watchlist` | 5 | **Yes:** recreate the prod database | done |
| 7 | Step 7 · Watchlist endpoints | `home/7-watchlist-endpoints` | 4, 6 | — | — |

Steps 3, 4 and 5 only depend on step 2, so their order among themselves can change.

## Steps

### Step 1 · Database tests against Postgres

Branch `home/1-test-db` · blocked by nothing · design: `api/docs/home-screen-analysis.md`, section "Database
tests"

#### Goal

The backend tests can run against a real Postgres, so the SQL that fakes can't check gets tested: repository
queries, CHECK constraints and the migrations. The rest of the suite keeps running against fakes.

#### Decided design (2026-11-29)

- **A `vce_test` database on the dev Postgres container.** Same server as dev (`localhost:5433`), separate
  database, recreated on every run. No container per run, so no new dependency and no startup cost.
  - The fixture drops the database, so it refuses a name that doesn't end in `_test`. A mistyped
    `TEST_DATABASE_URL` can't wipe dev.
- **Built by the real migrations.** `alembic upgrade head`, then `command.check`. The tests run against what
  prod runs, and a model change without a migration stops the run with the list of differences, before any
  test uses the database (`pytest.exit`, like the fixture's other guards).
- **An outer transaction per test, commits become savepoints.** Sessions join it with
  `join_transaction_mode="create_savepoint"`, and it's rolled back after the test. Services and
  `SqlAlchemyUnitOfWork` run unchanged, nothing is committed, and nothing needs cleaning up.
  - Accepted limits: no real lock-contention tests (they stay on the fakes), `now()` is frozen per test, and
    one test run at a time.
- **Database tests are `async def`**, through the `anyio` plugin that's already installed. The outer
  transaction's connection only works in the event loop that created it, which `asyncio.run(...)` per call
  can't share.

#### Scope

- **Fixtures** (`api/tests/conftest.py`):
  - `migrated_database_url` (session scope): the `_test` name guard; `DROP DATABASE … WITH (FORCE)` and
    `CREATE DATABASE` in autocommit; `alembic upgrade head`; `command.check`, stopping the run on a mismatch.
  - `anyio_backend`, `sessionmaker` (the outer transaction), `uow`.
  - A clear stop with a hint when the `db` container isn't reachable.
- **Running the tests:**
  - A `db` marker, registered in `api/pyproject.toml`. `-m "not db"` skips the database tests.
  - A `just test` recipe that runs pytest. It doesn't start the `db` container: that's left to `just rundev`
    or `docker compose … up -d db`, so a test run never touches the dev containers.
- **First database tests**, on code that already exists:
  - `UsersRepository`, the email-lowercase CHECK constraint, and a `UniqueViolation` inside the outer
    transaction;
  - `RefreshTokenRepository`: `consume` returns a token once, `revoke_family` deletes only that family,
    `delete_expired_for_user` keeps valid tokens and other users' tokens, and deleting a user cascades to their
    tokens. Two `consume` calls racing on separate connections stay on the fakes.
- **Docs:** `README.md` and `api/AGENTS.md` describe `just test`, `-m "not db"` and the `db` container.
- Out of scope: a CI workflow that runs the tests.

#### Acceptance

- `just test` runs the database tests against a fresh, migrated `vce_test`, and leaves the dev database
  untouched.
- A model change without a migration stops the run with one message listing the differences.
- A database name that doesn't end in `_test` stops the run before anything is dropped. A stopped `db`
  container stops it with a hint, not a stack trace.
- The existing tests behave exactly as before, and `-m "not db"` runs them without Docker.

#### Tests

Written first:

- `api/tests/user/test_repository.py`
- `api/tests/auth/test_repository.py` (characterization tests of existing code: they pass from the start)

#### Release

Nothing changes in prod. The PR touches `api/`, so CI rebuilds and Watchtower restarts the API with the same
behaviour.

### Step 2 · Coin catalogue and price history

Branch `home/2-coin-catalogue` · blocked by step 1 · design: `api/docs/home-screen-analysis.md`, sections "Coin
catalogue", "Prices (new): `coin_price`" and "Changes to the `coins` package"

#### Goal

The `coin` table describes coins, never their prices: every price, including the current one, is a row in
`coin_price`. The catalogue becomes a fixed, reviewed list of CoinGecko ids, and the coin endpoints become
read-only, so look-alike tokens can't be added and coins can't be deleted through the API.

#### Decided design (2026-11-29)

- **Prices live only in `coin_price`.** The current price is the newest row per coin. There's no snapshot on
  `coin`, so the two can't disagree, and an older price can never overwrite a newer one.
  - `latest` reads it with one `LATERAL` primary-key lookup per coin. Never `DISTINCT ON (coin_id)`: Postgres
    would read the whole history.
- **The catalogue is `CATALOGUE_COIN_IDS` in the code:** 20 CoinGecko ids, no stablecoins (cash is USD, so a
  coin pegged to 1 USD adds nothing). Changing it is a reviewed commit, never an endpoint.
- **`sync_coins` keeps `coin` in line with the list**, from the same `/coins/markets` call that brings the
  prices: it upserts the catalogue fields, then appends the prices, in one transaction. Each table still has
  one writer.
- **A price's time is CoinGecko's `last_updated`**, inserted with `ON CONFLICT (coin_id, ts) DO NOTHING`, so a
  coin CoinGecko hasn't updated adds no row.
- **The API stops calling CoinGecko.** Only the sync process does (step 3).
- **The migration empties `coin`.** Today's rows were added by symbol and may include look-alike tokens.
  Nothing references coins yet, and the sync refills the catalogue from the list.

#### Scope

- **Data model and migration (`0010`):**
  - `coin`: add `image_url`; `max_supply` becomes `Numeric(38, 18)`; drop `current_price`, `market_cap`,
    `circulating_supply`, `total_supply` and `last_updated`; delete all rows.
  - Create `coin_price` (`coin_id`, `ts`, `price Numeric(38, 18)`, primary key `(coin_id, ts)`).
- **Domain:** `Coin` (catalogue only), `CoinPrice`, and `CATALOGUE_COIN_IDS` in `api/vce/coins/catalogue.py`.
- **CoinGecko adapter:** `CoinSyncData` and `get_markets` (batches of 250 ids, `page=1`, `Decimal` parsing,
  `raise_for_status`), replacing `get_coins_data` and `get_coin_ids_from_symbol`.
- **Repositories:** `CoinRepository.upsert` and `existing_ids`; `CoinPriceRepository.add` and `latest`;
  `uow.coin_prices`; the matching fakes in `api/tests/fakes.py`.
- **Service:** `sync_coins` replaces `refresh_coins`; `get_catalogue` and `get_coin` serve the endpoints.
- **Coin API:**
  - `GET /coins` and `GET /coins/{id}` (404 for an unknown id), catalogue fields only, no login needed.
  - Removed: `POST /coins`, `DELETE /coins/{id}`, `GET /coins/{symbol}`, with `add_coins`, `delete_coin`,
    `CoinCreate`, `InvalidCoinSymbol` and `CoinAlreadyExists`.
  - The API's CoinGecko client (`lifespan`, `CoinClient`) goes. The `fastapi-router` skill drops `CoinClient`.
- Out of scope: running the sync periodically (step 3); `series` (step 4).

#### Acceptance

- `coin` holds only catalogue data, and every price is a `coin_price` row. One `sync_coins` call fills both for
  the 20 listed coins.
- A repeated sync adds no duplicate prices and never puts an older price back. A changed name or image updates
  the coin.
- The coin API is read-only and returns catalogue fields only. Nothing in the API calls CoinGecko.
- `alembic check` finds no differences, and sign-up, login and sessions behave exactly as before.

#### Tests

Written first (they replace today's add, get, delete and refresh tests):

- `api/tests/coins/test_services.py`
- `api/tests/coins/test_coingecko.py`
- `api/tests/coins/test_router.py`
- `api/tests/coins/test_repository.py` (`db`: `latest`, `add`, `upsert`)

#### Release

The migration runs on deploy and empties prod's `coin` table. Until step 3 is released nothing runs the sync,
so `GET /coins` returns an empty catalogue. Nothing in the web app calls the coin endpoints, so users see no
change.

### Step 3 · Price sync process

Branch `home/3-sync-process` · blocked by step 2 · design: `api/docs/home-screen-analysis.md`, sections "The
sync process" and "Coin catalogue" ("Why no seed script at API start")

#### Goal

Prices stay fresh without the API ever calling CoinGecko: a separate process, `vce-sync`, runs `sync_coins`
every 5 minutes, in dev and in prod. A CoinGecko outage never stops it, and never affects the API.

#### Decided design (2026-11-29)

- **A container of its own**, `sync`: the API's image with `command: ["vce-sync"]`.
  - Not the API's `lifespan`: that would start one loop per worker process, and API restarts would stop it.
  - Not a task queue: this is one periodic job with one CoinGecko call per run.
- **No seed script at API start.** The API's startup depends only on the database. A seed calling CoinGecko
  would take login and sign-up down whenever CoinGecko is, and crash-loop under `restart: always`.
- **A failed run is logged and retried on the next one.** Each run writes in one transaction, so stopping
  mid-run leaves nothing half-written.
- **The interval is measured from the end of a run**, so runs never overlap.
- **An optional `COIN_API_KEY`**, sent as the `x-cg-demo-api-key` header when it's set.
- **`init: true` on the `sync` service**, so `docker stop` ends it at once. As PID 1 without a SIGTERM
  handler, it would ignore the signal and be killed after 10 seconds.

#### Scope

- **Script:** `api/vce/scripts/sync.py` (`run()` loop, `main()`), and the `vce-sync` entry point in
  `api/pyproject.toml`.
- **CoinGecko client:** `new_coingecko_client()` in `api/vce/coins/coingecko.py`, adding the API key header.
- **Settings:** `COIN_SYNC_INTERVAL_SECONDS` (default 300) and the optional `COIN_API_KEY` in
  `api/vce/settings.py`; `COIN_API_KEY` in `.env.example`, commented as optional.
- **Compose:**
  - Dev: a `sync` service in `docker-compose-dev.yaml`, bind-mounting `./api/vce` like `api`.
  - Prod: a `sync` service in `docker-compose-prod.yaml` on `vce-api:prod`, with the Watchtower label so new
    images restart it too.
- **Docs:** the `sync` service in `README.md` and `api/README.md`.
- Out of scope: monitoring or alerting beyond the container logs.

#### Acceptance

- In dev and prod, `sync` keeps `coin_price` growing every 5 minutes, without any involvement of the API.
- With CoinGecko unreachable, every run logs an error and the process keeps running. The API is unaffected.
- Stopping the container never leaves half-written prices.
- The API key header is sent only when `COIN_API_KEY` is set.

#### Tests

Written first:

- `api/tests/coins/test_coingecko.py`: the API key header.

`run()` builds its own engine from the app settings, so it isn't unit-tested; it's checked against the dev
stack.

#### Release

The image deploys automatically, but **compose changes don't**. On the server, after the merge:

```sh
git pull
just runprod -d   # creates the new sync container; unchanged containers are left running
```

Then check `docker logs sync`: the first run should log no errors. `GET /api/coins` should return 20 coins.
Check the request count against the CoinGecko plan in its dashboard after a day.

### Step 4 · Price series

Branch `home/4-price-series` · blocked by step 2 · design: `api/docs/home-screen-analysis.md`, section "Price
series: prices as of a time grid"

#### Goal

The chart and the sparklines can read each coin's price as of each point of a time grid, at a cost that never
grows with the price history.

#### Decided design (2026-11-29)

- **Prices as of points, not buckets.** Each point's price is the coin's newest sample at or before it. So gaps
  carry the last price forward, the first point uses the last price before the range, and the last point
  (`now`) equals `latest()`.
- **Python decides when, SQL decides what.** `time_grid` builds the points. `series` sends them as one array
  parameter, and `unnest` + `JOIN LATERAL` do one primary-key lookup per coin and point.
- **The grid is aligned to whole steps in UTC and ends at `now`**, so two requests a minute apart share every
  point but the last.
- **`time_grid` lives in `api/vce/utils.py`**, because the portfolio and watchlist packages both use it.

#### Scope

- **Grid:** `time_grid(start, end, step)` in `api/vce/utils.py`.
- **Repository:** `CoinPriceRepository.series(coin_ids, grid)`, and its fake.
- Out of scope: `ChartRange` (phase 2); the services that call `series` (step 7).

#### Acceptance

- `time_grid` returns points aligned to whole steps and ending at `end`, matching the design's run-through
  table (e.g. `1H` at `now = 10:07:30` gives 13 points, 09:10 to 10:05, then 10:07:30).
- `series` returns each coin's price as of each point: carried over gaps, taken from before the range at the
  first point, left out before a coin's first sample, and equal to `latest()` at the last point.
- Nothing else changes behaviour.

#### Tests

Written first:

- `api/tests/test_utils.py`
- `api/tests/coins/test_repository.py` (`db`: the five `series` tests from the design)

#### Release

No behaviour change. Nothing calls `series` until step 7.

### Step 5 · Watchlist domain and tables

Branch `home/5-watchlist-storage` · blocked by step 2 · design: `api/docs/home-screen-analysis.md`, sections
"Watchlist (new): `watchlist` and `watchlist_item`" and "Domain classes" (`watchlist/domain.py`)

#### Goal

The storage half of the `watchlist` package: a user's watched coins in display order, with the rules in the
domain class, persisted by SQLAlchemy without change-tracking of our own.

#### Decided design (2026-11-29)

- **`Watchlist` is mapped to a `watchlist` parent row**, one per user, with its items as a relationship.
  SQLAlchemy stores added, removed and reordered items, and the parent row is what edits lock.
- **The rules live in the domain class:** each coin once, positions always 0..n-1 in list order, add and remove
  idempotent, and reorder only with exactly the watched coins (`WatchlistOrderMismatch` otherwise).
- **The domain rewrites the positions**, not SQLAlchemy's `ordering_list`, so the rules are tested without a
  database. There's no unique constraint on `position`, because a reorder renumbers several rows in one flush.
- **`WatchlistItem` doesn't take a `user_id`.** The relationship fills it in on flush, so it can't disagree
  with its watchlist.
- **Plain mapped classes**, like `User` and `Coin`, not pydantic dataclasses: SQLAlchemy instruments their
  attributes.

#### Scope

- **Data model and migration (`0011`):** `watchlist` (`user_id` primary key → `user.id`, `ON DELETE CASCADE`)
  and `watchlist_item` (→ `watchlist`, → `coin`, both `ON DELETE CASCADE`; `position`; primary key
  `(user_id, coin_id)`).
- **Domain:** `Watchlist`, `WatchlistItem` and `WatchlistOrderMismatch` in `api/vce/watchlist/`.
- **Persistence:** `orm.py`; the mappers in `api/vce/orm.py` (`items` ordered by `position`, `lazy="raise"`,
  delete-orphan); `WatchlistRepository` (`get`, `add`, `lock`); `uow.watchlists`; the fakes.
- Out of scope: the default watchlist at sign-up (step 6); services and routes (step 7).

#### Acceptance

- A watchlist keeps each coin once, in order, with positions 0..n-1 after any add, remove or reorder.
- A reorder that misses, adds or repeats a coin is rejected and changes nothing.
- Add, remove and reorder persist through the relationship, and deleting a user deletes their watchlist.
- `alembic check` finds no differences, and nothing else changes behaviour.

#### Tests

Written first:

- `api/tests/watchlist/test_domain.py`
- `api/tests/watchlist/test_repository.py` (`db`)

#### Release

The migration creates two empty tables. No behaviour change.

### Step 6 · Default watchlist at sign-up

Branch `home/6-default-watchlist` · blocked by step 5 · design: `api/docs/home-screen-analysis.md`, section
"Sign-up: every user starts with a wallet and a watchlist"

#### Goal

No user exists without a watchlist: every sign-up, by password or by a first GitHub login, creates the user and
the default watchlist in one transaction. The wallet and the sign-up cash follow in phase 2.

#### Decided design (2026-11-29)

- **The auth services create it, and the domains stay apart.** `_add_new_account(user, uow)` in
  `api/vce/auth/services.py` is the one place a user is added. `auth/domain.py` doesn't import `watchlist`,
  and `User` stays credentials only.
- **Not a call into a watchlist service.** A service opens its own unit of work, and blocks can't nest. The
  watchlist has to be stored in the same transaction as the user, so a failed sign-up leaves nothing behind.
- **Default coins: Bitcoin and Ethereum**, filtered to those in the catalogue (the watchlist rows have a foreign
  key to `coin`). A sign-up in the first seconds of a fresh deploy, before the first sync run, gets an empty
  watchlist. That's accepted.
- **No data migration for existing users.** The databases are recreated at this release instead.

#### Scope

- **Sign-up:** `_add_new_account` adds the user and
  `Watchlist.default(user.id, await uow.coins.existing_ids(DEFAULT_WATCHLIST_COIN_IDS))`.
  `register_with_password` and `_register_github_user` call it instead of `uow.users.add`.
- **Settings:** `DEFAULT_WATCHLIST_COIN_IDS = ("bitcoin", "ethereum")` in `api/vce/settings.py`.
- Out of scope: the wallet and the sign-up cash (phase 2).

#### Acceptance

- Every new user, by password or by GitHub, has a watchlist with the default coins that are in the catalogue.
- A sign-up that fails leaves neither a user nor a watchlist.
- Login, GitHub linking and sessions behave exactly as before.

#### Tests

Written first:

- `api/tests/auth/test_password_auth.py`
- `api/tests/auth/test_github_login.py`

#### Release

This is where the databases are recreated, because users created before this step have no watchlist, and step
7 expects every user to have one. **Both steps below delete all data and can't be undone.**

- **Dev**, on your machine, after merging:

  ```sh
  docker compose --env-file .env.dev -f docker-compose-dev.yaml down
  docker volume rm <project>_dev_db   # the name is in `docker volume ls`
  just rundev
  ```

- **Prod**, on the server, once the new image is deployed: the same with `.env.prod`,
  `docker-compose-prod.yaml` and the `prod_db` volume, then `just runprod -d`. Everyone has to sign up again.
  The sync process refills the catalogue on its first run.

### Step 7 · Watchlist endpoints

Branch `home/7-watchlist-endpoints` · blocked by steps 4 and 6 · design: `api/docs/home-screen-analysis.md`,
sections "Endpoints", "One source for every 24 h change" and "Domain classes" (`watchlist/domain.py`)

#### Goal

A logged-in user can read their watchlist with each coin's current price, 24 h change and 24 h sparkline, and
can add, remove and reorder coins. Phase 1 ends here, with endpoints ready for the web app's watchlist.

#### Decided design (2026-11-29)

- **One source for every 24 h change:** the price now against the price as of 24 h ago, both from
  `coin_price`. CoinGecko's own 24 h change isn't used, so the watchlist agrees with the chart and the header.
  Without a price 24 h old, the change is `null`, never a shorter change labelled "24 h".
- **The sparkline is `series` on `time_grid(now − 24h, now, 1h)`.**
- **Adding and removing are idempotent:** both answer 204 whether or not anything changed. Whether the coin is
  in the catalogue is the service's check (404), because the domain doesn't see the catalogue.
- **Reorder takes the full list.** A client working from a stale list gets 409 and reloads, instead of
  silently adding or dropping coins.
- **Edits lock the watchlist row first**, so two browser tabs editing one watchlist take turns.
- **Decimals are JSON strings**, and each coin carries `price_at`, so the UI can flag stale prices.

#### Scope

- **Services** (`api/vce/watchlist/services.py`): `get_watchlist`, `add_coin`, `remove_coin`, `reorder`.
- **Watchlist API** (`/watchlist`, `CurrentUser` on every route, following the `fastapi-router` skill):
  - `GET /watchlist`: `[{ coin, price, price_at, change_24h_percent, sparkline }]` in position order.
  - `PUT /watchlist/{coin_id}`: 204; 404 for a coin not in the catalogue.
  - `DELETE /watchlist/{coin_id}`: 204.
  - `PUT /watchlist`: 204; 409 when the body isn't exactly the watched coins.
  - Schemas (`WatchlistEntry`, `WatchlistOrder`); the router included in `api/vce/app.py`.
- Out of scope: the web app's watchlist UI.

#### Acceptance

- A logged-in user gets their watchlist in order, each coin with its price, `price_at`, 24 h change and a 24 h
  sparkline.
- Adding and removing are idempotent. An unknown coin gets 404, a reorder that isn't exactly the watched coins
  gets 409, and a request without a token gets 401.
- A coin without a price 24 h old reports no 24 h change rather than a shorter one.
- The existing endpoints behave exactly as before.

#### Tests

Written first:

- `api/tests/watchlist/test_services.py`
- `api/tests/watchlist/test_router.py`

#### Release

New endpoints only. Nothing in the web app calls them yet.

## Release plan

### Every merge is a release

On every push to `master` that touches `api/`, CI builds and pushes `vce-api:prod`. Within a minute,
Watchtower restarts the `api` container on it (and `sync` from step 3 on), and the container runs the
migrations on start. So:

- **Merge one PR at a time, and check prod after each:** `docker logs api` shows the migrations applied with
  no errors, and the endpoints answer.
- **Each step must leave prod working on its own.** The order above guarantees it: a step never depends on a
  later one.
- **Compose and env changes need a manual step** on the server (step 3). Watchtower only swaps images.

### Release timeline

| After merging | Prod changes | Manual step |
| --- | --- | --- |
| 1 | none | — |
| 2 | `coin` emptied and reshaped, `coin_price` created, write endpoints removed | — |
| 3 | prices start flowing every 5 minutes | `git pull` and `just runprod -d` on the server, check `docker logs sync` |
| 4 | none | — |
| 5 | `watchlist` tables created, empty | — |
| 6 | new users get the default watchlist | **recreate the prod database** (and dev) |
| 7 | `/watchlist` endpoints live | — |

### If a release goes wrong

Images are only tagged `:prod`, so a rollback is a revert:

- **A step without a migration (1, 3, 4, 6, 7):** revert the PR on `master`. CI and Watchtower deploy the
  previous code within minutes.
- **A step with a migration (2, 5):** downgrade the database **before** the reverted image starts. The old
  code doesn't know the newer migration, and `vce-migrate` would fail to start it. While the broken release is
  still running, run on the server:

  ```sh
  docker exec api alembic downgrade -1
  ```

  Then revert the PR. Step 2's downgrade can't restore the deleted coin rows or the dropped market columns'
  data. Nothing depends on them, and the sync refills the catalogue once it's back.

## After phase 1

Not planned here; each gets its own plan when it starts:

- **The web app's watchlist**, on the endpoints from step 7.
- **Phase 2:** ledger, balances, the sign-up grant, `/portfolio` and `/portfolio/history`.
- **Phase 3:** market buy and sell.
- **The CI test workflow** (open decision 8 in the design).
