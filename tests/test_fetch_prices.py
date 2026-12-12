import datetime as dt
import unittest

from scripts.fetch_prices import check_range, find_gaps


def day_range(a, b):
    out, d = [], a
    while d <= b:
        out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


class GapDetectionTest(unittest.TestCase):
    def setUp(self):
        self.first = dt.date(2021, 5, 11)
        self.last = dt.date(2021, 8, 31)
        self.dates = day_range(self.first, self.last)

    def test_complete_series_has_no_gaps(self):
        self.assertEqual(find_gaps(self.dates), [])
        self.assertEqual(check_range(self.dates, self.first, self.last), [])

    def test_inserted_gap_is_reported(self):
        broken = [d for d in self.dates if d not in ("2021-06-10", "2021-06-11")]
        self.assertEqual(find_gaps(broken), [(dt.date(2021, 6, 10), dt.date(2021, 6, 11))])
        problems = check_range(broken, self.first, self.last)
        self.assertEqual(len(problems), 1)
        self.assertIn("2021-06-10", problems[0])

    def test_duplicate_day_is_reported(self):
        broken = self.dates[:10] + [self.dates[9]] + self.dates[10:]
        self.assertTrue(find_gaps(broken))

    def test_truncated_range_is_reported(self):
        self.assertTrue(check_range(self.dates[:-1], self.first, self.last))


if __name__ == "__main__":
    unittest.main()
