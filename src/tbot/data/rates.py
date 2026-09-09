"""The risk-free rate, from the Treasury rather than from a constant.

Every pricing call in this system defaults to ``r = 0.04``. That was a
reasonable placeholder and it is not a measurement. Measured 2026-09-03 the
actual curve was 3.83% at one month and 3.89% at three, so the constant was
about 12 basis points high at the tenors this bot actually trades — small for a
two-week option, and wrong in a way that never corrects itself and quietly
biases every theoretical value in the same direction.

``home.treasury.gov/robots.txt`` is ``User-agent: *`` / ``Allow: /``, verified
2026-09-04. No key, no terms question, and it is the primary source rather than
a vendor's copy of it.

The rate is matched to the option's own tenor. A zero-day contract and a
forty-five-day contract do not discount at the same rate, and the front of the
curve is where the difference between tenors is largest.
"""

from __future__ import annotations

import csv
import datetime as dt
import io

import httpx

from tbot.compute.timeto import market_date

__all__ = ["DEFAULT_RATE", "TreasuryRates"]

DEFAULT_RATE = 0.04
"""Used only when the curve cannot be fetched. Stated, not silent."""

_URL = ("https://home.treasury.gov/resource-center/data-chart-center/"
        "interest-rates/daily-treasury-rates.csv/{year}/all")

# Column heading to tenor in years, as the Treasury names them.
_TENORS: dict[str, float] = {
    "1 Mo": 1 / 12, "1.5 Month": 1.5 / 12, "2 Mo": 2 / 12, "3 Mo": 0.25,
    "4 Mo": 4 / 12, "6 Mo": 0.5, "1 Yr": 1.0, "2 Yr": 2.0, "3 Yr": 3.0,
    "5 Yr": 5.0, "7 Yr": 7.0, "10 Yr": 10.0, "20 Yr": 20.0, "30 Yr": 30.0,
}


class TreasuryRates:
    """The daily par yield curve, cached for the session.

    A failure returns the default rate rather than raising. A missing rate is
    not a reason to stop pricing, and the fallback is a documented constant
    rather than a zero — a zero rate would silently overprice every call.
    """

    def __init__(self, *, timeout_s: float = 25.0,
                 client: httpx.Client | None = None):
        self._client = client or httpx.Client(
            timeout=timeout_s, follow_redirects=True,
            headers={"User-Agent": "TSLA-PaperBot/0.1 (contact: aiteam@wybe.ai)"})
        self._curve: dict[float, float] = {}
        self._as_of: dt.date | None = None

    def close(self) -> None:
        self._client.close()

    @property
    def as_of(self) -> dt.date | None:
        return self._as_of

    @property
    def loaded(self) -> bool:
        return bool(self._curve)

    def refresh(self, *, year: int | None = None) -> bool:
        """Fetch the most recent curve. Returns whether it succeeded.

        The year is the **market's**, not the host's. ``dt.date.today()`` reads
        the process's local clock, and this bot's container sets no TZ, so it
        runs UTC: at 21:00 Eastern on 31 December the UTC date is already
        1 January and the request goes to a year the Treasury has not published
        yet. That file has no rows, ``refresh`` returns False, and every option
        reprices at the 4.00% default for the rest of the evening -- 19bp high
        against the 3.81% one-month rate measured 2026-09-08 -- while the real
        curve sits in the previous year's file.
        """
        y = year or market_date(dt.datetime.now(dt.UTC)).year
        try:
            resp = self._client.get(
                _URL.format(year=y),
                params={"type": "daily_treasury_yield_curve",
                        "field_tdr_date_value": str(y), "_format": "csv"})
            if resp.status_code != 200:
                return False
            rows = list(csv.DictReader(io.StringIO(resp.text)))
        except (httpx.HTTPError, csv.Error, UnicodeDecodeError):
            return False
        if not rows:
            return False
        # The file is newest-first; the first row with any usable rate wins.
        for row in rows:
            curve = {}
            for label, years in _TENORS.items():
                raw = (row.get(label) or "").strip()
                if not raw:
                    continue
                try:
                    curve[years] = float(raw) / 100.0
                except ValueError:
                    continue
            if curve:
                self._curve = curve
                try:
                    self._as_of = dt.datetime.strptime(
                        row["Date"], "%m/%d/%Y").date()
                except (KeyError, ValueError):
                    self._as_of = None
                return True
        return False

    def rate_for(self, years: float) -> float:
        """The rate at the option's own tenor, or the default if none loaded.

        Nearest tenor rather than interpolated. The curve's own points are
        already coarse at the front — one month, then two — and interpolating
        between them would imply a precision the published data does not carry.
        """
        if not self._curve:
            return DEFAULT_RATE
        t = max(years, 0.0)
        nearest = min(self._curve, key=lambda k: abs(k - t))
        return self._curve[nearest]

    def describe(self) -> str:
        if not self._curve:
            return f"no curve loaded; using the {DEFAULT_RATE:.2%} default"
        front = self.rate_for(1 / 12)
        return (f"Treasury curve {self._as_of or 'unknown date'}: "
                f"{front:.2%} at one month, {self.rate_for(1.0):.2%} at one year")
