"""time_grid: the points the price series are read at."""

from datetime import UTC, datetime, timedelta, timezone
from itertools import pairwise

import pytest

from vce.utils import time_grid

NOW = datetime(2026, 11, 29, 10, 7, 30, tzinfo=UTC)


@pytest.mark.parametrize(
    "period, step, points, first, second_last",
    [
        # The design's run-through table: each chart range at now = 10:07:30 UTC
        (
            timedelta(hours=1),
            timedelta(minutes=5),
            13,
            datetime(2026, 11, 29, 9, 10),
            datetime(2026, 11, 29, 10, 5),
        ),
        (
            timedelta(days=1),
            timedelta(minutes=15),
            97,
            datetime(2026, 11, 28, 10, 15),
            datetime(2026, 11, 29, 10, 0),
        ),
        (
            timedelta(weeks=1),
            timedelta(hours=1),
            169,
            datetime(2026, 11, 22, 11, 0),
            datetime(2026, 11, 29, 10, 0),
        ),
        (
            timedelta(days=30),
            timedelta(hours=6),
            121,
            datetime(2026, 10, 30, 12, 0),
            datetime(2026, 11, 29, 6, 0),
        ),
        (timedelta(days=365), timedelta(days=1), 366, datetime(2025, 11, 30), datetime(2026, 11, 29)),
    ],
)
def test_grid_is_aligned_to_whole_steps_in_utc_and_ends_at_end(period, step, points, first, second_last):
    grid = time_grid(NOW - period, NOW, step)

    assert len(grid) == points
    assert grid[0] == first.replace(tzinfo=UTC)
    assert grid[-2:] == [second_last.replace(tzinfo=UTC), NOW]
    # Every gap is one step, except the last one, to end
    assert all(later - earlier == step for earlier, later in pairwise(grid[:-1]))


def test_a_start_exactly_on_a_step_is_the_first_point():
    start = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)

    assert time_grid(start, start + timedelta(minutes=12), timedelta(minutes=5)) == [
        start,
        start + timedelta(minutes=5),
        start + timedelta(minutes=10),
        start + timedelta(minutes=12),
    ]


def test_an_end_exactly_on_a_step_appears_once():
    start = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)
    end = start + timedelta(minutes=10)

    assert time_grid(start, end, timedelta(minutes=5)) == [start, start + timedelta(minutes=5), end]


def test_points_are_whole_steps_in_utc_whatever_the_time_zone_of_start():
    now_in_cet = NOW.astimezone(timezone(timedelta(hours=1)))

    grid = time_grid(now_in_cet - timedelta(days=2), now_in_cet, timedelta(days=1))

    assert grid[0] == datetime(2026, 11, 28, tzinfo=UTC)  # 00:00 UTC, not 00:00 in the start's time zone
