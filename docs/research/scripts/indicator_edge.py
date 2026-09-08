"""Does RSI/MACD actually predict TSLA returns? Measured, not assumed.

Rules obeyed:
 - signal on a bar's close, return measured from the NEXT bar's open onward
 - no same-bar fills
 - report sample size; refuse to conclude below 30
 - report the unconditional base rate alongside, or the number is meaningless
"""
import sys, statistics as st
sys.path.insert(0, 'src')
from tbot.compute.indicators import macd, rsi
from tbot.data.bars import YahooBarClient


def forward_returns(bars, horizon):
    """Return from next bar's open to the open `horizon` bars later."""
    out = []
    for i in range(len(bars)):
        j, k = i + 1, i + 1 + horizon
        if k >= len(bars):
            out.append(None)
        else:
            o, c = bars[j].open, bars[k].open
            out.append((c - o) / o if o else None)
    return out


def summarise(name, rets, base, n_total):
    rets = [r for r in rets if r is not None]
    n = len(rets)
    if n < 30:
        return f"  {name:<34} n={n:<5} INSUFFICIENT (floor is 30)"
    up = sum(1 for r in rets if r > 0) / n
    med = st.median(rets) * 100
    mean = st.mean(rets) * 100
    edge = up - base
    # Wilson 95% interval on the up-rate
    z = 1.96
    d = 1 + z*z/n
    c = (up + z*z/(2*n)) / d
    m = z * ((up*(1-up)/n + z*z/(4*n*n)) ** 0.5) / d
    verdict = "EDGE" if (c - m) > base else ("none" if (c + m) > base else "INVERSE")
    return (f"  {name:<34} n={n:<5} up={up:>5.1%} (base {base:.1%}, {edge:+.1%})  "
            f"med={med:+.3f}%  95%CI[{c-m:.1%},{c+m:.1%}]  {verdict}")


for interval, horizons in (("5m", (3, 6, 12)), ("1h", (1, 4, 8))):
    c = YahooBarClient()
    s = c.fetch("TSLA", interval=interval)
    c.close()
    if not s or len(s.bars) < 200:
        print(f"\n{interval}: insufficient bars"); continue
    bars = s.bars
    closes = [b.close for b in bars]
    r = rsi(closes)
    m = macd(closes)
    print(f"\n{'='*96}")
    print(f"{interval} bars: {len(bars):,}  {bars[0].ts:%Y-%m-%d} to {bars[-1].ts:%Y-%m-%d}")
    for h in horizons:
        fwd = forward_returns(bars, h)
        allr = [x for x in fwd if x is not None]
        base = sum(1 for x in allr if x > 0) / len(allr)
        label = f"{h} bars ahead"
        print(f"\n  --- forward {label} (unconditional up-rate {base:.1%}, n={len(allr):,}) ---")
        # RSI oversold / overbought
        for thresh, op, nm in ((30, "<", "RSI<30 (oversold)"), (25, "<", "RSI<25"),
                               (70, ">", "RSI>70 (overbought)"), (75, ">", "RSI>75")):
            sel = [fwd[i] for i in range(len(bars))
                   if r[i] is not None and ((r[i] < thresh) if op == "<" else (r[i] > thresh))]
            print(summarise(nm, sel, base, len(allr)))
        # MACD histogram cross
        hist = m.histogram
        cross_up = [fwd[i] for i in range(1, len(bars))
                    if hist[i] is not None and hist[i-1] is not None
                    and hist[i-1] <= 0 < hist[i]]
        cross_dn = [fwd[i] for i in range(1, len(bars))
                    if hist[i] is not None and hist[i-1] is not None
                    and hist[i-1] >= 0 > hist[i]]
        print(summarise("MACD histogram crosses up", cross_up, base, len(allr)))
        print(summarise("MACD histogram crosses down", cross_dn, base, len(allr)))
        # Combined: oversold AND macd rising
        combo = [fwd[i] for i in range(1, len(bars))
                 if r[i] is not None and r[i] < 30
                 and hist[i] is not None and hist[i-1] is not None and hist[i] > hist[i-1]]
        print(summarise("RSI<30 AND MACD rising", combo, base, len(allr)))
