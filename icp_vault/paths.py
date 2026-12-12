"""Price paths."""

import csv
import os

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CSV = os.path.join(REPO_ROOT, "data", "icpusdt_1d.csv")


def load_closes(path=DEFAULT_CSV):
    """Return (dates, closes) from the CSV written by scripts/fetch_prices.py."""
    dates, closes = [], []
    with open(path, newline="") as fh:
        for row in csv.DictReader(fh):
            dates.append(row["date"])
            closes.append(float(row["close"]))
    return dates, closes


def crash_path(start=10.0, drop=0.70, crash_days=30, flat_days=335):
    """Synthetic path: geometric fall by `drop` over `crash_days`, then flat.

    Length is 1 + crash_days + flat_days (day 0 is the start price).
    """
    end = start * (1.0 - drop)
    ratio = end / start
    path = [start * ratio ** (i / crash_days) for i in range(crash_days + 1)]
    path += [end] * flat_days
    return path
