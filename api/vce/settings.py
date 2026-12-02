import os

BACKEND_DB_HOST = os.getenv("BACKEND_DB_HOST")
BACKEND_DB_NAME = os.getenv("BACKEND_DB_NAME")
BACKEND_DB_USER = os.getenv("BACKEND_DB_USER")
BACKEND_DB_PASSWORD = os.getenv("BACKEND_DB_PASSWORD")
BACKEND_DB_URL = (
    f"postgresql+asyncpg://{BACKEND_DB_USER}:{BACKEND_DB_PASSWORD}@{BACKEND_DB_HOST}/{BACKEND_DB_NAME}"
)
VS_CURRENCY = os.getenv("VS_CURRENCY", "usd")

JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "")
JWT_ALGORITHM = "HS256"
JWT_AUDIENCE = "vce"
JWT_ACCESS_TOKEN_EXPIRY_SECONDS = 5 * 60
JWT_REFRESH_TOKEN_EXPIRY_SECONDS = 24 * 60 * 60
JWT_GITHUB_PENDING_LINK_TOKEN_EXPIRY_SECONDS = 10 * 60

EMAIL_MAX_LENGTH = 256
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128

COIN_API_URL = "https://api.coingecko.com/api/v3"
# Optional CoinGecko Demo plan key. Unset (or empty) means the keyless public API
COIN_API_KEY = os.getenv("COIN_API_KEY") or None
# Pause between two runs of the sync process, measured from the end of a run
COIN_SYNC_INTERVAL_SECONDS = int(os.getenv("COIN_SYNC_INTERVAL_SECONDS", "60"))
# Coin prices and amounts: Numeric(38, 18) fits 18 decimals (ETH's) and prices like 0.00001
COIN_PRECISION = 38
COIN_DECIMALS = 18

GITHUB_CLIENT_ID = os.getenv("GITHUB_CLIENT_ID")
GITHUB_CLIENT_SECRET = os.getenv("GITHUB_CLIENT_SECRET")
GITHUB_API_URL = "https://api.github.com"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
