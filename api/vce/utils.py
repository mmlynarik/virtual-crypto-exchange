import hashlib
import hmac
import logging
import secrets
import unicodedata
from datetime import UTC, datetime, timedelta

# Same scrypt parameters as the web app's hasher (web/src/lib/auth/passwordHasher.ts)
SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_KEY_LENGTH = 64

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def get_logger(name: str, level: int | None = None):
    logger = logging.getLogger(name)

    if level is None:
        level = 20

    logger.setLevel(level)

    return logger


def generate_salt() -> str:
    return secrets.token_hex(16)


def hash_password(password: str, salt: str) -> str:
    return hashlib.scrypt(
        unicodedata.normalize("NFC", password).encode(),
        salt=salt.encode(),
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_KEY_LENGTH,
    ).hex()


def verify_password(password: str, hashed_password: str, salt: str) -> bool:
    return hmac.compare_digest(hash_password(password, salt), hashed_password)


def time_grid(start: datetime, end: datetime, step: timedelta) -> list[datetime]:
    """The whole multiples of step, counted from the Unix epoch (so aligned in UTC), from start up to but not
    including end; then end itself. Aligned points don't move between two calls a minute apart, and end (now)
    is always the last point."""
    steps, rest = divmod(start - EPOCH, step)
    t = EPOCH + (steps if not rest else steps + 1) * step
    grid = []
    while t < end:
        grid.append(t)
        t += step
    return grid + [end]
