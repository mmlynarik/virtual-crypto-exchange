class WatchlistOrderMismatch(Exception):
    """A reorder didn't list exactly the watched coins: one is missing, extra or repeated."""
