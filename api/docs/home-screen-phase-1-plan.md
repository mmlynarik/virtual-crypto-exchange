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

**Goal:** the test setup from [Database tests](home-screen-analysis.md#database-tests), proven by a first
test against real Postgres.

- `tests/conftest.py`:
  - `migrated_database_url` (session): the `_test` name guard, then `DROP DATABASE … WITH (FORCE)` and
    `CREATE DATABASE` in autocommit, then `alembic upgrade head` and `command.check`.
  - `anyio_backend`, `sessionmaker` (the outer transaction with `join_transaction_mode="create_savepoint"`),
    and `uow`.
  - A clear stop with a hint when the `db` container isn't reachable.
- `pyproject.toml`: register the `db` marker.
- `justfile`: a `test` recipe that starts the `db` container, then runs pytest.
- First database tests (`tests/user/test_repository.py`), using code that already exists:
  - `UsersRepository` stores a user and finds them by email and by GitHub id;
  - the email-lowercase CHECK constraint rejects an uppercase email;
  - a `UniqueViolation` on commit leaves the outer transaction usable (the savepoint rollback works).
- Docs: `README.md` and `AGENTS.md` get `just test` and `-m "not db"`, and a note that the `db` container
  must run.

**Done when:** `just test` passes. Stopping the `db` container gives the hint instead of a stack trace.
`-m "not db"` runs without Docker. Introducing a model change without a migration makes every `db` test error
with the list of differences.

**Release:** nothing changes in prod. The PR touches `api/`, so CI rebuilds and Watchtower restarts the API
with the same behaviour.

### 2. Split coins into a catalogue and a price history

**Goal:** [Coin catalogue](home-screen-analysis.md#coin-catalogue) and
[Changes to the `coins` package](home-screen-analysis.md#changes-to-the-coins-package), without the process that
runs the sync (step 3).

- **Migration `0010`:**
  - `coin`: add `image_url`; `max_supply` becomes `Numeric(38, 18)`; drop `current_price`, `market_cap`,
    `circulating_supply`, `total_supply` and `last_updated`.
  - Create `coin_price`.
  - `DELETE FROM coin`: today's rows were added by symbol and may include look-alike tokens. Nothing references
    coins yet, and the first sync run refills the catalogue from the list.
- **Code:**
  - `coins/catalogue.py` with `CATALOGUE_COIN_IDS`.
  - `Coin` (catalogue only) and `CoinPrice`, with their ORM mappings.
  - `CoinMarket` and `get_markets`, replacing `get_coins_data` and `get_coin_ids_from_symbol`.
  - `CoinRepository.upsert` and `existing_ids`.
  - `CoinPriceRepository.add` and `latest`.
  - `sync_coins`, replacing `refresh_coins`.
  - The read-only router: `GET /coins` and `GET /coins/{id}`, with `get_catalogue` and `get_coin`.
  - `uow.coin_prices`, and the matching fakes.
- **Removed:** `POST /coins`, `DELETE /coins/{id}`, `GET /coins/{symbol}`, `add_coins`, `delete_coin`,
  `CoinCreate`, `InvalidCoinSymbol`, `CoinAlreadyExists`, and the coin client in the API's `lifespan` and
  `CoinClient`. After this step the API itself never calls CoinGecko. The `fastapi-router` skill drops
  `CoinClient` from its dependency table.
- **Tests:** as listed in the design for `test_services.py`, `test_coingecko.py`, `test_router.py` and
  `test_repository.py` (`db`: `latest`, `add`, `upsert`). The old add, get, delete and refresh tests go.

**Done when:** all tests pass, `alembic check` finds no differences, and calling `sync_coins` once by hand
against the dev database (e.g. from a Python shell) fills `coin` and `coin_price` with the 20 coins.

**Release:** the migration runs on deploy and empties prod's `coin` table. Until step 3 is released nothing
runs the sync, so `GET /coins` returns an empty catalogue. Nothing in the web app calls the coin endpoints, so
users see no change.

### 3. Add the vce-sync price sync process

**Goal:** [The sync process](home-screen-analysis.md#the-sync-process).

- `vce/scripts/sync.py` and the `vce-sync` entry point in `pyproject.toml`.
- `settings.py`: `COIN_SYNC_INTERVAL_SECONDS` (default 300), and an optional `COIN_API_KEY`, sent as the
  `x-cg-demo-api-key` header when it's set.
- A `sync` service in `docker-compose-dev.yaml` and in `docker-compose-prod.yaml`. In prod it uses the
  `vce-api:prod` image with `command: ["vce-sync"]`, and the Watchtower label so new images restart it too.
- `.env.example`: `COIN_API_KEY`, commented as optional.
- Docs: the `sync` service in the `README.md` service tables.
- **Tests:** `run()` builds its own engine, so it isn't unit-tested (see the design). A test checks that the
  CoinGecko client sends the API key header only when `COIN_API_KEY` is set.

**Done when:** `just rundev` starts `sync`, and within one interval `coin` holds 20 coins and `coin_price`
grows every 5 minutes. Stopping CoinGecko access (e.g. a wrong base URL) logs errors without stopping the
process.

**Release:** the image deploys automatically, but **compose changes don't**. On the server, after the merge:

```sh
git pull
just runprod -d   # creates the new sync container; unchanged containers are left running
```

Then check `docker logs sync`: the first run should log no errors. `GET /api/coins` should return 20 coins.
Check the request count against the CoinGecko plan in its dashboard after a day.

### 4. Add time_grid and the price series query

**Goal:** [Price series](home-screen-analysis.md#price-series-prices-as-of-a-time-grid).

- `vce/utils.py`: `time_grid`.
- `CoinPriceRepository.series`, and its fake.
- **Tests:**
  - `tests/test_utils.py`: alignment to whole steps, a start exactly on a step, `now` as the last point.
  - `tests/coins/test_repository.py` (`db`): the five `series` tests from the design.

**Done when:** all tests pass.

**Release:** no behaviour change. Nothing calls `series` until step 7.

### 5. Add the watchlist domain and tables

**Goal:** the storage half of the `watchlist` package: everything but the services and routes.

- **Migration `0011`:** `watchlist` and `watchlist_item`.
- `watchlist/domain.py` (`Watchlist`, `WatchlistItem`), `exceptions.py`, `orm.py`, `repository.py`
  (`get`, `add`, `lock`), the mappers in `vce/orm.py`, `uow.watchlists`, and the fakes.
- **Tests:**
  - `tests/watchlist/test_domain.py`: add (idempotent, appends), remove (idempotent, closes the gap), reorder
    (and every kind of `WatchlistOrderMismatch`), `default`.
  - `tests/watchlist/test_repository.py` (`db`): a watchlist and its items round-trip in order; add, remove and
    reorder persist through the relationship; deleting a user deletes their watchlist.

**Done when:** all tests pass and `alembic check` finds no differences.

**Release:** the migration creates two empty tables. No behaviour change.

### 6. Give every new user the default watchlist

**Goal:** [Sign-up](home-screen-analysis.md#sign-up-every-user-starts-with-a-wallet-and-a-watchlist), for the
watchlist. The wallet and the grant come in phase 2.

- `auth/services.py`: `_add_new_account(user, uow)` adds the user and `Watchlist.default(...)`.
  `register_with_password` and `_register_github_user` call it instead of `uow.users.add`.
- `settings.py`: `DEFAULT_WATCHLIST_COIN_IDS = ("bitcoin", "ethereum")`.
- **Tests** (`tests/auth/`):
  - password sign-up and GitHub sign-up each create the default watchlist;
  - a default coin missing from the catalogue is skipped;
  - a sign-up that fails the unique constraint leaves no watchlist behind.

**Done when:** all tests pass.

**Release:** this is where the databases are recreated, because users created before this step have no
watchlist, and step 7 expects every user to have one. **Both steps below delete all data and can't be undone.**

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

**Goal:** the use-case half of the `watchlist` package.

- `watchlist/services.py`: `get_watchlist`, `add_coin`, `remove_coin`, `reorder`.
  - `get_watchlist` reads `latest`, `latest(at=now − 24h)` and `series(ids, time_grid(now − 24h, now, 1h))`.
  - Edits lock the watchlist row first.
- `watchlist/schemas.py` (`WatchlistEntry`, `WatchlistOrder`) and `watchlist/router.py` with prefix
  `/watchlist`, following the `fastapi-router` skill.
- Routes:
  - `GET /watchlist`;
  - `PUT /watchlist/{coin_id}` (204, 404 for an unknown coin);
  - `DELETE /watchlist/{coin_id}` (204);
  - `PUT /watchlist` (204, 409 for a different set of coins).

  All of them need `CurrentUser`.
- **Tests:**
  - `tests/watchlist/test_services.py`: prices, a `null` 24 h change without a price 24 h old, a coin with no
    price yet, idempotent add and remove, the reorder mismatch.
  - `tests/watchlist/test_router.py`: 401 without a token, the status codes above, the response shape
    (decimals as strings).

**Done when:** all tests pass. Against the dev stack, the Swagger UI (`localhost:8000/docs`) shows a new
user's watchlist with Bitcoin and Ethereum, prices, 24 h change and sparkline.

**Release:** new endpoints only. Nothing in the web app calls them yet.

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
