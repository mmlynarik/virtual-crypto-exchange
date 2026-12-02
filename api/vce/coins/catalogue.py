"""The coins the exchange lists, by CoinGecko id. The sync process keeps the coin table in line with this list.
Changing it is a reviewed commit and a deploy, never an endpoint.

No stablecoins: cash is USD, so a coin pegged to 1 USD adds nothing to a virtual exchange. Only remove a coin
nobody holds: its row stays (holdings and the ledger reference it), but its price stops updating.
"""

CATALOGUE_COIN_IDS = (
    "bitcoin",
    "ethereum",
    "ripple",
    "binancecoin",
    "solana",
    "dogecoin",
    "cardano",
    "tron",
    "chainlink",
    "avalanche-2",
    "stellar",
    "sui",
    "bitcoin-cash",
    "hedera-hashgraph",
    "litecoin",
    "polkadot",
    "shiba-inu",
    "uniswap",
    "near",
    "aave",
)
