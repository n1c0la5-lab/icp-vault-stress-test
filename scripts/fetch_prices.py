"""Fetch ICPUSDT daily candles from Binance public market data.

Source: https://data-api.binance.vision/api/v3/klines (public, no API key).
Range is fixed (2021-05-11 .. 2026-12-11 inclusive) so the checksum is stable.

Usage (from the repository root):
    python3 -m scripts.fetch_prices                    # fetch, write CSV, verify checksum
    python3 -m scripts.fetch_prices --update-checksum  # (re)write data/icpusdt_1d.sha256

Gaps in the daily series are reported, never filled. Exit codes:
    0 = complete and checksum matches (or no checksum file yet)
    2 = gaps found
    3 = checksum mismatch
"""

import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import time
import urllib.parse
import urllib.request

API_URL = "https://data-api.binance.vision/api/v3/klines"
SYMBOL = "ICPUSDT"
INTERVAL = "1d"
FIRST_DAY = dt.date(2021, 5, 11)   # first ICPUSDT trading day on Binance
LAST_DAY = dt.date(2026, 12, 11)   # fixed, inclusive -> reproducible checksum
PAGE_LIMIT = 1000                  # maximum candles per request

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV_PATH = os.path.join(REPO_ROOT, "data", "icpusdt_1d.csv")
SHA_PATH = os.path.join(REPO_ROOT, "data", "icpusdt_1d.sha256")
CSV_HEADER = "date,open,high,low,close,volume"


def _ms(day):
    """Milliseconds since epoch for 00:00 UTC of a calendar day."""
    return int(dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc).timestamp() * 1000)


def fetch_klines(first_day=FIRST_DAY, last_day=LAST_DAY):
    """Download all daily candles in [first_day, last_day], paginating by open time."""
    start = _ms(first_day)
    end = _ms(last_day + dt.timedelta(days=1)) - 1
    rows = []
    while start <= end:
        query = urllib.parse.urlencode({
            "symbol": SYMBOL, "interval": INTERVAL,
            "startTime": start, "endTime": end, "limit": PAGE_LIMIT,
        })
        req = urllib.request.Request(f"{API_URL}?{query}", headers={"User-Agent": "icp-vault-study"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            page = json.loads(resp.read().decode())
        if not page:
            break
        rows.extend(page)
        start = page[-1][0] + 1
        time.sleep(0.2)
    return rows


def klines_to_rows(klines):
    """Convert raw klines to (date, open, high, low, close, volume); values kept as returned strings."""
    out = []
    for k in klines:
        day = dt.datetime.fromtimestamp(k[0] / 1000, tz=dt.timezone.utc).date()
        out.append((day.isoformat(), k[1], k[2], k[3], k[4], k[5]))
    return out


def find_gaps(dates):
    """Return a list of (missing_from, missing_to) date ranges in an ascending list of ISO dates.

    Also reports duplicates / disorder as a gap entry with missing_from > missing_to.
    """
    gaps = []
    parsed = [dt.date.fromisoformat(d) for d in dates]
    for prev, cur in zip(parsed, parsed[1:]):
        step = (cur - prev).days
        if step > 1:
            gaps.append((prev + dt.timedelta(days=1), cur - dt.timedelta(days=1)))
        elif step < 1:
            gaps.append((prev, cur))  # duplicate or out of order
    return gaps


def check_range(dates, first_day=FIRST_DAY, last_day=LAST_DAY):
    """Return a list of human-readable problems with coverage of the fixed range."""
    problems = []
    if not dates:
        return ["no data"]
    if dates[0] != first_day.isoformat():
        problems.append(f"first day is {dates[0]}, expected {first_day}")
    if dates[-1] != last_day.isoformat():
        problems.append(f"last day is {dates[-1]}, expected {last_day}")
    for a, b in find_gaps(dates):
        if a <= b:
            problems.append(f"missing days {a} .. {b} ({(b - a).days + 1} days)")
        else:
            problems.append(f"duplicate or out-of-order day around {a} / {b}")
    return problems


def render_csv(rows):
    lines = [CSV_HEADER] + [",".join(r) for r in rows]
    return ("\n".join(lines) + "\n").encode()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--update-checksum", action="store_true", help="write the checksum file from this fetch")
    args = ap.parse_args(argv)

    rows = klines_to_rows(fetch_klines())
    blob = render_csv(rows)
    os.makedirs(os.path.dirname(CSV_PATH), exist_ok=True)
    with open(CSV_PATH, "wb") as fh:
        fh.write(blob)
    digest = hashlib.sha256(blob).hexdigest()
    print(f"wrote {CSV_PATH}: {len(rows)} days, {rows[0][0] if rows else '-'} .. {rows[-1][0] if rows else '-'}")
    print(f"sha256 {digest}")

    problems = check_range([r[0] for r in rows])
    for p in problems:
        print(f"GAP/RANGE PROBLEM: {p}")

    if args.update_checksum:
        with open(SHA_PATH, "w") as fh:
            fh.write(f"{digest}  icpusdt_1d.csv\n")
        print(f"wrote {SHA_PATH}")
    elif os.path.exists(SHA_PATH):
        with open(SHA_PATH) as fh:
            expected = fh.read().split()[0]
        if expected != digest:
            print(f"CHECKSUM MISMATCH: expected {expected}")
            return 3
        print("checksum OK")
    else:
        print("no checksum file yet (run with --update-checksum)")

    if problems:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
