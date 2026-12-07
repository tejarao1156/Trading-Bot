"""A copy of R-D's PURE functions, the reference the rule core is measured against (G-A, 6 Dec 2026).

Source: RD/scripts/rd_lib.py (R-D's research folder) (sha256 e512bc8454adc86b116bb95212404256cd19203355dd6028ec09c6264a28d532),
with the pre-registration RD/PREREG.md (sha256 bef3859b4fcd4c7cfcd3fb3bff2ccc15ca9ea5a3c79b9b712696aefcf696320b).

What is copied unchanged in substance: ``ema``, ``macd_hist``, ``rsi_wilder``, ``tf_bars`` (R-D's, over the session arrays),
the body of ``fixed_trades`` for the timeframes (1, 5, 15) without the exit engine, and the D5a part of ``labels``.
What is NOT copied, because it reads the live folder or the sealed tape: ``load_webull`` (replaced by ``load_sessions``,
which builds the same arrays from the fixture CSV), ``load_tape``, ``earnings_flags``, ``Exits`` and every import of
``engine.py`` or ``proxy.py``. The point-in-time functions and ``d5a_f2d`` are NEW code written for G-A; they are marked.

``src`` must never import this file (``test_the_reference_code_was_imported_by_src``). It has no absolute path, no live
read and no network. It reads only the fixture files that sit beside it.
"""
from __future__ import annotations

import csv
import datetime as dt
import gzip
import json
from pathlib import Path

import numpy as np

WARMUP = 180
THR = 0.0015
FIRST = 590          # 09:50 as minutes after midnight
SLOTS = 390
HERE = Path(__file__).resolve().parent
FIXTURE = HERE.parent


# ---------------- R-D's indicators (rd_lib.py, copied) ----------------
def ema(x, n):
    out = np.full(len(x), np.nan)
    if len(x) < n:
        return out
    k = 2.0 / (n + 1.0)
    prev = float(np.mean(x[:n]))
    out[n - 1] = prev
    for i in range(n, len(x)):
        prev = x[i] * k + prev * (1.0 - k)
        out[i] = prev
    return out


def macd_hist(c):
    line = ema(c, 12) - ema(c, 26)
    ok = np.flatnonzero(~np.isnan(line))
    sig = np.full(len(c), np.nan)
    if len(ok) >= 9:
        sig[ok] = ema(line[ok], 9)
    h = line - sig
    h[:WARMUP] = np.nan
    return h


def rsi_wilder(c, n=14):
    out = np.full(len(c), np.nan)
    if len(c) <= n:
        return out
    ch = np.diff(c)
    g = np.maximum(ch, 0.0)
    l = np.maximum(-ch, 0.0)  # noqa: E741
    ag, al = g[:n].mean(), l[:n].mean()
    for i in range(n, len(c)):
        if i > n:
            ag = (ag * (n - 1) + g[i - 1]) / n
            al = (al * (n - 1) + l[i - 1]) / n
        out[i] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    out[:WARMUP] = np.nan
    return out


# ---------------- the session arrays (a re-expression of load_webull's array half) ----------------
def read_rows():
    """The fixture rows: (bar_ts, o, h, l, c, v, final_at) as strings, oldest first."""
    with gzip.open(FIXTURE / "bars_webull_1m.csv.gz", "rt", newline="") as fh:
        rd = csv.reader(fh)
        next(rd)
        return [tuple(r) for r in rd]


def read_sessions():
    return json.loads((FIXTURE / "sessions.json").read_text())


def _epoch(text):
    return dt.datetime.fromisoformat(text).timestamp()


def load_sessions(rows=None, sessions=None):
    """R-D's S dict from the fixture. ``F`` holds each bar's final_at (epoch seconds, NaN where there is no bar).

    ``O/H/L/C/V`` are flat-filled exactly as R-D's ``load_webull`` does (a missing minute takes the previous close,
    volume 0); ``raw_*`` keep the unfilled bars. ``usable``: the 09:30 bar is there and at most 10 minutes are missing.
    """
    rows = read_rows() if rows is None else rows
    sessions = read_sessions() if sessions is None else sessions
    days = sorted(sessions)
    n = len(days)
    idx = {d: i for i, d in enumerate(days)}
    cm = np.array([int(sessions[d][1][11:13]) * 60 + int(sessions[d][1][14:16]) for d in days])
    RO = np.full((n, SLOTS), np.nan)
    RH, RL, RC, F = RO.copy(), RO.copy(), RO.copy(), RO.copy()
    RV = np.zeros((n, SLOTS))
    for ts, o, h, l, c, v, fin in rows:  # noqa: E741
        i = idx[ts[:10]]
        m = int(ts[11:13]) * 60 + int(ts[14:16]) - 570
        RO[i, m], RH[i, m], RL[i, m], RC[i, m], RV[i, m] = float(o), float(h), float(l), float(c), float(v)
        F[i, m] = _epoch(fin)
    S = dict(days=days, dates=np.array([int(d.replace("-", "")) for d in days]), close_min=cm,
             RO=RO, RH=RH, RL=RL, RC=RC, RV=RV, F=F)
    _fill(S)
    return S


def _fill(S, upto=None):
    """Flat-fill every session of S from its raw arrays and set ``usable`` (R-D's rule)."""
    n = len(S["dates"])
    O, H, L, C, V = (S[k].copy() for k in ("RO", "RH", "RL", "RC", "RV"))  # noqa: E741
    miss = np.zeros(n, int)
    has0930 = ~np.isnan(C[:, 0])
    for i in range(n):
        k = S["close_min"][i] - 570 if upto is None or i != n - 1 else upto
        if has0930[i]:
            for s in range(1, k):
                if np.isnan(C[i, s]):
                    miss[i] += 1
                    O[i, s] = H[i, s] = L[i, s] = C[i, s] = C[i, s - 1]
        else:
            miss[i] = k
    S.update(O=O, H=H, L=L, C=C, V=V, miss=miss, has0930=has0930, usable=has0930 & (miss <= 10))


# ---------------- R-D's timeframe bars (rd_lib.tf_bars, copied) ----------------
def tf_bars(S, k):
    """Continuous TF bars over usable sessions. Returns arrays and an offset map session -> first bar index."""
    sess, j_, o, h, l, c = [], [], [], [], [], []  # noqa: E741
    for i in range(len(S["dates"])):
        if not S["usable"][i]:
            continue
        nb = (S["close_min"][i] - 570) // k
        O = S["O"][i]; Hh = S["H"][i]; Ll = S["L"][i]; Cc = S["C"][i]  # noqa: E702, E741
        for j in range(nb):
            a, b = j * k, (j + 1) * k
            sess.append(i); j_.append(j); o.append(O[a]); h.append(Hh[a:b].max()); l.append(Ll[a:b].min())  # noqa: E702
            c.append(Cc[b - 1])
    sess = np.array(sess); j_ = np.array(j_)  # noqa: E702
    o, h, l, c = (np.array(x, float) for x in (o, h, l, c))  # noqa: E741
    off = {}
    for idx in range(len(sess)):
        if sess[idx] not in off:
            off[sess[idx]] = idx
    return dict(sess=sess, j=j_, o=o, h=h, l=l, c=c, off=off)


def tf_hist_rsi(B):
    """rd_lib.tf_indicators without the spread threshold (the rule does not use it)."""
    return dict(hist=macd_hist(B["c"]), rsi=rsi_wilder(B["c"]))


# ---------------- R-D's F4 / F2 body (rd_lib.fixed_trades, copied; the exit engine removed) ----------------
def session_ok(S, tfdata, i, ks, nsl):
    """call_ok / put_ok per timeframe for session i over ``nsl`` minute slots. None if a timeframe has no bars."""
    O = S["O"][i]; Hh = S["H"][i]; Ll = S["L"][i]; Cc = S["C"][i]; V = S["V"][i]  # noqa: E702, E741
    open0 = O[0]
    typ = (Hh[:nsl] + Ll[:nsl] + Cc[:nsl]) / 3.0
    cv = np.cumsum(V[:nsl]); cpv = np.cumsum(typ * V[:nsl])  # noqa: E702
    with np.errstate(invalid="ignore", divide="ignore"):
        vw = np.where(cv > 0, cpv / cv, np.nan)
    ok = {}
    for k in ks:
        B, I = tfdata[k]  # noqa: E741
        if i not in B["off"]:
            return None
        base = B["off"][i]; nb = nsl // k  # noqa: E702
        cl = B["c"][base:base + nb]; hi = I["hist"][base:base + nb]; rs = I["rsi"][base:base + nb]  # noqa: E702
        vk = vw[(np.arange(nb) + 1) * k - 1]
        with np.errstate(invalid="ignore"):
            c_ok = (cl > open0) & (cl > vk) & (hi > 0) & (rs > 50)
            p_ok = (cl < open0) & (cl < vk) & (hi < 0) & (rs < 50)
        ok[k] = (c_ok, p_ok)
    return ok


def fire_at(S, ok, i, t_end, ks):
    """The side (1, -1) if the rule fires at minute ``t_end`` of session i, else 0 (R-D's inner loop for one t)."""
    e = t_end - 570
    open0 = S["O"][i][0]
    r0 = S["C"][i][e - 1] / open0 - 1.0
    if not abs(r0) >= THR - 1e-12:
        return 0
    side = 1 if r0 > 0 else -1
    for k in ks:
        m = e // k - 1
        if m < 0:
            return 0
        arr = ok[k][0] if side > 0 else ok[k][1]
        if not arr[m]:
            return 0
    return side


def hindsight_fires(S, ks=(1, 5, 15)):
    """R-D's own scan (hindsight: whole-day usable flag, the whole series since the first session).

    Returns {date: (t_end, side)} for the first firing t of each usable session, BEFORE any day filter.
    """
    tfdata = {}
    for k in ks:
        B = tf_bars(S, k)
        tfdata[k] = (B, tf_hist_rsi(B))
    out = {}
    for i in range(len(S["dates"])):
        if not S["usable"][i]:
            continue
        cm = S["close_min"][i]
        ok = session_ok(S, tfdata, i, ks, cm - 570)
        if ok is None:
            continue
        for t_end in range(FIRST, cm - 30):
            side = fire_at(S, ok, i, t_end, ks)
            if side:
                out[int(S["dates"][i])] = (t_end, side)
                break
    return out


# ---------------- D5a (rd_lib.labels, the D5a part, copied) ----------------
def r20_of(S):
    """r20 per session (NaN for an unusable one)."""
    n = len(S["dates"])
    r20 = np.full(n, np.nan)
    for i in range(n):
        if not S["usable"][i]:
            continue
        h20 = np.nanmax(S["H"][i, :20]); l20 = np.nanmin(S["L"][i, :20])  # noqa: E702
        r20[i] = (h20 - l20) / S["O"][i, 0]
    return r20


def d5a_exact(S, r20=None):
    """R-D's D5a: needs all 20 immediately preceding sessions usable. Label per session (None if unknown)."""
    r20 = r20_of(S) if r20 is None else r20
    us = S["usable"]
    out = [None] * len(us)
    for i in range(len(us)):
        if not us[i]:
            continue
        if i >= 20 and us[i - 20:i].all():
            med = np.median(r20[i - 20:i])
            if med > 0:
                v = r20[i] / med
                out[i] = "wide" if v > 1.3 else ("narrow" if v < 0.7 else "normal")
    return out


# ---------------- NEW for G-A: F2-d, and the point-in-time replay ----------------
def r20_first20_present(S):
    """r20 per session from the RAW bars, NaN unless all of 09:30-09:49 are present (F2-d's prior set: whatever the rest of the day holds)."""
    n = len(S["dates"])
    r20 = np.full(n, np.nan)
    for i in range(n):
        if np.isnan(S["RC"][i, :20]).any():
            continue
        r20[i] = (np.max(S["RH"][i, :20]) - np.min(S["RL"][i, :20])) / S["RO"][i, 0]
    return r20


def d5a_f2d(S, r20=None):
    """F2-d (the operator's Q1 answer, "Skip days with holes"): the median r20 over the 20 most recent prior sessions whose 09:30-09:49
    minutes are ALL present (whatever the rest of their day holds). Today's own first 20 minutes must be present too.
    Unknown if fewer than 20 such sessions precede. NOT the usable rule (that one picks the indicator series)."""
    r20 = r20_first20_present(S) if r20 is None else r20
    out = [None] * len(r20)
    for i in range(len(r20)):
        if np.isnan(r20[i]):
            continue
        prior = [j for j in range(i) if not np.isnan(r20[j])][-20:]
        if len(prior) < 20:
            continue
        med = np.median(r20[prior])
        if med > 0:
            v = r20[i] / med
            out[i] = "wide" if v > 1.3 else ("narrow" if v < 0.7 else "normal")
    return out


def _masked_world(S, i, e, D):
    """The world as the bot saw it at time D (epoch seconds) while deciding at slot ``e`` of session i.

    Bars with final_at > D are missing. A session before i keeps its whole day and is re-derived only when it has a bar that was
    final after D; session i is cut to its first ``e`` slots and judged "so far". Returns a new S for sessions 0..i.
    """
    W = dict(days=S["days"][:i + 1], dates=S["dates"][:i + 1], close_min=S["close_min"][:i + 1])
    for k in ("RO", "RH", "RL", "RC", "RV", "F", "O", "H", "L", "C", "V", "miss", "has0930", "usable"):
        W[k] = S[k][:i + 1].copy()
    redo = [j for j in range(i) if np.nanmax(S["F"][j]) > D] if np.isfinite(S["F"][:i]).any() else []
    redo.append(i)
    for j in redo:
        late = W["F"][j] > D
        for k in ("RO", "RH", "RL", "RC"):
            W[k][j][late] = np.nan
        W["RV"][j][late] = 0.0
        if j == i:
            W["RO"][j, e:] = W["RH"][j, e:] = W["RL"][j, e:] = W["RC"][j, e:] = np.nan
            W["RV"][j, e:] = 0.0
        k_slots = e if j == i else W["close_min"][j] - 570
        O, H, L, C = (W[k][j].copy() for k in ("RO", "RH", "RL", "RC"))  # noqa: E741
        miss = 0
        has = not np.isnan(C[0])
        if has:
            for s in range(1, k_slots):
                if np.isnan(C[s]):
                    miss += 1
                    O[s] = H[s] = L[s] = C[s] = C[s - 1]
        else:
            miss = k_slots
        W["O"][j], W["H"][j], W["L"][j], W["C"][j], W["V"][j] = O, H, L, C, W["RV"][j]
        W["miss"][j] = miss
        W["has0930"][j] = has
        W["usable"][j] = has and miss <= 10
    return W


def pit_fire(S, i, t_end, D, ks=(1, 5, 15), world=None):
    """Whether R-D's rule (before the day filters) fires at minute ``t_end`` of session i with only bars final by D.

    The world is built from the bars final at D, today judged so far. The bot's own stale limit is not applied here.
    """
    e = t_end - 570
    W = _masked_world(S, i, e, D) if world is None else world
    if not W["usable"][i]:
        return 0
    tfdata = {}
    for k in ks:
        B = tf_bars(W, k)
        tfdata[k] = (B, tf_hist_rsi(B))
    ok = session_ok(W, tfdata, i, ks, e)
    if ok is None:
        return 0
    return fire_at(W, ok, i, t_end, ks)


def reference_fires_point_in_time(S, d2="middle", d5a="f2d", stale_s=120.0, ks=(1, 5, 15), days=None):
    """The reference rule run point in time on the recorded days. D2 is INJECTED (the sealed year is not read).

    For each session, for each t from 09:50 up to the cut: the decision time D is the final_at of the 1-minute bar that
    ends at t (no bar, no decision). It acts only if D - t_end <= ``stale_s`` (the bot's stale limit). The day filters:
    D2 injected (``"low"`` fails, anything else passes, ``None`` fails); D5a by ``d5a`` in {"f2d", "exact"}, evaluated
    point in time on the same masked world (bars final at D) for today and the prior sessions.

    Returns {date: (t_end, side)}: the first firing t of each session.
    """
    if d2 in (None, "low"):
        return {}
    out = {}
    for i in range(len(S["dates"])):
        date = int(S["dates"][i])
        if days is not None and date not in days:
            continue
        cm = S["close_min"][i]
        for t_end in range(FIRST, cm - 30):
            e = t_end - 570
            d_time = S["F"][i, e - 1]
            if np.isnan(d_time) or d_time - _slot_epoch(S, i, t_end) > stale_s:
                continue
            if np.any(S["F"][i, e:] <= d_time):
                continue            # a later bar was already final: t is not the newest bar, the bot decides on that one
            if np.isnan(S["F"][i, 0]) or S["F"][i, 0] > d_time:
                continue
            if not abs(S["RC"][i, e - 1] / S["RO"][i, 0] - 1.0) >= THR - 1e-12:
                continue            # the cheap gate first: A's side (bar e-1 and the open are final by d_time)
            W = _masked_world(S, i, e, d_time)
            if not W["usable"][i]:
                continue
            lab = _d5a_at(W, i, d5a)
            if lab in (None, "narrow"):
                continue
            side = pit_fire(S, i, t_end, d_time, ks, world=W)
            if side:
                out[date] = (t_end, side)
                break
    return out


def _slot_epoch(S, i, t_end):
    """Epoch seconds of the end of the minute ``t_end`` of session i (a 60 s slot on the session's own clock)."""
    open_dt = dt.datetime.fromisoformat(read_sessions_cached()[S["days"][i]][0])
    return open_dt.timestamp() + (t_end - 570) * 60.0


_SESS = {}


def read_sessions_cached():
    if not _SESS:
        _SESS.update(read_sessions())
    return _SESS


def _d5a_at(W, i, kind):
    """D5a of session i in the masked world W (point in time). Today's first 20 minutes must all be present."""
    if np.isnan(W["RC"][i, :20]).any():
        return None
    if kind == "exact":
        return d5a_exact(W, r20_of(W))[i]
    return d5a_f2d(W)[i]
