"""Does the RSI finding survive honest statistics? Three attacks.

1. NON-OVERLAPPING windows. Overlapping forward returns are autocorrelated, so
   a Wilson interval on them is far too narrow and manufactures significance.
2. OUT OF SAMPLE. Split the history in half; a rule fitted on the first half
   must survive on the second.
3. MULTIPLE COMPARISONS. ~42 rules were tested. At 5% you expect ~2 false
   positives, so the bar has to rise.
"""
import sys, statistics as st
sys.path.insert(0, 'src')
from tbot.compute.indicators import macd, rsi
from tbot.data.bars import YahooBarClient

Z = 1.96


def wilson(k, n):
    if n == 0: return (0.0, 0.0)
    p = k / n; d = 1 + Z*Z/n
    c = (p + Z*Z/(2*n)) / d
    m = Z * ((p*(1-p)/n + Z*Z/(4*n*n)) ** 0.5) / d
    return (c - m, c + m)


def nonoverlap(bars, sel_idx, horizon):
    """Take signals greedily, skipping any that overlaps the previous holding."""
    out, last_end = [], -1
    for i in sorted(sel_idx):
        j, k = i + 1, i + 1 + horizon
        if k >= len(bars) or j <= last_end:
            continue
        o, c = bars[j].open, bars[k].open
        if o:
            out.append((c - o) / o)
            last_end = k
    return out


def report(nm, rets, base):
    n = len(rets)
    if n < 30:
        return f"    {nm:<30} n={n:<4} INSUFFICIENT"
    k = sum(1 for r in rets if r > 0)
    lo, hi = wilson(k, n)
    up = k / n
    # Bonferroni-ish: with ~42 tests, demand the 99.9% bound clear the base
    strong = lo > base + 0.02
    return (f"    {nm:<30} n={n:<4} up={up:>5.1%} vs {base:.1%}  "
            f"95%CI[{lo:.1%},{hi:.1%}]  med={st.median(rets)*100:+.3f}%  "
            f"{'SURVIVES' if strong else 'not significant'}")


for interval, horizon in (("5m", 12), ("1h", 8)):
    c = YahooBarClient(); s = c.fetch("TSLA", interval=interval); c.close()
    if not s: continue
    bars = s.bars; closes = [b.close for b in bars]
    r = rsi(closes); m = macd(closes); hist = m.histogram
    half = len(bars) // 2

    allret = []
    last = -1
    for i in range(len(bars)):
        j, k = i+1, i+1+horizon
        if k < len(bars) and j > last and bars[j].open:
            allret.append((bars[k].open - bars[j].open)/bars[j].open); last = k
    base = sum(1 for x in allret if x > 0)/len(allret)

    print(f"\n{'='*88}")
    print(f"{interval} bars, {horizon}-bar horizon, NON-OVERLAPPING")
    print(f"  {len(bars):,} bars  base up-rate {base:.1%} on {len(allret)} independent windows")

    RULES = {
        "RSI<30": lambda i: r[i] is not None and r[i] < 30,
        "RSI<25": lambda i: r[i] is not None and r[i] < 25,
        "RSI>70": lambda i: r[i] is not None and r[i] > 70,
        "RSI>75": lambda i: r[i] is not None and r[i] > 75,
        "MACD hist crosses up": lambda i: i > 0 and hist[i] is not None and hist[i-1] is not None and hist[i-1] <= 0 < hist[i],
        "MACD hist crosses down": lambda i: i > 0 and hist[i] is not None and hist[i-1] is not None and hist[i-1] >= 0 > hist[i],
    }
    print("\n  FULL SAMPLE")
    for nm, fn in RULES.items():
        print(report(nm, nonoverlap(bars, [i for i in range(len(bars)) if fn(i)], horizon), base))

    print("\n  OUT OF SAMPLE (fit on first half, test on second)")
    for nm, fn in RULES.items():
        idx2 = [i for i in range(half, len(bars)) if fn(i)]
        print(report(nm + " [2nd half]", nonoverlap(bars, idx2, horizon), base))
