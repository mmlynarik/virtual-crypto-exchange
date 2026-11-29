# Plan: Home screen, phase 1 (market data and watchlist)

Status: **planned**. Nothing implemented.

Phase 1 of [home-screen-analysis.md](home-screen-analysis.md), which holds the design. This file only orders the
work. Phase 1 is backend only: it ends at tested endpoints (`GET /coins`, `GET /coins/{id}`, the `/watchlist`
routes) and a running sync process.

## How the work is split

- **One step = one branch = one PR**, merged into `master` in the order below. A step starts from an
  up-to-date `master`, after the previous step is merged.
- **Tests first**, as `AGENTS.md` asks: write or update the tests, see them fail for the expected reason, then
  implement until they pass.
- **Before opening a PR:** `just test` (from step 1 on) and `uv run pre-commit run --all-files` pass locally.
  CI doesn't run tests yet (open decision 8 in the design), so this is the only gate.
- **Each PR updates the docs it affects** (`README.md`, `api/README.md`, `AGENTS.md`, the `fastapi-router`
  skill), and ticks its step in this file.
- PRs are opened on GitHub (`gh` isn't installed locally).
- **Each step's Goal, Scope and Acceptance are written to stand alone,** so they can become the content of a
  Linear issue. That's why they name files and design sections in plain text instead of linking them.

| # | Branch | PR title | Depends on | Manual release step |
| --- | --- | --- | --- | --- |
| 1 | `home/1-test-db` | Add Postgres-backed database tests | — | — |
| 2 | `home/2-coin-catalogue` | Split coins into a catalogue and a price history | 1 | — |
| 3 | `home/3-sync-process` | Add the vce-sync price sync process | 2 | **Yes:** start `sync` on the server |
| 4 | `home/4-price-series` | Add time_grid and the price series query | 2 | — |
| 5 | `home/5-watchlist-storage` | Add the watchlist domain and tables | 2 | — |
| 6 | `home/6-default-watchlist` | Give every new user the default watchlist | 5 | **Yes:** recreate the prod database |
| 7 | `home/7-watchlist-endpoints` | Add the /watchlist endpoints | 4, 6 | — |

Steps 3, 4 and 5 only depend on step 2, so their order among themselves can change.

## Steps

### 1. Add Postgres-backed database tests

Branch `home/1-test-db` · depends on nothing · design: `api/docs/home-screen-analysis.md`, section "Database
tests"

#### Goal

The backend tests can run against a real Postgres. Repository SQL, CHECK constraints and the migrations can
then be tested, which fakes can't do. Each run uses a fresh `vce_test` database on the dev Postgres
container, built by the real migrations, and each test runs inside an outer transaction that is rolled back,
with services' commits turned into savepoints.

#### Scope

- `api/tests/conftest.py`:
  - `migrated_database_url` (session scope): refuses a database name that doesn't end in `_test`; runs
    `DROP DATABASE … WITH (FORCE)` and `CREATE DATABASE` in autocommit; then `alembic upgrade head` and
    `command.check`.
  - `anyio_backend` (returns `"asyncio"`).
  - `sessionmaker`: one connection, an outer transaction, sessions with
    `join_transaction_mode="create_savepoint"`, rolled back after the test.
  - `uow`: a `SqlAlchemyUnitOfWork` on that sessionmaker.
  - When the `db` container isn't reachable, the run stops with a hint to start it.
- `api/pyproject.toml`: register the `db` marker.
- `justfile`: a `test` recipe that starts the `db` container, then runs pytest.
- First database tests, `api/tests/user/test_repository.py`, on code that already exists:
  - `UsersRepository` stores a user and finds them by email and by GitHub id;
  - the email-lowercase CHECK constraint rejects an uppercase email;
  - a `UniqueViolation` on commit leaves the outer transaction usable (the savepoint rollback works).
- Docs: `README.md` and `api/AGENTS.md` get `just test`, `-m "not db"`, and a note that the `db` container must
  run.

Out of scope: a CI workflow that runs the tests.

#### Acceptance

- [ ] `just test` passes, including the new `db` tests.
- [ ] With the `db` container stopped, the run stops with the hint, not a stack trace.
- [ ] `uv run pytest -m "not db"` passes without Docker.
- [ ] A model change without a migration makes every `db` test error with the list of differences.
- [ ] A `TEST_DATABASE_URL` whose database name doesn't end in `_test` stops the run before anything is dropped.
- [ ] The dev database is untouched by a test run.
- [ ] `uv run pre-commit run --all-files` passes.

#### Release

Nothing changes in prod. The PR touches `api/`, so CI rebuilds and Watchtower restarts the API with the same
behaviour.

### 2. Split coins into a catalogue and a price history

Branch `home/2-coin-catalogue` · depends on step 1 · design: `api/docs/home-screen-analysis.md`, sections "Coin
catalogue", "Prices (new): `coin_price`" and "Changes to the `coins` package"

#### Goal

`coin` holds only what a coin is (catalogue), and every price, including the current one, is a row in
`coin_price`. The catalogue is a fixed list of CoinGecko ids in the code, kept in `coin` by `sync_coins` from
the same `/coins/markets` call that brings the prices. The coin endpoints become read-only, and the API no
longer calls CoinGecko itself.

#### Scope

- **Migration `0010`:**
  - `coin`: add `image_url`; `max_supply` becomes `Numeric(38, 18)`; drop `current_price`, `market_cap`,
    `circulating_supply`, `total_supply` and `last_updated`.
  - Create `coin_price` (`coin_id`, `ts`, `price Numeric(38, 18)`, primary key `(coin_id, ts)`).
  - `DELETE FROM coin`: today's rows were added by symbol and may include look-alike tokens. Nothing references
    coins yet, and the first sync run refills the catalogue from the list.
- **Code** (`api/vce/coins/`):
  - `catalogue.py` with `CATALOGUE_COIN_IDS` (the 20 coins in the design, no stablecoins).
  - `Coin` (catalogue only) and `CoinPrice`, with their ORM mappings.
  - `CoinMarket` and `get_markets` (batches of 250, `page=1`, `Decimal` parsing, `raise_for_status`),
    replacing `get_coins_data` and `get_coin_ids_from_symbol`.
  - `CoinRepository.upsert` and `existing_ids`.
  - `CoinPriceRepository.add` (`ON CONFLICT DO NOTHING`) and `latest` (the `LATERAL` query).
  - `sync_coins`, replacing `refresh_coins`: one transaction, coins upserted before their prices, a warning
    for ids CoinGecko doesn't return.
  - The read-only router: `GET /coins` and `GET /coins/{id}` (404), with `get_catalogue` and `get_coin`.
  - `uow.coin_prices`, and the matching fakes in `api/tests/fakes.py`.
- **Removed:** `POST /coins`, `DELETE /coins/{id}`, `GET /coins/{symbol}`, `add_coins`, `delete_coin`,
  `CoinCreate`, `InvalidCoinSymbol`, `CoinAlreadyExists`, the coin client in the API's `lifespan`, and
  `CoinClient`. The `fastapi-router` skill drops `CoinClient` from its dependency table.
- **Tests:** `test_services.py`, `test_coingecko.py`, `test_router.py` and `test_repository.py` (`db`:
  `latest`, `add`, `upsert`) in `api/tests/coins/`, as listed in the design. The old add, get, delete and
  refresh tests go.

Out of scope: the process that runs `sync_coins` periodically (step 3), and `series` (step 4).

#### Acceptance

- [ ] `just test` passes, and `alembic check` finds no differences.
- [ ] Calling `sync_coins` once by hand against the dev database (e.g. from a Python shell) fills `coin` with
  the 20 coins and `coin_price` with one price each.
- [ ] A second call with no CoinGecko update adds no prices, and a changed name or image updates the coin.
- [ ] `GET /coins` returns the catalogue and `GET /coins/{id}` one coin, with catalogue fields only. An
  unknown id gets 404.
- [ ] `POST /coins` and `DELETE /coins/{id}` no longer exist.
- [ ] Nothing in `api/vce/` outside `coins/coingecko.py` and the sync references CoinGecko.
- [ ] `uv run pre-commit run --all-files` passes.

#### Release

The migration runs on deploy and empties prod's `coin` table. Until step 3 is released nothing runs the sync,
so `GET /coins` returns an empty catalogue. Nothing in the web app calls the coin endpoints, so users see no
change.

### 3. Add the vce-sync price sync process

Branch `home/3-sync-process` · depends on step 2 · design: `api/docs/home-screen-analysis.md`, section "The sync
process"

#### Goal

Coin prices stay fresh without the API ever calling CoinGecko: a separate process, `vce-sync`, runs
`sync_coins` every 5 minutes in a container of its own, in dev and prod. A failed run is logged and retried on
the next one, so a CoinGecko outage never stops the process or the API.

#### Scope

- `api/vce/scripts/sync.py` (`run()` loop and `main()`), and the `vce-sync` entry point in `api/pyproject.toml`.
- `api/vce/settings.py`: `COIN_SYNC_INTERVAL_SECONDS` (default 300), and an optional `COIN_API_KEY`, sent as
  the `x-cg-demo-api-key` header when it's set.
- A `sync` service in `docker-compose-dev.yaml` (bind-mounting `./api/vce`, like `api`) and in
  `docker-compose-prod.yaml`: the `vce-api:prod` image with `command: ["vce-sync"]`, and the Watchtower label
  so new images restart it too.
- `.env.example`: `COIN_API_KEY`, commented as optional.
- Docs: the `sync` service in the `README.md` service tables.
- **Tests:** `run()` builds its own engine, so it isn't unit-tested. A test checks that the CoinGecko client
  sends the API key header only when `COIN_API_KEY` is set.

Out of scope: a CI workflow; monitoring or alerting beyond the container logs.

#### Acceptance

- [ ] `just rundev` starts `sync`. Within one interval `coin` holds 20 coins, and `coin_price` grows every 5
  minutes.
- [ ] With CoinGecko unreachable (e.g. a wrong base URL), the process logs an error per run and keeps running.
- [ ] `docker stop sync` stops it without leaving half-written prices.
- [ ] The API key header is sent only when `COIN_API_KEY` is set.
- [ ] `just test` and `uv run pre-commit run --all-files` pass.

#### Release

The image deploys automatically, but **compose changes don't**. On the server, after the merge:

```sh
git pull
just runprod -d   # creates the new sync container; unchanged containers are left running
```

Then check `docker logs sync`: the first run should log no errors. `GET /api/coins` should return 20 coins.
Check the request count against the CoinGecko plan in its dashboard after a day.

### 4. Add time_grid and the price series query

Branch `home/4-price-series` · depends on step 2 · design: `api/docs/home-screen-analysis.md`, section "Price
series: prices as of a time grid"

#### Goal

The chart and the sparklines can read each coin's price **as of** each point of a time grid: its newest
sample at or before the point. Gaps carry the last price forward, the first point uses the last price before
the range, and the last point (`now`) equals `latest()`. Each point is one primary-key lookup, so the cost
never grows with the history.

#### Scope

- `api/vce/utils.py`: `time_grid(start, end, step)`: whole multiples of `step` in UTC from `start`, then `end`.
- `CoinPriceRepository.series(coin_ids, grid)` (`unnest` + `JOIN LATERAL`), and its fake.
- **Tests:**
  - `api/tests/test_utils.py`: alignment to whole steps, a start exactly on a step, `end` as the last point.
  - `api/tests/coins/test_repository.py` (`db`): the five `series` tests from the design.

Out of scope: `ChartRange` (phase 2) and the services that call `series` (step 7).

#### Acceptance

- [ ] `time_grid` matches the design's run-through table (e.g. `1H` with `now = 10:07:30` gives 13 points,
  from 09:10 to 10:05, then 10:07:30).
- [ ] `series` carries the previous price over a step without a sample, uses a sample from before the first
  point, leaves out points before a coin's first sample, and its last point equals `latest()`.
- [ ] `just test` and `uv run pre-commit run --all-files` pass.

#### Release

No behaviour change. Nothing calls `series` until step 7.

### 5. Add the watchlist domain and tables

Branch `home/5-watchlist-storage` · depends on step 2 · design: `api/docs/home-screen-analysis.md`, sections
"Watchlist (new): `watchlist` and `watchlist_item`" and "Domain classes" (`watchlist/domain.py`)

#### Goal

The storage half of the `watchlist` package: a user's watched coins in display order, with the rules (each
coin once, positions always 0..n-1, idempotent add and remove, reorder only with exactly the watched coins)
in the domain class, and persisted through SQLAlchemy without change-tracking of our own.

#### Scope

- **Migration `0011`:** `watchlist` (one row per user) and `watchlist_item` (`position`, primary key
  `(user_id, coin_id)`).
- `api/vce/watchlist/`: `domain.py` (`Watchlist`, `WatchlistItem`), `exceptions.py` (`WatchlistOrderMismatch`),
  `orm.py`, `repository.py` (`get`, `add`, `lock`).
- The mappers in `api/vce/orm.py` (`items` relationship, `order_by=position`, `lazy="raise"`),
  `uow.watchlists`, and the fakes.
- **Tests:**
  - `api/tests/watchlist/test_domain.py`: add (idempotent, appends), remove (idempotent, closes the gap),
    reorder (and every kind of `WatchlistOrderMismatch`: missing, extra, repeated), `default`.
  - `api/tests/watchlist/test_repository.py` (`db`): a watchlist and its items round-trip in order; add, remove
    and reorder persist through the relationship; deleting a user deletes their watchlist.

Out of scope: sign-up (step 6), services and routes (step 7).

#### Acceptance

- [ ] The domain rules hold in plain unit tests, without a database.
- [ ] Add, remove and reorder persist correctly through the relationship in the `db` tests.
- [ ] `just test` passes, and `alembic check` finds no differences.
- [ ] `uv run pre-commit run --all-files` passes.

#### Release

The migration creates two empty tables. No behaviour change.

### 6. Give every new user the default watchlist

Branch `home/6-default-watchlist` · depends on step 5 · design: `api/docs/home-screen-analysis.md`, section
"Sign-up: every user starts with a wallet and a watchlist"

#### Goal

No user exists without a watchlist: every sign-up, by password or by a first GitHub login, creates the user and
the default watchlist (Bitcoin, Ethereum) in one transaction. The wallet and the sign-up cash come in phase 2.

#### Scope

- `api/vce/auth/services.py`: `_add_new_account(user, uow)` adds the user and
  `Watchlist.default(user.id, await uow.coins.existing_ids(DEFAULT_WATCHLIST_COIN_IDS))`.
  `register_with_password` and `_register_github_user` call it instead of `uow.users.add`.
- `api/vce/settings.py`: `DEFAULT_WATCHLIST_COIN_IDS = ("bitcoin", "ethereum")`.
- **Tests** (`api/tests/auth/`):
  - password sign-up and GitHub sign-up each create the default watchlist;
  - a default coin missing from the catalogue is skipped;
  - a sign-up that fails the unique constraint leaves no watchlist behind.

Out of scope: the wallet and the grant (phase 2); data migrations for existing users (the databases are
recreated instead).

#### Acceptance

- [ ] A new password user and a new GitHub user each have a watchlist with Bitcoin and Ethereum.
- [ ] With Ethereum missing from `coin`, a new user's watchlist has only Bitcoin.
- [ ] A failed sign-up leaves neither a user nor a watchlist.
- [ ] `just test` and `uv run pre-commit run --all-files` pass.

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

### 7. Add the /watchlist endpoints

Branch `home/7-watchlist-endpoints` · depends on steps 4 and 6 · design: `api/docs/home-screen-analysis.md`,
sections "Endpoints", "One source for every 24 h change" and "Domain classes" (`watchlist/domain.py`)

#### Goal

A logged-in user can read their watchlist with each coin's current price, 24 h change and 24 h sparkline,
and can add, remove and reorder coins. Phase 1 ends here: the endpoints are ready for the web app's watchlist,
which is planned separately.

#### Scope

- `api/vce/watchlist/services.py`: `get_watchlist`, `add_coin`, `remove_coin`, `reorder`.
  - `get_watchlist` reads `latest`, `latest(at=now − 24h)` and `series(ids, time_grid(now − 24h, now, 1h))`.
  - Edits lock the watchlist row first.
- `api/vce/watchlist/schemas.py` (`WatchlistEntry`, `WatchlistOrder`) and `router.py` with prefix
  `/watchlist`, following the `fastapi-router` skill; included in `api/vce/app.py`.
- Routes, all needing `CurrentUser`:
  - `GET /watchlist`: `[{ coin, price, price_at, change_24h_percent, sparkline }]` in position order;
  - `PUT /watchlist/{coin_id}`: 204, 404 for a coin not in the catalogue;
  - `DELETE /watchlist/{coin_id}`: 204;
  - `PUT /watchlist`: 204, 409 when the body isn't exactly the watched coins.
- **Tests:**
  - `api/tests/watchlist/test_services.py`: prices; a `null` 24 h change without a price 24 h old; a coin with
    no price yet; idempotent add and remove; the reorder mismatch.
  - `api/tests/watchlist/test_router.py`: 401 without a token, the status codes above, the response shape
    (decimals as strings).

Out of scope: the web app's watchlist UI.

#### Acceptance

- [ ] Against the dev stack, the Swagger UI (`localhost:8000/docs`) shows a new user's watchlist with Bitcoin and
  Ethereum, each with a price, `price_at`, 24 h change and sparkline.
- [ ] Adding a coin twice or removing an unwatched coin answers 204 and changes nothing.
- [ ] Adding a coin outside the catalogue answers 404. A reorder that misses, adds or repeats a coin answers
  409.
- [ ] Without a token every route answers 401.
- [ ] A coin without a price 24 h old has `change_24h_percent: null`, not a shorter change.
- [ ] `just test` and `uv run pre-commit run --all-files` pass.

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
