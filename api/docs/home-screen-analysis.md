# Analysis: Home screen (backend)

Status: **design**. Nothing implemented.

Decided so far:

- **Package layout.** `wallet` (balances) and `portfolio` (valuation) are separate packages. See
  [Domain packages](#domain-packages).
- **Sign-up.** Separate `Wallet` and `Watchlist` classes. `auth`'s registration services create them next to
  every new user, and `auth/domain.py` doesn't know about them. `User` stays credentials only. See
  [Sign-up](#sign-up-every-user-starts-with-a-wallet-and-a-watchlist).
- **Prices live in one table.** `coin` holds catalogue data only. Every price, including the current one, is
  a row in `coin_price`, and the sync process only appends prices. See [Data model](#data-model).
- **The catalogue is a list of CoinGecko ids in the code**, and the sync process keeps `coin` in line with
  it. The coin endpoints become read-only. See [Coin catalogue](#coin-catalogue).
- **No backfill.** Prod will be recreated, and price history starts when the sync process first runs.
- **Database tests** run against a `vce_test` database on the dev Postgres container, each test inside an
  outer transaction that services' commits turn into savepoints. See [Database tests](#database-tests).
- **Phase 1 is backend only.** It doesn't touch the web app. See [Proposed phases](#proposed-phases).

The page `/home` (`web/src/app/(dashboard)/home/page.tsx`) is empty today. It should copy the left column of
Coinbase's Home.

## Scope

In scope, from top to bottom:

| # | Section | What it shows |
| --- | --- | --- |
| 1 | Balance header | Total portfolio value. Change over the last 24 h as an amount and a percent. |
| 2 | Portfolio chart | Value over time. Ranges `1H` `24H` `1W` `1M` `1Y` `All`. |
| 3 | Split rows | `Crypto` total and `Cash` total. |
| 4 | Watchlist | Per coin: icon, name, symbol, price, small 24 h sparkline, 24 h change %, `Buy` button, star (remove), drag handle (reorder). |
| 5 | Crypto section | Total change today. Per held coin: value in cash currency, quantity, change today as an amount and a percent. |
| 6 | Cash section | Cash balance. |

Out of scope: the right column (Buy / Sell / Convert, Send / Receive, Deposit / Withdraw), Options, Futures,
Staking, and search. The `Buy` button in the watchlist only links to a future buy flow.

## What already exists

| Piece | Where | Usable for Home? |
| --- | --- | --- |
| `coin` table: catalogue data plus the current price, market cap, supplies, `last_updated` | [coins/orm.py](../vce/coins/orm.py) | Partly. The catalogue part stays. The market data moves out (see [Data model](#data-model)). No image, no history. Money columns are `Float`. |
| CoinGecko client: `/coins/list`, `/coins/markets` | [coins/coingecko.py](../vce/coins/coingecko.py) | Yes. `/coins/markets` already returns `image`, and we drop it. |
| `refresh_coins` service | [coins/services.py](../vce/coins/services.py) | Replaced by `sync_coins`. **Nothing calls it** today, so stored prices never update. |
| Coin endpoints: `POST /coins {symbol}`, `DELETE /coins/{id}`, `GET /coins/{symbol}` | [coins/router.py](../vce/coins/router.py) | No. Unauthenticated writes, and adding by symbol also adds look-alike tokens. Replaced by read-only endpoints (see [Coin catalogue](#coin-catalogue)). |
| `CurrentUser` dependency | [auth/dependencies.py](../vce/auth/dependencies.py) | Yes. Every Home endpoint is per-user. |
| `backendFetch` on the web side | `web/src/lib/backendApi.ts` | Yes. Server components can call the new endpoints. |

Missing entirely: holdings, cash, transactions, price history, watchlist, and a scheduler.

## The key gap: users own nothing yet

Sections 1, 2, 3, 5 and 6 are views over a portfolio, and there is no portfolio. Before the Home screen can
show anything real, the backend needs:

1. **A way money enters.** In a virtual exchange the natural answer is a sign-up grant of virtual cash (e.g.
   10,000 USD), given at sign-up. There are no existing users to give it to: prod will be recreated (see
   [Sign-up](#sign-up-every-user-starts-with-a-wallet-and-a-watchlist)).
2. **A way crypto enters.** That is a buy, which belongs to the right column. Without it the Crypto section is
   always empty and the chart is a flat line at the grant amount.

Only the Watchlist (section 4) depends on market data alone.

## Proposed phases

1. **Market data.** Split the coin table into catalogue (`coin`) and prices (`coin_price`), run the sync
   process, and add the watchlist. **Backend only:** the phase ends at tested endpoints (`GET /coins`,
   `GET /coins/{id}`, the `/watchlist` routes) and a running sync process. The web app's watchlist is planned
   separately, once these endpoints exist. The steps, PRs and release plan are in
   [home-screen-phase-1-plan.md](home-screen-phase-1-plan.md).
2. **Ledger and balances.** Add the transaction ledger, balances and the sign-up grant, plus `GET /portfolio`
   and `GET /portfolio/history`. The header, Cash section and chart now work. Crypto shows an empty state.
3. **Market buy / sell.** Add one service and an endpoint, with the right-column UI or a dev-only call. The
   Crypto section fills, and the chart starts to move.

## Data model

Prices live in **one** table. `coin` says what a coin is, and `coin_price` what it was worth and when. The
current price is simply the newest `coin_price` row. There's no second copy of it on `coin`, so the two can
never disagree.

### Coin (changed): catalogue only

| Field | Today | After |
| --- | --- | --- |
| `id`, `name`, `symbol` | ✓ | kept; `name` and `symbol` become `NOT NULL`, since CoinGecko always sends them |
| `image_url` | — | **added**, from `/coins/markets` |
| `max_supply` | ✓ | kept: practically fixed, so it's catalogue data |
| `current_price` | ✓ | **dropped**: the newest `coin_price.price` |
| `last_updated` | ✓ | **dropped**: the newest `coin_price.ts` |
| `market_cap`, `circulating_supply`, `total_supply` | ✓ | **dropped**: market data that Home doesn't use. Explore or a coin page can add them as `coin_price` columns when it needs them. |

`coin` is written only by the sync process, which keeps it in line with the list of ids in the code (see
[Coin catalogue](#coin-catalogue)). It never touches prices. With prod recreated, the migration just drops and
adds columns: there is no data to move.

### Prices (new): `coin_price`

| Column | Type |
| --- | --- |
| `coin_id` | FK → `coin.id`, `ON DELETE CASCADE` |
| `ts` | `timestamptz`: CoinGecko's `last_updated` for this price |
| `price` | `Numeric(38, 18)` |

The primary key is `(coin_id, ts)`. It's the index behind every read below.

- **Written only by the sync process**, one row per coin per tick (see
  [Background price sync](#background-price-sync)). Nothing ever updates a row in place.
- **No backfill.** Prod will be recreated, so history starts when the sync process first runs. A coin added
  later has history from the moment it was added. That's enough: a user's chart never starts before their
  account, and the account is newer than the history.

**Reads.** All of them go through `CoinPriceRepository`:

| Read | Used by | Method |
| --- | --- | --- |
| The current price per coin | header, holdings, watchlist, a trade's execution price | `latest(coin_ids)` |
| The price 24 h ago per coin | every 24 h change | `latest(coin_ids, at=now − 24h)` |
| Each coin's price as of each point of a time grid | chart, sparklines | `series(coin_ids, grid)` (see [Price series](#price-series-prices-as-of-a-time-grid)) |

`latest` looks each coin up separately, as a `LATERAL` subquery that reads one row from the primary key:

```sql
SELECT p.coin_id, p.ts, p.price
FROM coin
JOIN LATERAL (
    SELECT coin_id, ts, price FROM coin_price
    WHERE coin_price.coin_id = coin.id
      AND coin_price.ts <= :at              -- only for "as of" reads
    ORDER BY ts DESC
    LIMIT 1
) p ON true
WHERE coin.id IN (:coin_ids);
```

**Never use `DISTINCT ON (coin_id)` to read the newest prices.** Postgres can't skip through the index to the
next coin, so it reads the whole history, millions of rows a year. The `LATERAL` form costs one short index
lookup per coin, however long the history grows. Because `latest` and `series` are the only places these
queries are written, the rule is easy to keep.

### Price series: prices as of a time grid

The chart and the sparklines don't group samples into buckets. `series` answers the same question as
`latest(at=…)`, once per point of a time grid:

> each coin's price **as of** each grid point = its newest sample at or before that point

**Python decides *when* to look, SQL decides *what the price was*:**

```
service                    time_grid(...)                series(coin_ids, grid)                    Postgres
───────                    ──────────────                ──────────────────────                    ────────
now = 10:07:30      ──▶    [09:55, 10:00,         ──▶   binds grid as one array param   ──▶      unnest → rows
                            10:05, 10:07:30]             + coin_ids as another                    LATERAL lookup per (coin, t)
                                                                                         ◀──      rows (coin_id, t, price)
dict[coin_id, list]  ◀──────────────────────────────    groups the rows by coin
```

**The query.** The grid and the coin ids each travel as one array parameter, so it's one query however many
points there are:

```sql
SELECT coin.id AS coin_id, point.t AS ts, as_of.price
FROM unnest(:coin_ids::varchar[]) AS coin(id)
JOIN unnest(:grid::timestamptz[]) AS point(t) ON true
JOIN LATERAL (
    SELECT coin_price.price FROM coin_price
    WHERE coin_price.coin_id = coin.id AND coin_price.ts <= point.t
    ORDER BY coin_price.ts DESC
    LIMIT 1
) AS as_of ON true
ORDER BY coin.id, point.t
```

1. `unnest` turns each array into rows.
2. `JOIN … ON true` pairs every coin with every point.
3. `JOIN LATERAL` runs the inner query once per pair, with that pair's `coin.id` and `point.t`: one
   primary-key lookup. `LATERAL` is what lets the inner query see the outer rows.

**Worked example.** The grid is `[09:55, 10:00, 10:05, 10:07:30]`. `coin_price` has Bitcoin samples at 09:52
(100), 10:01 (101) and 10:06 (102), and one Ethereum sample at 10:02 (50):

| coin | point | newest sample ≤ point | price |
| --- | --- | --- | --- |
| bitcoin | 09:55 | 09:52 | 100 |
| bitcoin | 10:00 | 09:52 | **100**, carried forward over the gap |
| bitcoin | 10:05 | 10:01 | 101 |
| bitcoin | 10:07:30 | 10:06 | 102, the same as `latest()` |
| ethereum | 09:55, 10:00 | none | **rows dropped**: the inner join finds nothing |
| ethereum | 10:05, 10:07:30 | 10:02 | 50 |

`series` groups the rows by coin. Each returned `CoinPrice.ts` is the **grid point**, not the sample's own
time: "Bitcoin's price as of 10:00 was 100".

**Why as-of points and not buckets** (`date_bin` + `DISTINCT ON`, the last price in each bucket):

- **Gaps fill themselves.** A step without a sample (CoinGecko didn't update the coin, a sync run failed)
  still gets a point: the last price before it. With buckets, an empty bucket is missing and needs a
  carry-forward step in Python.
- **The first point is right.** It uses the last price *before* the range. Buckets only see samples inside the
  range, so the first one could be empty or late.
- **The chart and the header agree by construction.** The grid's last point is `now`, so the chart ends at
  exactly `latest()`.
- **One rule for every price read.** `latest` reads one point in time, `series` many, and neither ever scans
  the history.

**Cost:** one index lookup per coin per point, always in the newest part of the index, so milliseconds that
don't grow with the history:

| Use | Points × coins | Lookups |
| --- | --- | --- |
| Watchlist sparklines (24 h at 1 h) | 25 × ~5 | ~125 |
| Portfolio chart `24H` | 97 × coins held | ~1,000 for 10 coins |
| Portfolio chart `1Y` | 366 × coins held | ~3,700 for 10 coins |

**The grid**, built in Python and aligned to UTC (`vce/utils.py`, because the portfolio and watchlist
packages both use it, following the helper rule in `AGENTS.md`):

```python
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def time_grid(start: datetime, end: datetime, step: timedelta) -> list[datetime]:
    """The whole multiples of step (counted from the Unix epoch, so in UTC) from start up to, not including,
    end; then end itself."""
    steps, rest = divmod(start - EPOCH, step)
    t = EPOCH + (steps if not rest else steps + 1) * step
    grid = []
    while t < end:
        grid.append(t)
        t += step
    return grid + [end]
```

- **Aligned to whole steps** (:00, :05, :10 and so on), not to "now minus an hour". Two requests a minute
  apart share every point but the last, so the chart doesn't shift sideways between refreshes.
- **`now` is always the last point**, so the chart ends at the header value.
- **Pure**, so it's tested without a database.

Run with `now = 10:07:30` UTC:

| Range | Step | Points | First point | Last two |
| --- | --- | --- | --- | --- |
| `1H` | 5 min | 13 | 09:10 | 10:05, **10:07:30** |
| `24H` | 15 min | 97 | yesterday 10:15 | 10:00, **10:07:30** |
| `1W` | 1 h | 169 | | |
| `1M` | 6 h | 121 | 30 Oct 12:00 | |
| `1Y` | 1 day | 366 | 30 Nov 2025 00:00 | |
| `ALL` | 1 day | one per day since the account was created | | |

`ChartRange` holds the period and step of each range, and `ChartRange.grid(now, since)` clamps the start to
the account's `created_at`. `ALL` starts there. The watchlist sparkline uses
`time_grid(now − 24h, now, 1h)`.

**Edge cases:**

- **Points before a coin's first sample are left out**, as `latest` leaves out a coin without a price. A new
  coin's sparkline is shorter until it has 24 h of history, and charts are short for the first days after
  deploy.
- **A stopped sync draws a flat line**: the last price, carried forward. Staleness is flagged separately,
  through `prices_at` and `price_at`.
- **Days are UTC days.** `1Y` and `ALL` points fall on 00:00 UTC. Per-user time zones are out of scope, like
  per-user currency.

**Size.** One 5-minute sample per coin adds about 105k rows a year. For 50 coins that's about 5M rows a year,
which is fine for Postgres with that primary key. Downsampling old 5-minute rows can wait (open decision 6).

### Ledger (new): `ledger_entry`

The ledger is the source of truth for balances and for portfolio history. The Transactions page in the nav
needs it later anyway.

| Column | Notes |
| --- | --- |
| `id` | UUID v7, like `user.id` |
| `user_id` | FK → `wallet.user_id`, `ON DELETE CASCADE` |
| `kind` | `grant`, `buy`, `sell` |
| `coin_id` | FK → `coin.id`, `ON DELETE RESTRICT`. Null for `grant`. |
| `coin_amount` | Signed `Numeric`. Null for `grant`. |
| `cash_amount` | Signed `Numeric` |
| `price` | `Numeric`. Execution price, null for `grant`. |
| `created_at` | `timestamptz`, server default |

### Balances (new, kept in sync with the ledger)

The ledger alone would do, but reading Home would then mean summing the whole ledger. Keep materialized
balances and update them in the **same unit of work** as the transaction row:

- `wallet(user_id PK → user.id ON DELETE CASCADE, cash Numeric, CHECK cash >= 0)`
- `holding(user_id → wallet.user_id ON DELETE CASCADE, coin_id → coin.id ON DELETE RESTRICT, amount Numeric,
  CHECK amount > 0)`, with PK `(user_id, coin_id)`. Selling everything deletes the row, so `amount` is never
  0.

A trade locks the `wallet` row with `SELECT … FOR UPDATE`, the same pattern `link_github_with_password` uses.
Concurrent trades of one user then serialize, and the `CHECK`s are the last line against overspending.

A `Wallet` class owns the rules (see [Domain packages](#domain-packages)).

### Watchlist (new): `watchlist` and `watchlist_item`

`watchlist(user_id PK → user.id ON DELETE CASCADE, created_at)` is one row per user, the parent of the items.

`watchlist_item`:

| Column | Notes |
| --- | --- |
| `user_id` | FK → `watchlist.user_id`, `ON DELETE CASCADE` |
| `coin_id` | FK → `coin.id`, `ON DELETE CASCADE` |
| `position` | int, for drag reorder. No unique constraint: a reorder renumbers several rows in one flush. |
| `created_at` | |

The primary key is `(user_id, coin_id)`.

The parent row has no data of its own. It exists so that `Watchlist` is mapped like `Wallet`: SQLAlchemy
stores added, removed and reordered items through the relationship, and the repository needs no
change-tracking of its own. It is also the row that add, remove and reorder lock, so two browser tabs editing
the same watchlist serialize.

## Domain packages

The existing packages follow two shapes, and the new ones reuse them:

| Shape | Example | Has | Doesn't have |
| --- | --- | --- | --- |
| **Entity package** | `user` | `domain`, `orm`, `repository`, `exceptions` | routes, services, schemas |
| **Full package** | `auth` | use cases (`services`, `router`, `schemas`) on another package's entity (`User`), **and** an entity of its own (`RefreshToken`: `domain`, `orm`, `repository`) | — |

`user` owns the account and its invariants. `auth` drives use cases on it and keeps its own `refresh_token`
table. The money side splits the same way: `wallet` owns balances and their invariants, and `portfolio`
values them. `portfolio` is the one new shape: use cases with **no** table of its own, because a valuation is
calculated, never stored.

```
vce/
├── coins/                 catalogue + prices
│   ├── domain.py          Coin (catalogue only: + image_url, − market data)
│   │                      CoinPrice(coin_id, ts, price)
│   ├── orm.py             coin (− market columns), coin_price
│   ├── repository.py      CoinRepository, CoinPriceRepository (add, latest, series)
│   ├── catalogue.py       CATALOGUE_COIN_IDS: the coins the exchange lists
│   ├── coingecko.py       CoinSyncData, get_markets (replaces get_coins_data, get_coin_ids_from_symbol)
│   ├── services.py        sync_coins (replaces refresh_coins, add_coins, delete_coin), get_catalogue, get_coin
│   ├── exceptions.py      CoinNotFound (InvalidCoinSymbol, CoinAlreadyExists go)
│   ├── schemas.py         CoinResponse (catalogue only); CoinCreate goes
│   └── router.py          read-only: GET /coins, GET /coins/{id}
│
├── wallet/                entity package, like user: no router
│   ├── domain.py          Wallet(user_id, cash, holdings), Holding(coin_id, amount),
│   │                      LedgerEntry(id, user_id, kind, coin_id, coin_amount, cash_amount, price, created_at),
│   │                      LedgerEntryKind (grant | buy | sell)
│   ├── orm.py             wallet, holding, ledger_entry
│   ├── repository.py      WalletRepository, LedgerRepository
│   └── exceptions.py      InsufficientCash, InsufficientCoins
│
├── portfolio/             use cases only, no tables (unlike auth, which has refresh_token)
│   ├── domain.py          ChartRange (1H … ALL: period, step, grid()), Change(amount, percent),
│   │                      Portfolio (wallet × current prices), PortfolioHistory (ledger × price series)
│   ├── schemas.py         PortfolioResponse, HoldingValue, PortfolioHistoryResponse, ValuePoint
│   ├── services.py        get_portfolio, get_portfolio_history
│   └── router.py          prefix /portfolio
│
├── watchlist/             full package, like auth: its own table and its own routes
│   ├── domain.py          Watchlist(user_id, items): add, remove, reorder
│   │                      WatchlistItem(coin_id, position, created_at)
│   ├── orm.py             watchlist, watchlist_item
│   ├── repository.py      WatchlistRepository
│   ├── exceptions.py      WatchlistOrderMismatch
│   ├── schemas.py         WatchlistEntry (coin, price, change, sparkline), WatchlistOrder
│   ├── services.py        get_watchlist, add_coin, remove_coin, reorder
│   └── router.py          prefix /watchlist
│
├── scripts/sync.py        vce-sync: loop that calls coins.services.sync_coins
├── utils.py               + time_grid (chart and sparkline points)
├── orm.py                 + mappers for CoinPrice, Wallet, Holding, LedgerEntry, Watchlist, WatchlistItem
└── uow.py                 + coin_prices, wallets, ledger, watchlists repositories
```

Phase 3 adds a use-case package `trade/` (`services.buy` / `services.sell`, `router` with prefix `/trades`).
It is to `wallet` what `auth` is to `user`. `Wallet.buy` / `Wallet.sell` already hold the rules, so `trade`
only orchestrates: lock the wallet, read the price, apply the trade, write the ledger entry, commit.

### Where the behaviour lives

Following the "fat models" guideline in `AGENTS.md`:

- **`Wallet`** is the aggregate root for money, and **`Watchlist`** for the watched coins. Both are spelled
  out in [Domain classes](#domain-classes).
- **`PortfolioHistory`** and **`Portfolio`** are pure: they take the ledger, holdings and prices as arguments
  and do no I/O. They hold most of the arithmetic and are tested without fakes. Since `Coin` carries no
  price, the services pass prices next to the coins, e.g.
  `Portfolio(wallet, prices_now: dict[str, CoinPrice], prices_24h_ago: dict[str, CoinPrice])`.
- **`ChartRange`** is a `StrEnum` whose members know their `period` and `step`, and whose `grid(now, since)`
  returns the chart's points (see [Price series](#price-series-prices-as-of-a-time-grid)). The router takes
  it as a query parameter, so FastAPI answers 422 for an unknown range.

### Domain classes

These are plain classes mapped imperatively, like `User`, `RefreshToken` and `Coin`, not pydantic
dataclasses: SQLAlchemy has to instrument their attributes. Children (`Holding`, `WatchlistItem`) don't carry
`user_id`. The relationship fills it in on flush, so the domain never has to keep it in sync.

#### `wallet/domain.py`

```python
import uuid
from datetime import datetime
from decimal import ROUND_DOWN, Decimal
from enum import StrEnum
from typing import Self
from uuid import UUID

from vce.settings import CASH_DECIMALS, COIN_DECIMALS
from vce.wallet.exceptions import InsufficientCash, InsufficientCoins

CASH_QUANTUM = Decimal(1).scaleb(-CASH_DECIMALS)  # 0.01
COIN_QUANTUM = Decimal(1).scaleb(-COIN_DECIMALS)  # 0.000000000000000001


class LedgerEntryKind(StrEnum):
    GRANT = "grant"
    BUY = "buy"
    SELL = "sell"


class LedgerEntry:
    """One change to a wallet, never edited or deleted. Amounts are signed from the wallet's side: what it
    received is positive, what it gave is negative. A grant has no coin, so coin_id, coin_amount and price are
    None."""

    def __init__(
        self,
        id: UUID,
        user_id: UUID,
        kind: LedgerEntryKind,
        cash_amount: Decimal,
        coin_id: str | None = None,
        coin_amount: Decimal | None = None,
        price: Decimal | None = None,
        created_at: datetime | None = None,
    ):
        self.id = id
        self.user_id = user_id
        self.kind = kind
        self.cash_amount = cash_amount
        self.coin_id = coin_id
        self.coin_amount = coin_amount
        self.price = price
        self.created_at = created_at

    def __repr__(self) -> str:
        return (
            f"LedgerEntry(kind={self.kind!r}, cash_amount={self.cash_amount!r}, coin_id={self.coin_id!r}, "
            f"coin_amount={self.coin_amount!r})"
        )


class Holding:
    """How much of one coin a wallet has. Always more than 0: selling everything removes the holding."""

    def __init__(self, coin_id: str, amount: Decimal):
        self.coin_id = coin_id
        self.amount = amount

    def __repr__(self) -> str:
        return f"Holding(coin_id={self.coin_id!r}, amount={self.amount!r})"


class Wallet:
    """A user's cash and coins, and the only place they change. Every change returns the LedgerEntry recording
    it, which the caller stores in the same unit of work. The wallet doesn't hold its ledger: loading it would
    load the user's whole history."""

    def __init__(self, user_id: UUID, cash: Decimal, holdings: dict[str, Holding] | None = None):
        self.user_id = user_id
        self.cash = cash
        self.holdings = holdings if holdings is not None else {}

    @classmethod
    def open(cls, user_id: UUID, grant: Decimal) -> tuple[Self, LedgerEntry]:
        """A new wallet holding the sign-up grant, and the entry that records the grant."""
        cls._check_cash(grant)
        wallet = cls(user_id=user_id, cash=grant)
        return wallet, wallet._record(LedgerEntryKind.GRANT, cash_amount=grant)

    def coin_amount(self, coin_id: str) -> Decimal:
        holding = self.holdings.get(coin_id)
        return holding.amount if holding else Decimal(0)

    def buy(self, coin_id: str, cash: Decimal, price: Decimal) -> LedgerEntry:
        """Spend `cash` on the coin at `price`. The coin amount is rounded down, so the wallet never gets more
        than it paid for. Raises InsufficientCash."""
        self._check_cash(cash)
        self._check_positive(price)
        if cash > self.cash:
            raise InsufficientCash
        coin_amount = (cash / price).quantize(COIN_QUANTUM, ROUND_DOWN)
        self.cash -= cash
        if coin_id in self.holdings:
            self.holdings[coin_id].amount += coin_amount
        else:
            self.holdings[coin_id] = Holding(coin_id, coin_amount)
        return self._record(
            LedgerEntryKind.BUY, cash_amount=-cash, coin_id=coin_id, coin_amount=coin_amount, price=price
        )

    def sell(self, coin_id: str, coin_amount: Decimal, price: Decimal) -> LedgerEntry:
        """Sell `coin_amount` of the coin at `price`. The cash received is rounded down to cents. Raises
        InsufficientCoins."""
        self._check_positive(coin_amount)
        self._check_positive(price)
        if coin_amount > self.coin_amount(coin_id):
            raise InsufficientCoins
        cash = (coin_amount * price).quantize(CASH_QUANTUM, ROUND_DOWN)
        holding = self.holdings[coin_id]
        holding.amount -= coin_amount
        if holding.amount == 0:
            del self.holdings[coin_id]  # delete-orphan cascade deletes the row
        self.cash += cash
        return self._record(
            LedgerEntryKind.SELL, cash_amount=cash, coin_id=coin_id, coin_amount=-coin_amount, price=price
        )

    def _record(self, kind: LedgerEntryKind, **amounts) -> LedgerEntry:
        return LedgerEntry(id=uuid.uuid7(), user_id=self.user_id, kind=kind, **amounts)

    @staticmethod
    def _check_positive(value: Decimal) -> None:
        if value <= 0:
            raise ValueError(f"Expected a positive amount, got {value}")

    @classmethod
    def _check_cash(cls, cash: Decimal) -> None:
        """Cash is positive and in whole cents."""
        cls._check_positive(cash)
        if cash != cash.quantize(CASH_QUANTUM):
            raise ValueError(f"Cash has more than {CASH_DECIMALS} decimals: {cash}")

    def __repr__(self) -> str:
        return f"Wallet(user_id={self.user_id!r}, cash={self.cash!r}, holdings={list(self.holdings.values())!r})"
```

`wallet/exceptions.py`:

```python
class InsufficientCash(Exception):
    """A buy costs more cash than the wallet has."""


class InsufficientCoins(Exception):
    """A sell is for more of a coin than the wallet holds, or a coin it doesn't hold."""
```

Design choices:

- **`buy` takes the cash to spend, `sell` the coin amount.** That's how Coinbase's buy and sell forms ask:
  "spend 100 USD on BTC" and "sell 0.01 BTC". A buy by coin amount or a sell by cash can be added later as
  further methods.
- **Rounding always favours the exchange.** The coins a buy gets and the cash a sell gets are both rounded
  down, so a run of trades can never create money.
- **Bad amounts are `ValueError`, not domain exceptions.** The request schemas already reject a zero, negative
  or over-precise amount with 422. Reaching the domain with one is a bug, which should surface as a 500, the
  way the router skill treats unexpected errors.
- **The ledger entry is returned, not stored by the wallet.** The trade service stores it in the same unit of
  work. Forgetting to store it would make the balances and the ledger disagree, so the service tests check
  that every trade wrote one entry. The alternative is a `write_only` relationship `wallet.ledger`, which
  appends without loading. That ties the domain to an SQLAlchemy collection API, and plain unit tests would
  need a stand-in for it.
- **Constants in `settings.py`:** `CASH_DECIMALS = 2` and `COIN_DECIMALS = 18`, next to `SIGNUP_GRANT`. The
  ORM uses the same constants for `Numeric(20, CASH_DECIMALS)` and `Numeric(38, COIN_DECIMALS)`.

#### `watchlist/domain.py`

```python
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Self
from uuid import UUID

from vce.watchlist.exceptions import WatchlistOrderMismatch


class WatchlistItem:
    def __init__(self, coin_id: str, position: int, created_at: datetime | None = None):
        self.coin_id = coin_id
        self.position = position
        # Not left to the server default: a coin removed and added back in one flush is an UPDATE of its row
        self.created_at = created_at or datetime.now(UTC)

    def __repr__(self) -> str:
        return f"WatchlistItem(coin_id={self.coin_id!r}, position={self.position!r})"


class Watchlist:
    """A user's watched coins in display order. Each coin appears once, and positions are always 0..n-1 in
    list order."""

    def __init__(self, user_id: UUID, items: list[WatchlistItem] | None = None):
        self.user_id = user_id
        self.items = items if items is not None else []

    @classmethod
    def default(cls, user_id: UUID, coin_ids: Iterable[str]) -> Self:
        """The watchlist a new user starts with."""
        watchlist = cls(user_id)
        for coin_id in coin_ids:
            watchlist.add(coin_id)
        return watchlist

    @property
    def coin_ids(self) -> list[str]:
        return [item.coin_id for item in self.items]

    def __contains__(self, coin_id: str) -> bool:
        return coin_id in self.coin_ids

    def add(self, coin_id: str) -> None:
        """Watch the coin, at the end. A coin already watched keeps its place."""
        if coin_id not in self:
            self.items.append(WatchlistItem(coin_id, position=len(self.items)))

    def remove(self, coin_id: str) -> None:
        """Stop watching the coin, if it's watched. The coins after it move up one place."""
        self.items = [item for item in self.items if item.coin_id != coin_id]  # delete-orphan deletes the row
        self._renumber()

    def reorder(self, coin_ids: list[str]) -> None:
        """Put the coins in this order. Raises WatchlistOrderMismatch unless coin_ids lists exactly the watched
        coins, each once: a client working from a stale list must reload rather than silently add or drop
        coins."""
        if sorted(coin_ids) != sorted(self.coin_ids):
            raise WatchlistOrderMismatch
        by_coin_id = {item.coin_id: item for item in self.items}
        self.items = [by_coin_id[coin_id] for coin_id in coin_ids]
        self._renumber()

    def _renumber(self) -> None:
        for position, item in enumerate(self.items):
            item.position = position

    def __repr__(self) -> str:
        return f"Watchlist(user_id={self.user_id!r}, coin_ids={self.coin_ids!r})"
```

`watchlist/exceptions.py`:

```python
class WatchlistOrderMismatch(Exception):
    """A reorder didn't list exactly the watched coins: one is missing, extra or repeated."""
```

Design choices:

- **`add` and `remove` are idempotent and raise nothing.** That matches `PUT` / `DELETE /watchlist/{coin_id}`
  (204 either way). Whether the coin exists in the catalogue is the service's check (404), because the domain
  doesn't see the catalogue.
- **Positions are rewritten by the domain**, not by SQLAlchemy's `ordering_list`. The rule then holds, and is
  tested, without a database.
- **`sorted(...) != sorted(...)`** compares the two lists as multisets, so it catches a missing coin, an
  extra coin and a duplicate in one check.
- **`WatchlistItem.created_at` is set in Python.** A coin removed and added back before one commit has the
  same primary key as the deleted row, so SQLAlchemy stores it as an `UPDATE` of that row (a "row switch").
  An item that left `created_at` as `None` for the server default would write `NULL` there and fail the
  `NOT NULL`. Found by the repository test for exactly that case.

#### Mapping (`vce/orm.py`)

```python
mapper_registry.map_imperatively(
    Wallet,
    wallet_table,
    properties={
        "holdings": relationship(
            Holding,
            collection_class=attribute_keyed_dict("coin_id"),
            cascade="all, delete-orphan",
            lazy="raise",
        ),
    },
)
mapper_registry.map_imperatively(Holding, holding_table)
mapper_registry.map_imperatively(LedgerEntry, ledger_entry_table)
mapper_registry.map_imperatively(
    Watchlist,
    watchlist_table,
    properties={
        "items": relationship(
            WatchlistItem,
            order_by=watchlist_item_table.c.position,
            cascade="all, delete-orphan",
            passive_deletes=True,
            lazy="raise",
        ),
    },
)
mapper_registry.map_imperatively(WatchlistItem, watchlist_item_table)
```

- `lazy="raise"`, as on `User.refresh_tokens`: the repositories load the children explicitly with
  `selectinload`. `WalletRepository.lock(user_id)` and `WatchlistRepository.lock(user_id)` run
  `SELECT … FOR UPDATE` on the parent row and then load the children, with `populate_existing` so that
  children already in the session are replaced by what was read after the lock.
- `passive_deletes=True` on `Watchlist.items`, as on `User.refresh_tokens`: deleting a watchlist leaves its
  items to the database's `ON DELETE CASCADE` instead of loading them first.
- `LedgerEntry` has no relationship. `LedgerRepository` adds entries and lists them for the portfolio
  history, so there's never a reason to load them through a wallet.

#### Tables (`wallet/orm.py`)

```python
from sqlalchemy import (
    UUID,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    PrimaryKeyConstraint,
    String,
    Table,
    func,
)

from vce.db import metadata
from vce.settings import CASH_DECIMALS, CASH_PRECISION, COIN_DECIMALS, COIN_PRECISION

wallet_table = Table(
    "wallet",
    metadata,
    Column("user_id", UUID, ForeignKey("user.id", ondelete="CASCADE"), primary_key=True),
    Column("cash", Numeric(CASH_PRECISION, CASH_DECIMALS), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint("cash >= 0", name="ck_wallet_cash_not_negative"),
)

holding_table = Table(
    "holding",
    metadata,
    Column("user_id", UUID, ForeignKey("wallet.user_id", ondelete="CASCADE"), nullable=False),
    Column("coin_id", String(256), ForeignKey("coin.id", ondelete="RESTRICT"), nullable=False),
    Column("amount", Numeric(COIN_PRECISION, COIN_DECIMALS), nullable=False),
    PrimaryKeyConstraint("user_id", "coin_id", name="pk_holding"),
    CheckConstraint("amount > 0", name="ck_holding_amount_positive"),
)

ledger_entry_table = Table(
    "ledger_entry",
    metadata,
    Column("id", UUID, primary_key=True),
    Column("user_id", UUID, ForeignKey("wallet.user_id", ondelete="CASCADE"), nullable=False),
    Column("kind", String(16), nullable=False),
    Column("cash_amount", Numeric(CASH_PRECISION, CASH_DECIMALS), nullable=False),
    Column("coin_id", String(256), ForeignKey("coin.id", ondelete="RESTRICT")),
    Column("coin_amount", Numeric(COIN_PRECISION, COIN_DECIMALS)),
    Column("price", Numeric(COIN_PRECISION, COIN_DECIMALS)),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint(
        "(kind = 'grant' AND cash_amount > 0"
        " AND coin_id IS NULL AND coin_amount IS NULL AND price IS NULL)"
        " OR (kind = 'buy' AND cash_amount < 0"
        " AND coin_id IS NOT NULL AND coin_amount > 0 AND price > 0)"
        " OR (kind = 'sell' AND cash_amount >= 0"
        " AND coin_id IS NOT NULL AND coin_amount < 0 AND price > 0)",
        name="ck_ledger_entry_kind_shape",
    ),
    Index("ix_ledger_entry_user_id_created_at", "user_id", "created_at"),
)
```

Settings: `CASH_PRECISION = 20`, `CASH_DECIMALS = 2`, `COIN_PRECISION = 38`, `COIN_DECIMALS = 18`.

- **Foreign keys point at `wallet`, not `user`.** A holding or a ledger entry can't exist without a wallet.
  Deleting a user cascades: user → wallet → holdings and ledger entries.
- **`coin_id` is `RESTRICT`.** A coin someone holds or once traded can't be deleted out from under the
  ledger.
- **The CHECKs repeat the domain rules** as a last line of defence: no negative cash, no zero holdings, and
  one CHECK for the shape of each entry kind (a grant has no coin, a buy pays cash for coins, a sell does the
  reverse).
- **A sell allows `cash_amount = 0`.** Selling a tiny amount (worth under half a cent) rounds the proceeds
  down to 0.00. Either allow that, as here, or have the request schema set a minimum sell value.
- **`kind` is a `String` plus the CHECK, not a Postgres `ENUM`.** Adding a kind later (e.g. `fee`) is then a
  constraint change in a migration, instead of an `ALTER TYPE`.
- **`(user_id, created_at)` index:** the portfolio history replays one user's entries in time order. Entries
  written in one transaction share `created_at` (`now()` is the transaction's start time), so the replay
  orders by `(created_at, id)`. UUID v7 ids sort by creation time.

### Dependency direction

```
user ◀── wallet ◀── portfolio
            │            │
coins ◀─────┴────────────┘
  ▲
  └──── watchlist

auth ──▶ wallet, watchlist   (sign-up opens the wallet and the default watchlist)
```

- `coins` and `user` import no other domain.
- `wallet` and `watchlist` know `user` and `coins` only through foreign keys (ids), never through imports of
  their classes.
- `portfolio` reads through the unit of work's repositories (`wallets`, `ledger`, `coins`, `coin_prices`) and
  owns no repository of its own, the way `auth` reads `uow.users`.
- `auth` is the only package that creates users, so it is the one that also creates their wallet and
  watchlist (next section).

### Sign-up: every user starts with a wallet and a watchlist

Decided: separate classes (option A), and the domains stay apart.

- `User` stays credentials only.
- `auth/domain.py` doesn't import `wallet` or `watchlist`.
- Only the auth **services** use them, the same way `auth/services.py` already uses `User.from_password` and
  `User.from_github`.

**The rule:** a user never exists without a wallet (holding the sign-up grant) and a watchlist. Nothing in the
database can enforce "every user has a wallet row", so one service helper must.

**Each domain builds its own starting state.** These are plain constructors, with no I/O and no knowledge of
`auth`:

- `Wallet.open(user_id, grant) -> tuple[Wallet, LedgerEntry]` in [wallet/domain.py](../vce/wallet/domain.py)
- `Watchlist.default(user_id, coin_ids) -> Watchlist` in [watchlist/domain.py](../vce/watchlist/domain.py)

**The auth services put them together** ([auth/services.py](../vce/auth/services.py)):

```python
async def _add_new_account(user: User, uow: AbstractUnitOfWork) -> None:
    """The one place a new user is added, with what every user starts with. Runs inside the caller's unit of
    work, so the caller's commit stores all of it or nothing."""
    await uow.users.add(user)
    wallet, grant = Wallet.open(user.id, SIGNUP_GRANT)
    await uow.wallets.add(wallet)
    await uow.ledger.add(grant)
    coin_ids = await uow.coins.existing_ids(DEFAULT_WATCHLIST_COIN_IDS)
    await uow.watchlists.add(Watchlist.default(user.id, coin_ids))
```

- Users are created in two places: `register_with_password` (password sign-up), and `_register_github_user`,
  which `login_with_github` calls on a first GitHub login. Both call `_add_new_account` instead of
  `uow.users.add`. The commit stays where it is today.
- `existing_ids` filters the default coins to those in the catalogue, because the watchlist rows have a
  foreign key to `coin`. The catalogue is only empty in the first seconds of a fresh deploy, before the sync
  process's first run (see [Coin catalogue](#coin-catalogue)). A sign-up in that window gets an empty
  watchlist, which is accepted.
- If the commit hits the email or GitHub id unique constraint, the whole account rolls back. That leaves no
  orphan wallet.

**Why not a `wallet` or `watchlist` service?** A service opens its own `async with uow:` block, and blocks
must not nest (see `vce/uow.py`). The new user's wallet has to be stored in the same transaction as the user,
so `auth` calls the domain constructors and the repositories inside its own block.

**Settings** ([settings.py](../vce/settings.py)): `SIGNUP_GRANT = Decimal("10000")` and
`DEFAULT_WATCHLIST_COIN_IDS = ("bitcoin", "ethereum")`.

**No data migrations for existing users.** Every user signs up after the deploy, so `_add_new_account` gives
each one a wallet and a watchlist. The migrations only change the schema. This holds on two conditions:

- **Prod is recreated before, or with, the phase 2 deploy.** Phase 2 reaching a prod database that still has
  old users would leave them without a wallet, and `/portfolio` would fail for them.
- **The dev database is reset once**, by deleting the `dev_db` Docker volume and signing up again. Its
  current users have neither a wallet nor a watchlist.

**By phase:** in phase 1, `_add_new_account` adds only the user and the watchlist. Phase 2 adds the wallet
and the grant.

**Tests** (in `tests/auth/`): password sign-up and GitHub sign-up each create the wallet, the grant entry and
the default watchlist. A default coin missing from the catalogue is skipped. A sign-up that fails the unique
constraint leaves nothing behind.

### Naming

- **`ledger_entry`, not `transaction`.** "Transaction" already means the database transaction everywhere in
  `uow.py` and the services. The Transactions page in the nav reads ledger entries, and the API can still call
  them transactions.
- **`coin_amount` and `cash_amount`, not `quantity` / `value`.** They're signed deltas, the same in every
  entry. A buy is `coin_amount > 0, cash_amount < 0`.
- **Money types.** One `Numeric(38, 18)` for coin amounts, which fits ETH's 18 decimals, and for prices. Cash
  uses `Numeric(20, 2)`. Put both as constants in `settings.py`, next to `EMAIL_MAX_LENGTH`.

### Tests

The test folders mirror the packages, as `tests/auth/` and `tests/user/` do today:

```
tests/
├── conftest.py          + the database fixtures, which also check the models match the migrations
├── coins/       test_services.py (sync_coins), test_coingecko.py (get_markets), test_router.py,
│                test_repository.py (db: latest, series, add, upsert)
├── wallet/      test_domain.py   (open, buy, sell, insufficient funds), test_repository.py (db, phase 2)
├── portfolio/   test_domain.py   (PortfolioHistory, Portfolio), test_services.py, test_router.py
└── watchlist/   test_domain.py, test_services.py, test_router.py, test_repository.py (db)
```

`tests/fakes.py` gets the fakes for the new repositories, and `FakeUnitOfWork` gets the matching attributes.
`db` marks the tests that need Postgres (see [Database tests](#database-tests)).

## Computing the numbers

### Portfolio value over time (chart)

```
value(t) = cash(t) + Σ_coin  amount_coin(t) × price_coin(t)
```

- `cash(t)` and `amount_coin(t)` are **step functions** that change only at the user's transactions. Replay
  the user's ledger (small) in time order.
- `price_coin(t)` comes from `CoinPriceRepository.series` on the range's grid, `ChartRange.grid(now, since)`.
- The ledger is replayed as of the same points, so every term of `value(t)` means "as of t". The grid's
  **last point** is `now`, where `series` returns the same prices as `latest()`, so the chart ends exactly at
  the header value.
- The chart starts no earlier than the account's `created_at`. Before that, the user had nothing.

This belongs in a domain class, e.g. `PortfolioHistory(transactions, prices).values(grid)`. It is pure, so it
can be unit-tested without a database.

### One source for every 24 h change

Every "24 h" number on the page compares two reads of `coin_price`: `latest(ids)` and
`latest(ids, at=now − 24h)`. CoinGecko's own `price_change_24h` is not stored. If it were, the watchlist and
the Crypto section would measure the change over CoinGecko's window, while the header and the chart used
ours, and the numbers could disagree.

| Number | Formula |
| --- | --- |
| Watchlist, per coin % | `price_now / price_24h_ago − 1` |
| Crypto section, per coin | `amount_now × (price_now − price_24h_ago)`, and its % as for the watchlist |
| Crypto section total | the sum of the per-coin amounts |
| Header | `value(now) − value(now − 24h)` from the chart's series |

**Header.** The system is **closed**: the only inflow is the grant, and a buy or sell only moves value
between cash and crypto. So the difference is real profit and loss (fees aside) and needs no flow adjustment.
If the account is younger than 24 h, the start is the first point after the grant.

**No sample 24 h old.** That's the case on the first day after the recreated deploy, and for a coin added less
than 24 h ago. The change is then `null` and the UI shows "—". Measuring from the oldest sample instead would
label a shorter change as "24 h".

After a trade within the last 24 h, the Crypto section total can differ from the header (see open decision
3).

## Endpoints

All of these need `CurrentUser` and follow the `fastapi-router` skill: thin routes, one service call, a
prefix per router.

| Method | Path | Returns |
| --- | --- | --- |
| `GET` | `/portfolio` | Header, split rows, Crypto and Cash sections in one response (see below) |
| `GET` | `/portfolio/history?range=1H\|24H\|1W\|1M\|1Y\|ALL` | `{ range, points: [{ t, value }] }`. Unknown range → 422 (enum). |
| `GET` | `/watchlist` | `[{ coin, price, price_at, change_24h_percent, sparkline: [price…] }]` in `position` order. The sparkline is the price as of each hour of the last 24 h, plus now: `series(ids, time_grid(now − 24h, now, 1h))`. `price` and `price_at` are `null` for a coin with no sample yet, and `change_24h_percent` is `null` without a sample 24 h old. |
| `PUT` | `/watchlist/{coin_id}` | 204. Idempotent add at the end. Unknown coin → 404. |
| `DELETE` | `/watchlist/{coin_id}` | 204. Idempotent. |
| `PUT` | `/watchlist` | 204. Body is the ordered list of `coin_id`. Must be the same set as stored, otherwise 409. |

`GET /portfolio` response:

```json
{
  "currency": "usd",
  "prices_at": "2026-11-28T10:05:00Z",
  "total": "10234.12",
  "change_24h": { "amount": "234.12", "percent": "2.34" },
  "cash": "4000.00",
  "crypto": {
    "total": "6234.12",
    "change_24h": { "amount": "...", "percent": "..." },
    "holdings": [
      {
        "coin": { "id": "bitcoin", "name": "Bitcoin", "symbol": "btc", "image_url": "..." },
        "amount": "0.05",
        "price": "...",
        "value": "...",
        "change_24h": { "amount": "...", "percent": "..." }
      }
    ]
  }
}
```

**Why one `/portfolio` call, but history separate:** the header, split and sections come from the same balances
and prices, so one query set builds them all. History is heavier and is re-requested every time the user
switches range.

**`prices_at`:** the oldest `ts` among the prices used, so the UI can flag stale prices (see
[Prerequisites and risks](#prerequisites-and-risks)).

**Decimals:** Pydantic serializes `Decimal` as a JSON **string**. The web side parses it and formats it for
display. It must not do arithmetic on JS floats.

**Web impact:** a range switch happens in the browser. The browser only talks to `web`, and the tokens are
httpOnly. So `web` needs a route handler or server action that proxies `/portfolio/history` through
`backendFetch`.

## Coin catalogue

Decided. The catalogue is the set of coins the exchange lists: those users can watch, hold and trade.

**Today:**

- `POST /coins {symbol}` downloads CoinGecko's full `/coins/list` on every call, then adds **every** coin with
  that symbol, look-alike tokens included. It needs no login.
- `DELETE /coins/{id}` needs no login either.
- `GET /coins/{symbol}` returns a list, because symbols aren't unique.
- `get_coins_data` sends no `per_page`, so CoinGecko's default of 100 would silently cut off a larger
  catalogue.

### The list: CoinGecko ids in the code

`vce/coins/catalogue.py`:

```python
"""The coins the exchange lists, by CoinGecko id. The sync process keeps the coin table in line with this
list. Changing it is a reviewed commit and a deploy, never an endpoint."""

CATALOGUE_COIN_IDS = (
    "bitcoin", "ethereum", "ripple", "binancecoin", "solana", "dogecoin", "cardano", "tron",
    "chainlink", "avalanche-2", "stellar", "sui", "bitcoin-cash", "hedera-hashgraph", "litecoin",
    "polkadot", "shiba-inu", "uniswap", "near", "aave",
)
```

- **Ids, not symbols**, so a look-alike token can't get in.
- **No stablecoins** (USDT, USDC). Cash is USD, so a coin pegged to 1 USD adds nothing to a virtual exchange.
- **A typo is caught at runtime.** An id CoinGecko doesn't know is simply missing from its response, and the
  sync logs a warning naming it.

### Who writes `coin`: the sync process

Each sync run already calls `/coins/markets` for these ids, and the response carries the catalogue fields
(name, symbol, image, max supply) next to the price. So one call per run does both, in one transaction:

1. **Upsert the catalogue:** insert coins that are missing, and update name, symbol, image and max supply if
   CoinGecko changed them (`INSERT … ON CONFLICT (id) DO UPDATE`).
2. **Append the prices** to `coin_price`, as in [Background price sync](#background-price-sync).

The point of the one-table design still holds: prices live only in `coin_price`, and each table has one
writer.

**Why no seed script at API start.** A seed would need CoinGecko for names and images, so it would run
`vce-migrate && vce-seed-coins && fastapi …`:
- If CoinGecko were down or rate-limiting, the seed would fail and the API wouldn't start. Login and sign-up
  would go down because of a third party.
- `restart: always` would turn that into a crash loop, spending a CoinGecko credit on every retry.
- Every deploy (Watchtower restarts the container) would depend on CoinGecko answering at that moment.

The sync process already retries on failure, and the API never calls CoinGecko. So the API's startup depends
only on the database, which it needs anyway.

**A fresh deploy:**

1. `db` starts, then `api` migrates and starts. The catalogue is empty, but the API works.
2. `sync` starts. Its first runs fail until the migrations are done, log the error, and retry.
3. The first successful run fills `coin` with the 20 coins and stores their first prices.
4. Later runs update the catalogue fields if CoinGecko changed them, and append prices.

**Accepted gap:** a sign-up between steps 1 and 3 gets an empty default watchlist, because Bitcoin and
Ethereum aren't in `coin` yet (see
[Sign-up](#sign-up-every-user-starts-with-a-wallet-and-a-watchlist)). On a fresh deploy that window is
seconds. Closing it would take a data migration with hardcoded rows for the default coins, which isn't worth
it.

### Endpoints: read-only

| Today | After |
| --- | --- |
| `POST /coins {symbol}` | **removed**, with `add_coins`, `get_coin_ids_from_symbol`, `CoinCreate`, `InvalidCoinSymbol`, `CoinAlreadyExists` |
| `DELETE /coins/{id}` | **removed**, with `delete_coin` |
| `GET /coins/{symbol}` | **replaced** by `GET /coins` (the whole catalogue, for the watchlist's "add coin" picker and a future Explore page) and `GET /coins/{id}` (404 for an unknown id) |

The responses carry catalogue fields only (`CoinResponse`: id, name, symbol, image URL, max supply). They need
no login, because the catalogue is public market data.

### Removing a coin

Taking an id out of the list stops its upserts and price updates, but keeps its `coin` row, because holdings,
ledger entries and watchlists reference it. Anyone holding it would see a frozen price. So **only remove a coin
nobody holds**. With 20 well-known coins this isn't expected to happen, so nothing is built for it now.

## Background price sync

Today nothing refreshes prices. The Home screen needs a periodic job that runs every 1 to 5 minutes:

1. Take the ids from `CATALOGUE_COIN_IDS`.
2. Call `/coins/markets` with up to 250 ids per call (`per_page=250`), so one call covers 20 coins.
3. Upsert the catalogue rows (see [Coin catalogue](#coin-catalogue)), and insert one `coin_price` row per
   coin.

**Prices are only appended.** The sync never updates a `coin_price` row.

- **The sample's `ts` is CoinGecko's `last_updated`, not our clock.** The insert is
  `ON CONFLICT (coin_id, ts) DO NOTHING`, so a coin CoinGecko hasn't updated since the last tick adds no row.
  Stamping it with our clock would store a stale price as if it were fresh. The chart carries the last price
  forward over the gaps.
- **Out-of-order runs are harmless, with no extra code.** A slow or duplicate run can only insert a sample
  older than the newest one, and `latest()` never picks it. A single table holding both "current" and
  "history" needs no guard against an old price overwriting a new one.
- **History is never updated in place.** Only the downsampling job (open decision 6) rewrites it, replacing
  old 5-minute rows with hourly ones.

### Changes to the `coins` package

Phase 1 splits `coins` into catalogue and prices. `sync_coins` replaces `refresh_coins`, and the
add-by-symbol and delete code goes (see [Coin catalogue](#coin-catalogue)).

**Domain** (`coins/domain.py`):

```python
class Coin:
    """A coin in the catalogue: what it is, never what it's worth. Prices are CoinPrice rows."""

    def __init__(self, id: str, name: str, symbol: str, image_url: str | None, max_supply: Decimal | None):
        self.id = id
        self.name = name
        self.symbol = symbol
        self.image_url = image_url
        self.max_supply = max_supply


class CoinPrice:
    """A coin's price as of ts, which is CoinGecko's last_updated. The newest one is the current price."""

    def __init__(self, coin_id: str, ts: datetime, price: Decimal):
        self.coin_id = coin_id
        self.ts = ts
        self.price = price
```

**CoinGecko adapter** (`coins/coingecko.py`): one function, `get_markets`, replaces `get_coins_data` and
`get_coin_ids_from_symbol`. It returns each coin's catalogue data and current price, parsed from the same
`/coins/markets` response.

```python
MARKETS_PAGE_SIZE = 250  # CoinGecko's maximum per_page


@dataclass(frozen=True)  # pydantic.dataclasses
class CoinSyncData:
    """One coin as CoinGecko's /coins/markets describes it: its catalogue data and its current price. price and
    price_ts are None when CoinGecko gave none."""

    id: str
    name: str
    symbol: str
    image_url: str | None
    max_supply: Decimal | None
    price: Decimal | None
    price_ts: datetime | None

    @classmethod
    def from_json(cls, item: dict) -> Self:
        return cls(
            id=item["id"], name=item["name"], symbol=item["symbol"], image_url=item["image"],
            max_supply=item["max_supply"], price=item["current_price"], price_ts=item["last_updated"],
        )


async def get_markets(
    coin_client: AsyncClient, ids: Sequence[str], vs_currency: str = VS_CURRENCY
) -> list[CoinSyncData]:
    """The coins CoinGecko knows among ids. An unknown id is simply missing from the result."""
    coins = []
    for start in range(0, len(ids), MARKETS_PAGE_SIZE):
        batch = ids[start : start + MARKETS_PAGE_SIZE]
        res = await coin_client.get(
            "/coins/markets",
            params={
                "ids": ",".join(batch),
                "vs_currency": vs_currency,
                "per_page": MARKETS_PAGE_SIZE,
                "page": 1,  # a batch never has more ids than fit on one page, so page 1 holds all of them
            },
        )
        res.raise_for_status()
        items = json.loads(res.text, parse_float=Decimal)  # Decimal straight from the JSON text, no float
        coins += [CoinSyncData.from_json(item) for item in items]
    return coins
```

- **Paging is by batches of ids, not by `page`.** `ids` limits the result to the listed coins, one row each,
  and `per_page` caps it (CoinGecko's default is 100, the cause of today's cut-off). A batch never has more
  ids than `per_page`, so page 1 holds the whole answer: 20 coins take one request, 600 would take three.
  Paging through one long id list instead would repeat every id in every request's URL.
- **One parse, two uses.** `sync_coins` builds a `Coin` and a `CoinPrice` from the same `CoinSyncData`.
- **`price` is `None` rather than the coin skipped.** A coin without a current price is still a valid
  catalogue entry. Only its price sample is left out, by `sync_coins`.
- **`CoinSyncData` is flat, with plain values only,** so the CoinGecko adapter doesn't depend on the domain
  model. `sync_coins` maps it onto `Coin` and `CoinPrice`. It is a pydantic dataclass, as `AGENTS.md` asks
  for non-mapped classes, and pydantic converts the JSON numbers to `Decimal` and the ISO times to `datetime`.
  It lives in `coingecko.py` because it describes CoinGecko's response, not a domain concept.
- **Prices are `Decimal` from the JSON text** (`parse_float=Decimal`), so no float rounding ever happens.
- **`raise_for_status()`.** Today's code would parse an error response, e.g. a rate-limit message, as coin
  data. Now an error ends the run, and the sync loop logs it and retries.
- **Checked by running it** against a fake CoinGecko: a coin without a price comes back with `price=None`,
  and an unknown id is missing from the result.

**Service** (`coins/services.py`):

```python
async def sync_coins(
    uow: AbstractUnitOfWork, coin_client: AsyncClient, coin_ids: Sequence[str] = CATALOGUE_COIN_IDS
) -> None:
    """Bring the catalogue in line with coin_ids and append each coin's current price. CoinGecko is asked
    first, outside the transaction, so no database connection is held while it answers."""
    synced = await get_markets(coin_client, coin_ids)
    missing = set(coin_ids) - {d.id for d in synced}
    if missing:
        LOGGER.warning("CoinGecko returned no data for %s", sorted(missing))
    coins = [
        Coin(id=d.id, name=d.name, symbol=d.symbol, image_url=d.image_url, max_supply=d.max_supply)
        for d in synced
    ]
    prices = [
        CoinPrice(coin_id=d.id, ts=d.price_ts, price=d.price)
        for d in synced
        if d.price is not None and d.price_ts is not None
    ]
    async with uow:
        await uow.coins.upsert(coins)
        await uow.coin_prices.add(prices)
        await uow.commit()


async def get_catalogue(uow: AbstractUnitOfWork) -> list[Coin]: ...


async def get_coin(id: str, uow: AbstractUnitOfWork) -> Coin:
    """Raises CoinNotFound."""
```

- **One transaction, coins first.** A new coin is upserted before its first price is inserted, so the price's
  foreign key is always satisfied.
- **No read before the CoinGecko call.** The list in the code says which coins to fetch, so the sync no
  longer reads ids from the database. That makes it one transaction instead of `refresh_coins`' two.
- **`coin_ids` defaults to the catalogue**, so the sync process passes nothing; tests pass a short list.
- **`get_catalogue` returns the coins sorted by name**, a stable order for the "add coin" picker.

**Repositories** (`coins/repository.py`):

```python
CATALOGUE_FIELDS = ("name", "symbol", "image_url", "max_supply")


class CoinRepository:
    ...  # get_by_id and list stay; add, exists, get_by_symbol, delete and update_market_data go

    async def upsert(self, coins: Sequence[Coin]) -> None:
        """Insert new coins, and update the catalogue fields of stored ones."""
        if not coins:
            return
        stmt = insert(coin_table)
        stmt = stmt.on_conflict_do_update(
            index_elements=["id"], set_={f: stmt.excluded[f] for f in CATALOGUE_FIELDS}
        )
        await self.session.execute(
            stmt, [{"id": c.id, **{f: getattr(c, f) for f in CATALOGUE_FIELDS}} for c in coins]
        )

    async def existing_ids(self, ids: Iterable[str]) -> list[str]:
        """Which of these ids are in the catalogue, in the given order. Used for the default watchlist."""


class CoinPriceRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, prices: Sequence[CoinPrice]) -> None:
        """Insert the prices. One already stored for the same coin and time is skipped."""
        if not prices:
            return
        stmt = insert(coin_price_table).on_conflict_do_nothing(index_elements=["coin_id", "ts"])
        await self.session.execute(stmt, [{"coin_id": p.coin_id, "ts": p.ts, "price": p.price} for p in prices])

    async def latest(self, coin_ids: Sequence[str], at: datetime | None = None) -> dict[str, CoinPrice]:
        """The newest price per coin, or the newest at or before `at`. A coin with none is left out. One index
        lookup per coin: never replace this with DISTINCT ON, which reads the whole history."""
        newest = select(coin_price_table).where(coin_price_table.c.coin_id == coin_table.c.id)
        if at is not None:
            newest = newest.where(coin_price_table.c.ts <= at)
        newest = newest.order_by(coin_price_table.c.ts.desc()).limit(1).lateral()
        price = aliased(CoinPrice, newest)
        stmt = select(price).select_from(coin_table).join(newest, true()).where(coin_table.c.id.in_(coin_ids))
        result = await self.session.execute(stmt)
        return {p.coin_id: p for p in result.scalars()}

    async def series(self, coin_ids: Sequence[str], grid: Sequence[datetime]) -> dict[str, list[CoinPrice]]:
        """Each coin's price as of each grid point: its newest sample at or before the point, in grid order. A
        point before the coin's first sample is left out. The returned CoinPrice.ts is the grid point."""
        if not coin_ids or not grid:
            return {}
        coin = func.unnest(literal(list(coin_ids), ARRAY(String))).table_valued("id").render_derived(name="coin")
        point = (
            func.unnest(literal(list(grid), ARRAY(DateTime(timezone=True))))
            .table_valued("t")
            .render_derived(name="point")
        )
        as_of = (
            select(coin_price_table.c.price)
            .where(coin_price_table.c.coin_id == coin.c.id, coin_price_table.c.ts <= point.c.t)
            .order_by(coin_price_table.c.ts.desc())
            .limit(1)
            .lateral("as_of")
        )
        stmt = (
            select(coin.c.id.label("coin_id"), point.c.t.label("ts"), as_of.c.price)
            .select_from(coin.join(point, true()).join(as_of, true()))
            .order_by(coin.c.id, point.c.t)
        )
        prices: dict[str, list[CoinPrice]] = defaultdict(list)
        for row in await self.session.execute(stmt):  # ordered by coin, then point
            prices[row.coin_id].append(CoinPrice(coin_id=row.coin_id, ts=row.ts, price=row.price))
        return dict(prices)
```

- **`latest` and `series` were compiled against SQLAlchemy 2.0.40**, the version in `uv.lock`. They produce
  the queries shown under [Data model](#data-model) and
  [Price series](#price-series-prices-as-of-a-time-grid). `ARRAY` is
  `sqlalchemy.dialects.postgresql.ARRAY`.
- **`series` was checked with `EXPLAIN`** on the dev database. With so few rows Postgres picks a sequential
  scan, which is cheaper at that size. With `enable_seqscan = off`, which shows the plan a large table gets,
  each lookup is `Index Scan Backward using coin_price_pkey` under `Limit`, with both `coin_id` and `ts <= t`
  as index conditions.
- **`series` builds its `CoinPrice` objects itself** instead of loading mapped rows, because each `ts` is a
  grid point, not a stored sample. The objects aren't tracked by the session, and nothing writes them back.
- **`insert` is `sqlalchemy.dialects.postgresql.insert`**, for `ON CONFLICT`. Both writes use Core, not
  `session.add`: `session.add` would fail the whole transaction on the first existing row instead of skipping
  (`coin_price`) or updating it (`coin`). Both classes are still mapped, for the reads.
- **`upsert` was compiled against SQLAlchemy 2.0.40.** It produces `INSERT INTO coin … ON CONFLICT (id) DO
  UPDATE SET name = excluded.name, symbol = excluded.symbol, image_url = excluded.image_url, max_supply =
  excluded.max_supply`.
- **`CoinResponse`** (the coin endpoints) returns catalogue fields only. Prices reach the web app through
  `/portfolio` and `/watchlist`.
- **`uow.py`** gets `coin_prices: CoinPriceRepository`. `tests/fakes.py` gets the matching fakes: coins in a
  dict keyed by id (an upsert replaces the catalogue fields), and prices in a dict keyed by `(coin_id, ts)` so
  that a duplicate is skipped, as in Postgres.

**Tests** (replacing today's add, get, delete and refresh tests):
- `tests/coins/test_services.py`:
  - a sync stores every listed coin and one price per coin;
  - a coin with a `null` price or time is catalogued, but adds no price;
  - a second sync with an unchanged `last_updated` adds no price;
  - a sync updates a stored coin whose name or image changed;
  - an id CoinGecko doesn't return is logged and skipped;
  - `get_coin` raises `CoinNotFound` for an unknown id.
- `tests/coins/test_coingecko.py`: `get_markets` parses prices as `Decimal`, returns `price=None` for an
  incomplete coin, batches more than 250 ids, and raises on an error response.
- `tests/coins/test_router.py`: `GET /coins` and `GET /coins/{id}` (404 for an unknown id), following the
  `fastapi-router` skill.
- `tests/coins/test_repository.py` (`db`, see [Database tests](#database-tests)):
  - `latest` returns the newest price per coin, and with `at=` the newest at or before it;
  - `latest` leaves out a coin without a price;
  - `series` returns each coin's price as of each grid point;
  - `series` carries the previous price over a step without a sample;
  - `series`' first point uses a sample from before the grid starts;
  - `series` leaves out points before a coin's first sample;
  - `series`' last point, at `now`, equals `latest()`;
  - `add` skips a price already stored for the same coin and time;
  - `upsert` inserts new coins and updates the catalogue fields of stored ones.

  The service tests keep using the fakes, which implement `latest(…, at=…)` with the same semantics.

### The sync process

Prices are stored by a process of their own, never during a request. The API only reads them, so a slow or
failing CoinGecko never slows down Home: the page shows the last stored prices, and their `ts` tells the UI
how old they are.

```
sync process (every 5 min)            API (on each request)
──────────────────────────            ─────────────────────
CoinGecko /coins/markets              GET /portfolio, /watchlist, …
   ↓                                     ↓
upsert coin, append coin_price ─ DB ─▶  read coin + coin_price
```

**Script** (`vce/scripts/sync.py`, next to `migrate.py`):

```python
"""`vce-sync`: keep coin prices fresh. Runs forever, one sync per interval, in a container of its own."""

import asyncio
import logging

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from vce.coins.coingecko import new_coingecko_client
from vce.coins.services import sync_coins
from vce.orm import start_orm_mappers
from vce.settings import BACKEND_DB_URL, COIN_SYNC_INTERVAL_SECONDS
from vce.uow import SqlAlchemyUnitOfWork
from vce.utils import get_logger

LOGGER = get_logger(__name__)


async def run() -> None:
    start_orm_mappers()
    engine = create_async_engine(BACKEND_DB_URL)
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    LOGGER.info("Syncing coin prices every %d s", COIN_SYNC_INTERVAL_SECONDS)
    try:
        async with new_coingecko_client() as coin_client:
            while True:
                try:
                    await sync_coins(SqlAlchemyUnitOfWork(sessionmaker), coin_client)
                except Exception:
                    # CoinGecko down or rate-limited, or the database not migrated yet: retry on the next run
                    LOGGER.exception("Price sync failed")
                # Measured from the end of a run, so runs never overlap however slow CoinGecko is
                await asyncio.sleep(COIN_SYNC_INTERVAL_SECONDS)
    finally:
        await engine.dispose()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")
    asyncio.run(run())
```

- **It reuses the API's code paths.** The `sync_coins` service (see
  [Changes to the `coins` package](#changes-to-the-coins-package)), the unit of work and the ORM mappers, so
  the sync has no database code of its own. It builds the engine the way the `lifespan` in `app.py` does,
  and the CoinGecko client with `new_coingecko_client()` from `coingecko.py`, which adds the API key header.
- **One failed tick doesn't stop the process.** The exception is logged and the next tick retries. This also
  covers the first ticks after a fresh deploy, before `api` has run the migrations.
- **Stopping is safe.** `docker stop` sends SIGTERM, which ends the process at once (see `init: true` below).
  Each tick writes in one transaction, so an interrupted tick rolls back and leaves no half-written prices.
- **The interval is measured from the end of a tick**, so ticks never overlap even if CoinGecko is slow.

**Entry point** (`pyproject.toml`):

```toml
[project.scripts]
vce-migrate = "vce.scripts.migrate:main"
vce-sync = "vce.scripts.sync:main"
```

**Settings** (`settings.py`): `COIN_SYNC_INTERVAL_SECONDS` (default 300) and `COIN_API_KEY` (optional; an empty
value counts as unset).

**Compose service** (dev and prod), the same image as `api` with a different command:

```yaml
  sync:
    build:                      # prod: image: miromlynarik/vce-api:prod
      context: ./api
      dockerfile: Dockerfile.dev
    container_name: sync
    command: ["vce-sync"]
    init: true
    environment:
      - BACKEND_DB_USER=postgres
      - BACKEND_DB_PASSWORD=postgres
      - BACKEND_DB_HOST=db
      - BACKEND_DB_NAME=postgres
      - COIN_API_KEY=${COIN_API_KEY:-}
    depends_on:
      - db
      - api                     # api runs the migrations on start
    restart: always
    volumes:                    # dev only, like api: restart the container to pick up code changes
      - ./api/vce:/app/vce
    networks:
      - caddy
```

The image needs no change: `uv sync` installs the `vce-sync` entry point into the venv, which is on `PATH`,
and `command:` replaces the `CMD` (migrate + start the API).

**`init: true`:** Docker's small init process runs as PID 1 and passes `docker stop`'s SIGTERM on to `vce-sync`.
Without it, `vce-sync` would be PID 1 itself, and Linux ignores a signal sent to PID 1 unless the process
handles it, which `vce-sync` doesn't. `docker stop` would then wait 10 seconds and kill it (checked: exit code
137 without `init`, a stop in 0.2 s with it). Handling SIGTERM in the code would also work, but needs more
code for the same result.

**Why its own container:**

- Running it in the API `lifespan` would start one loop per worker process, and API restarts would stop it.
  If the lifespan is preferred anyway, the loop needs a Postgres advisory lock so that only one runs.
- A task queue (Celery, arq) or a scheduler library pays off with many jobs, retries, or jobs started by
  users. This is one periodic job with one CoinGecko call per tick, so a loop is enough.

**Rate limits:** the docs read for this analysis don't state the Demo plan's per-minute limit. Each successful
call uses one credit from the monthly quota. One call per tick is about 9k calls a month at 5 minutes, or 43k
at 1 minute. Check against the plan in the CoinGecko dashboard. The optional `COIN_API_KEY` setting is sent as
the `x-cg-demo-api-key` header.

## Prerequisites and risks

- **The unauthenticated coin endpoints and adding by symbol** are resolved by the
  [Coin catalogue](#coin-catalogue): the catalogue is a list of ids in the code, and the endpoints become
  read-only. This lands in phase 1, before any holding can reference a coin.
- **Removing a coin someone holds** would freeze its price for them. Rule: only remove a coin nobody holds
  (see [Removing a coin](#removing-a-coin)).
- **Single quote currency.** Everything is valued in `VS_CURRENCY` (`usd`). Coinbase shows the user's local
  currency, and per-user currency is out of scope.
- **Stale prices.** If the sync process stops, Home silently shows old values. `/portfolio` returns
  `prices_at` (the oldest `ts` among the prices used) and `/watchlist` a `price_at` per coin, so the UI can
  flag it.
- **The `latest` rule.** Prices must be read through `CoinPriceRepository.latest` and `series`. A
  `DISTINCT ON (coin_id)` query, or a bucketed scan of the range, written elsewhere would read large parts of
  the price history and get slower every month.

## Database tests

Decided. Repository SQL (`latest`, `series`, `ON CONFLICT` writes), CHECK constraints and the migrations need
a real Postgres. The rest of the suite keeps running against fakes.

### Where: `vce_test` on the dev Postgres container

The tests use a database of their own, next to the dev one, on the same server: `TEST_DATABASE_URL`, by default
`postgresql+asyncpg://postgres:postgres@localhost:5433/vce_test`.

- **Created fresh on every run.** A session fixture connects to the `postgres` maintenance database and runs
  `DROP DATABASE IF EXISTS vce_test WITH (FORCE)`, then `CREATE DATABASE vce_test`.
  - Both need autocommit, because Postgres refuses them inside a transaction.
  - `WITH (FORCE)` (Postgres 13+) closes connections left open, e.g. by a crashed run or a database GUI, which
    would otherwise make the drop fail.
- **Safety guard.** The fixture drops the database, so it refuses to run unless the database name ends in
  `_test`. A mistyped `TEST_DATABASE_URL` can't wipe the dev database.
- **The `db` container must be running.** If it isn't reachable, the fixture stops the run with a hint to
  start it (`just rundev`, or `docker compose … up -d db`). `just test` only runs pytest; it doesn't start the
  container, so a test run never touches the dev containers:

  ```
  # Run the backend tests. The db tests need the dev db container running: it hosts the test database (vce_test).
  test *args:
      @cd api && uv run pytest {{args}}
  ```

### Schema: the real migrations

Right after creating the database, the session fixture runs `alembic upgrade head` against it. It uses
`alembic_config()` from `vce/scripts/migrate.py` and points it at the test database with
`config.set_main_option("sqlalchemy.url", …)`, which `migrations/env.py` already honours. The tests then
exercise exactly what prod runs, including CHECK constraints and server defaults.

**Right after migrating, the fixture checks that the models match the migrations**, with `command.check(config)`:
the same check as `just checkmig`, which raises when they differ. That's part of the setup rather than a test
of its own, because a mismatch makes the other database tests unreliable:

- **A model with something the migrations lack** (a forgotten migration for a new column): every test that
  touches it would fail with "column does not exist", and the real cause would be easy to miss among the
  failures.
- **Migrations with something the model lacks:** the tests would still pass, and the drift would go unnoticed.

If the check raises, the fixture stops the whole run with `pytest.exit`, like its guards for the database name
and an unreachable server: one message with the list of differences and the hint to add a migration. Nothing
runs against a drifted schema.

- **Why not let each database test error instead:** the report would repeat the same traceback once per
  database test, while the drift has to be fixed before anything else anyway. The cost of stopping is that
  tests not yet run, including ones that don't use the database, don't run in that session.
- **Why not a separate test for the check:** pytest runs files in path order, so `tests/test_migrations.py`
  would come after `tests/coins/`, and even run first, one failing test wouldn't stop the others from running
  against the drift.

### Isolation: an outer transaction, commits become savepoints

Each test runs on one connection inside one outer transaction, which is rolled back at the end. Sessions join
it with `join_transaction_mode="create_savepoint"`, so a service's `commit()` releases a savepoint and its
`rollback()` returns to one. Services and `SqlAlchemyUnitOfWork` run unchanged.

```python
# tests/conftest.py (sketch)
@pytest.fixture(scope="session")
def migrated_database_url() -> str:
    """A fresh vce_test database at the head migration, created once per run."""
    url = make_url(os.getenv("TEST_DATABASE_URL", DEFAULT_TEST_DATABASE_URL))
    if not url.database or not url.database.endswith("_test"):
        pytest.exit(f"Refusing to recreate {url.database!r}: test database names must end in _test")
    asyncio.run(recreate_database(url))  # DROP … WITH (FORCE) + CREATE, in autocommit
    config = alembic_config()
    config.set_main_option("sqlalchemy.url", url.render_as_string(hide_password=False))
    command.upgrade(config, "head")
    try:
        command.check(config)
    except AutogenerateDiffsDetected as e:
        pytest.exit(f"The models don't match the migrations; add a migration. {e}")
    return url.render_as_string(hide_password=False)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def sessionmaker(migrated_database_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Sessions that all work inside one outer transaction, rolled back after the test. A service's commit()
    releases a savepoint, and its rollback() returns to it, so services run unchanged."""
    start_orm_mappers()
    engine = create_async_engine(migrated_database_url, poolclass=NullPool)
    async with engine.connect() as connection:
        outer = await connection.begin()
        yield async_sessionmaker(
            bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        )
        await outer.rollback()
    await engine.dispose()


@pytest.fixture
def uow(sessionmaker: async_sessionmaker[AsyncSession]) -> SqlAlchemyUnitOfWork:
    return SqlAlchemyUnitOfWork(sessionmaker)
```

- **Nothing is ever committed**, so there's nothing to clean up, and the tests are fast.
- **The `UniqueViolation` path works too.** The unit of work's rollback returns to the savepoint, and the
  outer transaction stays usable for the rest of the test.

### Async: database tests are `async def`

The outer transaction lives on one asyncpg connection, which only works in the event loop that created it.
So the fixture, the test and the final rollback must share one loop. Today's style, a sync test calling
`asyncio.run(...)`, starts a new loop per call and can't do that.

The `anyio` pytest plugin is already installed (anyio 4.9.0, a FastAPI/httpx dependency), so this needs no new
dependency. A database test module starts with:

```python
pytestmark = [pytest.mark.anyio, pytest.mark.db]


async def test_latest_returns_the_newest_price_per_coin(uow: SqlAlchemyUnitOfWork): ...
```

The `anyio_backend` fixture above selects asyncio. The existing sync tests stay as they are.

### Selecting them: the `db` marker

`db` is registered in `[tool.pytest.ini_options]` in `pyproject.toml`. Database tests run by default (`just
test`), and `uv run pytest -m "not db"` runs the rest without the container.

### Limits, accepted for simplicity

- **No real concurrency tests.** Every session in a test shares one connection and one transaction, so
  `SELECT … FOR UPDATE` contention (two trades on one wallet, two tabs reordering one watchlist) can't happen.
  Those cases stay covered by the fakes, as `FakeUnitOfWork`'s `concurrent_write` does today. If a real
  locking test is ever needed, it gets its own fixture that commits for real and truncates afterwards.
- **`now()` is frozen per test.** Postgres's `now()` is the transaction's start time, and the outer
  transaction spans the whole test, so every `server_default=func.now()` in a test gets the same value. The
  ledger still orders correctly by `(created_at, id)` with UUID v7 ids, but tests mustn't expect `created_at`
  values to differ. The price code passes Python datetimes, so it's unaffected.
- **One test run at a time.** A second run, e.g. the editor's test runner next to a terminal, would drop the
  database under the first. If that ever bites: a database name per run, or not dropping an existing one.
- **Services are tested, not scripts with their own engine.** `vce-sync`'s `run()` builds its engine from the
  app settings and would bypass the test database, so the tests call `sync_coins` with the fixture's unit of
  work.
- **CI doesn't run them yet** (open decision 8).

## Tests

- **Domain:** `PortfolioHistory` for an empty ledger, a grant only, a buy mid-range, a sell to zero, a range
  that starts before the account existed, and a coin missing from a grid point (no price yet). `Wallet` for
  buys, sells and insufficient funds. `time_grid` (`tests/test_utils.py`) for alignment to whole steps, a start
  exactly on a step, and `now` as the last point. `ChartRange.grid` for clamping to the account's creation.
  `Portfolio` for the 24 h changes, including a coin with no price 24 h ago (`null`, not a shorter change).
- **Services:** the grant on sign-up for both password and GitHub accounts, watchlist add/remove/reorder
  idempotency, reorder with a different set (409), `sync_coins` upserting the catalogue and appending
  prices.
- **Routers:** 401 without a token, 422 on an unknown range, the response shapes.

## Open decisions

1. **Grant amount, and when it's given.** **Proposal:** 10,000 USD on account creation, in the same
   transaction as the user row.
2. **Ship buy/sell with Home, or after?** Without it, the Crypto section and chart have nothing to show.
   **Proposal:** a minimal market buy/sell service and endpoint in phase 3, with the UI as a separate task.
3. **Header change vs. Crypto section change.** Both now use the same prices (our own history), so the only
   remaining difference is a trade within the last 24 h. The header compares the portfolio's value then and
   now. The Crypto section applies the price change to today's amounts. **Proposal:** accept the difference,
   which is close to what Coinbase shows. Alternatively compute both the per-coin way, but then the header no
   longer matches the `24H` chart.
4. **Default watchlist for new users.** **Proposal:** Bitcoin and Ethereum, like Coinbase, added with the grant.
5. ~~`Float` → `Numeric` for `coin` prices.~~ **Settled by the one-table design:** the price columns leave
   `coin`, and `coin_price.price` is `Numeric(38, 18)` from the start. Balance × price is exact decimal
   arithmetic end to end.
6. **Price history retention.** **Proposal:** keep every sample for now, and downsample rows older than 7 days
   to hourly once the table gets big. Downsampling must never remove a coin's newest sample, because that is
   its current price. Touching only rows older than 7 days guarantees it while the sync is running.
7. **Sync job interval.** **Proposal:** 5 minutes, which matches the finest grid step (`1H`).
8. **CI test workflow.** Postponed to a later stage. Today CI only builds and pushes images, so neither the
   tests nor the pre-commit checks run on push. When added, the workflow runs a `postgres:15` service
   container on port 5433 and points `TEST_DATABASE_URL` at it. The fixtures stay the same.
