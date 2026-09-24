"""A permanent count of every configuration ever evaluated.

A backtest result that does not say how many configurations were tried before it
is uninterpretable, and the arithmetic showing why is not subtle. Bailey,
Borwein, Lopez de Prado and Zhu (*Notices of the AMS* 61(5), 2014) give the
expected **maximum** in-sample Sharpe obtainable from strategies whose true
Sharpe is exactly zero:

    N = 2 configurations   ->  expected best in-sample Sharpe  2.61
    N = 10                 ->  7.90
    N = 100                ->  12.70

Those are annualised figures over a ten-day window. Over two weeks you cannot
honestly evaluate even two variants: inverting the same expression for a noise
Sharpe of 1.0 gives N < 1.02. A number that looks like an edge at N = 10 is what
pure noise produces at N = 10.

The rule this enforces is theirs, quoted: *"a backtest which does not report the
number of trials N used to identify the selected configuration makes it
impossible to assess the risk of overfitting."* So N is counted here, in a file
that outlives the process, and it counts **abandoned** configurations too --
those are exactly the ones a selective memory drops, and dropping them is what
turns a search into a discovery.

The counter only ever grows. There is no reset, deliberately: a reset is
indistinguishable from having tried fewer things, which is the misreport this
module exists to prevent.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import math
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

__all__ = [
    "TrialRegistry",
    "deflated_sharpe",
    "expected_max_sharpe_from_noise",
    "minimum_backtest_length",
    "sharpe_estimate_variance",
]

log = logging.getLogger(__name__)

_EULER = 0.5772156649015329


def expected_max_sharpe_from_noise(n_trials: int, *,
                                   variance: float = 1.0) -> float:
    """Best in-sample Sharpe expected from ``n_trials`` worthless strategies.

    The benchmark an observed Sharpe has to beat before it means anything.
    Bailey et al.'s expression, using the expected maximum of N independent
    standard normals::

        E[max] ~ (1 - g) * z(1 - 1/N) + g * z(1 - 1/(N*e))

    with ``g`` the Euler-Mascheroni constant. Reproduces their published anchors:
    N=10 gives 1.57 in Sharpe units before annualisation, which is the figure
    they quote for strategies whose true Sharpe is zero.
    """
    if n_trials < 2:
        return 0.0
    from tbot.research.option_backtest import _normal_quantile

    a = _normal_quantile(1.0 - 1.0 / n_trials)
    b = _normal_quantile(1.0 - 1.0 / (n_trials * math.e))
    return math.sqrt(variance) * ((1.0 - _EULER) * a + _EULER * b)


def minimum_backtest_length(n_trials: int, target_sharpe: float = 1.0) -> float:
    """Years of data needed before a claimed Sharpe can be distinguished from noise.

    ``MinBTL ~ 2 * ln(N) / SR^2``. At a target Sharpe of 1.0, ten configurations
    need about 4.6 years and a hundred need 9.2. A two-week run supports well
    under one.
    """
    if n_trials < 2 or target_sharpe <= 0:
        return 0.0
    return 2.0 * math.log(n_trials) / (target_sharpe ** 2)


def sharpe_estimate_variance(observed: float, n_observations: int, *,
                             skew: float = 0.0, kurtosis: float = 3.0) -> float:
    """Sampling variance of one Sharpe estimate, the non-normal form.

    ``V[SR] = (1 - g3*SR + (g4-1)/4 * SR^2) / (n - 1)``, Lo (2002) with Mertens'
    higher moments. It is what a caller passes to
    :func:`expected_max_sharpe_from_noise` as the variance the maximum is taken
    over: Bailey et al. estimate that spread across the N trials themselves, and
    where the trials are not all in hand the sampling variance of a single
    estimate is the stand-in they name.

    It matters that this is *not* 1.0. A Sharpe measured per trade over thirty
    trades has a standard error near 0.2, so the benchmark the best of thirty
    configurations sets is around 0.45 per trade. Reading the variance as 1.0
    puts that benchmark at 2.1 per trade -- a figure no trade-by-trade record
    reaches -- so a gate built on it would refuse everything and would be
    measuring the units rather than the strategy.
    """
    if n_observations < 2:
        return 0.0
    return max(1e-12, (1.0 - skew * observed
                       + ((kurtosis - 1.0) / 4.0) * observed ** 2)
               ) / (n_observations - 1)


def deflated_sharpe(observed: float, n_trials: int, n_observations: int, *,
                    skew: float = 0.0, kurtosis: float = 3.0,
                    variance: float = 1.0) -> float:
    """Probability the observed Sharpe beats what the search alone would produce.

    Below 0.95 the result is not evidence of skill, whatever the raw number says.
    Non-normality is included because option returns are strongly right-skewed
    and fat-tailed -- assuming normality flatters exactly the payoff shape this
    account trades.

    ``variance`` is the spread of Sharpe estimates across trials, which is what
    the benchmark is a maximum over. It defaults to 1.0 -- the standardised
    reading, in which ``observed`` is already in units of that spread -- and a
    caller working in raw per-observation Sharpe passes
    :func:`sharpe_estimate_variance` instead, so that the observed figure and
    the benchmark it is compared against are in the same units.
    """
    if n_observations < 2 or n_trials < 1:
        return 0.0

    benchmark = expected_max_sharpe_from_noise(n_trials, variance=variance)
    denom = math.sqrt(max(1e-12,
                          1.0 - skew * observed
                          + ((kurtosis - 1.0) / 4.0) * observed ** 2))
    z = (observed - benchmark) * math.sqrt(n_observations - 1) / denom
    # Standard normal CDF from the quantile function's own approximation family.
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


@dataclass
class TrialRegistry:
    """Every configuration this project has ever evaluated, on disk.

    Writes atomically through a temporary file and a rename, because the whole
    value of this record is that it survives -- and a record of what was tried
    that a crash can truncate is worse than none, since a shortened list reads as
    a smaller search.
    """

    path: Path | None = None
    trials: dict[str, dict] = field(default_factory=dict)
    # True while the file at `path` exists and could not be read. `save` then
    # refuses to write, because the file holds history this process cannot see.
    load_failed: bool = field(default=False, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.path is not None:
            self.load()

    @property
    def n(self) -> int:
        """Distinct configurations ever evaluated. Only ever grows."""
        return len(self.trials)

    @staticmethod
    def _key(config: dict) -> str:
        return hashlib.sha256(
            json.dumps(config, sort_keys=True, default=str).encode()
        ).hexdigest()[:16]

    def record(self, config: dict, *, now: dt.datetime,
               outcome: str = "evaluated", key: str | None = None) -> str:
        """Register one configuration. Idempotent on ``key``, or on its content.

        ``outcome`` is free text and records abandonment as readily as adoption.
        A configuration tried and dropped still counts toward N: it is precisely
        the one a selective memory forgets.

        ``key`` is the caller's own natural key for the configuration, and it
        exists because hashing the whole dict counts a *schema* change as a
        search. Measured on the live registry, 2026-09-09: 45 rows for 42
        configurations, because adding ``signal`` and ``invert`` to what a lab
        book records about itself re-registered every book that already existed
        -- and those two fields only spelled out what those books were already
        doing. Nothing was tried, and every book's readiness bound widened for
        it. A caller that knows which of its parameters define the experiment
        passes that identity here; one that does not keeps the content hash,
        which is right for a sweep over a fixed schema.

        Rows written before their caller had a natural key keep their hash
        identity, so the three duplicated books in that live file stay counted.
        Collapsing them would be a reset by another name, and overstating the
        search is the direction this module errs in deliberately: it raises the
        bar rather than lowering it.
        """
        key = key or self._key(config)
        row = self.trials.get(key)
        if row is None:
            self.trials[key] = {
                "config": config, "first_seen": now.isoformat(),
                "times": 1, "outcome": outcome,
            }
        else:
            row["times"] += 1
            row["outcome"] = outcome
            row["last_seen"] = now.isoformat()
            # The key is the identity; the dict is the description of it. Under
            # a natural key the description can gain a field without the
            # configuration having changed, and a row still describing the old
            # schema would make the count auditable only against a release
            # nobody is running. `first_seen` is untouched: when it was first
            # tried is history and is not rewritten.
            row["config"] = config
        self.save()
        return key

    def verdict(self, observed_sharpe: float, n_observations: int) -> dict:
        """What the count does to a claimed result.

        ``observed_sharpe`` is per observation, the unit `deflated_sharpe`
        reads, so the benchmark is taken over `sharpe_estimate_variance` -- the
        same pairing `readiness` uses. At the default variance of 1.0 the bar
        for fifty configurations is 2.28 per observation, which no per-trade
        record reaches, and the verdict would be measuring the units.
        """
        variance = sharpe_estimate_variance(observed_sharpe, n_observations)
        bench = expected_max_sharpe_from_noise(self.n, variance=variance)
        return {
            "n_trials": self.n,
            "noise_benchmark_sharpe": round(bench, 3),
            "observed_sharpe": round(observed_sharpe, 3),
            "deflated_sharpe": round(
                deflated_sharpe(observed_sharpe, self.n, n_observations,
                                variance=variance), 4),
            "min_backtest_years": round(minimum_backtest_length(self.n), 2),
            "beats_noise": observed_sharpe > bench,
        }

    # ------------------------------------------------------------- durability
    def load(self) -> bool:
        if self.path is None or not self.path.exists():
            return False
        try:
            data = json.loads(self.path.read_text())
            # Valid JSON of the wrong shape is as unreadable as a torn file:
            # `[1,2,3]` loaded as N=3 and the next `record` raised out of app
            # startup, and `null` made `.n` itself raise.
            if not isinstance(data, dict) or not all(
                    isinstance(row, dict) for row in data.values()):
                raise ValueError(
                    f"expected an object of rows, found {type(data).__name__}")
        except (OSError, ValueError) as exc:
            # Never silently start a fresh count: an empty registry claims
            # nothing was ever tried, which is the exact misreport this exists
            # to prevent. And never write over the file either: the next
            # `record` would replace every row with the few this process added,
            # which is the same reset made permanent -- measured, 45 rows to 1
            # on the first start after a torn write. The file is left exactly
            # as found, and this error is logged on every start until a person
            # repairs or removes it.
            log.error("trial registry unreadable, N is understated and it "
                      "will not be written until %s is repaired: %s",
                      self.path, exc)
            self.load_failed = True
            return False
        self.trials = data
        self.load_failed = False
        return True

    def save(self) -> bool:
        if self.path is None:
            return False
        if self.load_failed:
            log.error("refusing to overwrite the unreadable trial registry %s; "
                      "this process's %d configurations are held in memory only",
                      self.path, self.n)
            return False
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), suffix=".tmp")
            with os.fdopen(fd, "w") as fh:
                json.dump(self.trials, fh, indent=1, default=str)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
            return True
        except OSError as exc:
            log.error("could not persist the trial registry: %s", exc)
            return False
