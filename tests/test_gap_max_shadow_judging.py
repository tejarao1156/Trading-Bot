"""The pre-registered judging rule of the gap-max practice copy, run on made-up paired lots (7 Dec 2026). Tests first.

Own count, K = 2 (GM_ALL, GM_5), looks at 30 and 60 windows on 15 clean sessions, counted from Mon 7 Dec 2026. Nothing here reads a ledger.
"""
from __future__ import annotations

import datetime as dt

import tbot.research.evening_arms as ea
from tbot.market_calendar import ET


def _days(n: int, start: dt.date = dt.date(2026, 12, 7)) -> list[dt.date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def _lot(day: dt.date, hour: int, *, effect: float = 20.0, live: float = -10.0, hand: bool = False) -> ea.PairedLot:
    o = dt.datetime(day.year, day.month, day.day, hour, 0, tzinfo=ET)
    return ea.PairedLot(day, o, o + dt.timedelta(minutes=30), live, live + effect, live, live + effect, hand)


def _series(n_days: int, per_day: int = 2, *, start: dt.date = dt.date(2026, 12, 7), **kw) -> list[ea.PairedLot]:
    jitter = [0.0, 3.0, -3.0, 6.0, -6.0]
    out = []
    for i, d in enumerate(_days(n_days, start)):
        for h in range(per_day):
            e = kw.get("effect", 20.0) + jitter[(i + h) % 5]
            out.append(_lot(d, 10 + 2 * h, **{**kw, "effect": e}))
    return out


def _judge(lots_by_name, days=None, **kw):
    import tbot.research.gap_max_shadow as gm

    clean = set(days) if days is not None else {x.day for v in lots_by_name.values() for x in v}
    return gm.judge(lots_by_name, clean_days=clean, **kw)


def test_a_lot_before_the_first_counted_day_was_counted():
    """A lot opened on Fri 4 Dec 2026 is history. 40 windows on 20 sessions of which 10 are earlier than 7 Dec: only the later ones count."""
    early = _series(10, start=dt.date(2026, 11, 20))
    late = _series(6)
    out = _judge({"GM_5": early + late, "GM_ALL": late})
    assert out["GM_5"].windows == 12 and out["GM_5"].sessions == 6
    assert out["GM_5"].verdict == "not read yet"


def test_the_rule_judged_under_30_windows_or_under_15_clean_sessions():
    """29 windows (15 sessions) and 30 windows (14 sessions) are both 'not read yet'; 30 windows on 15 sessions is read."""
    assert _judge({"GM_5": _series(15, 2)[:29], "GM_ALL": []})["GM_5"].verdict == "not read yet"          # 29 windows on 15 sessions
    short = _series(14, 3)           # 42 windows on 14 sessions
    assert _judge({"GM_5": short, "GM_ALL": []})["GM_5"].verdict == "not read yet"
    ok = _judge({"GM_5": _series(15, 2), "GM_ALL": []})["GM_5"]            # 30 windows on 15 sessions
    assert ok.read == 1 and ok.verdict in ("helps", "no pass")


def test_a_clear_gain_on_30_windows_is_a_proposal_to_help_and_a_clear_loss_hurts():
    helps = _judge({"GM_5": _series(15, 2, effect=40.0), "GM_ALL": []})["GM_5"]
    hurts = _judge({"GM_5": _series(15, 2, effect=-40.0), "GM_ALL": []})["GM_5"]
    assert helps.verdict == "helps" and hurts.verdict == "hurts"
    assert helps.holm_help is True and hurts.holm_hurt is True


def test_holm_skipped_when_a_member_had_no_p_value():
    """Holm runs over K = 2 and a member with no p-value counts at p = 1: with p_help = 0.02 for GM_5 and GM_ALL absent, GM_5 (0.02 <= 0.025 / 2? no) must NOT be rejected.
    A single borderline member passes only at alpha / 2 when the other has p = 1."""
    import tbot.research.gap_max_shadow as gm

    assert gm.holm_p({"GM_5": 0.02, "GM_ALL": None}, alpha=0.025) == set()
    assert gm.holm_p({"GM_5": 0.01, "GM_ALL": None}, alpha=0.025) == {"GM_5"}
    assert gm.holm_p({"GM_5": 0.02}, alpha=0.025) == set()      # a family member that is missing altogether counts at 1


def test_an_unclean_day_was_counted_and_the_excluded_sessions_were_said():
    lots = _series(16, 2, effect=40.0)
    days = _days(16)
    out = _judge({"GM_5": lots, "GM_ALL": []}, days=days[:14])      # two days are not clean
    assert out["GM_5"].excluded_sessions == 2 and out["GM_5"].sessions == 14 and out["GM_5"].verdict == "not read yet"


def test_the_first_day_of_a_newer_version_restarts_the_count():
    lots = _series(16, 2, effect=40.0)
    days = _days(16)
    out = _judge({"GM_5": lots, "GM_ALL": []}, first_day=days[4])
    assert out["GM_5"].sessions == 12 and out["GM_5"].verdict == "not read yet"
    assert _judge({"GM_5": lots, "GM_ALL": []}, first_day=dt.date(2026, 12, 1))["GM_5"].sessions == 16     # an older day never moves the first counted day earlier than 7 Dec


def test_the_family_is_two_members_and_a_descriptive_rung_is_never_judged():
    import tbot.research.gap_max_shadow as gm

    out = _judge({"GM_5": _series(15, 2), "GM_ALL": _series(15, 2), "GM_1": _series(15, 2)})
    assert set(out) == {"GM_5", "GM_ALL"} == set(gm.FAMILY)


def test_the_judgement_never_adds_practice_dollars_to_real_dollars():
    """The judged effect is arm minus live on the same lot; no real net enters (the PairedLot has none)."""
    assert "net" not in {f for f in ea.PairedLot.__dataclass_fields__}


def test_the_largest_lot_alone_cannot_carry_a_pass():
    """One +900 lot among tiny ones: the bound 'without the largest lot' fails, so the verdict is not 'helps'."""
    lots = _series(15, 2, effect=1.0)
    big = lots[0]
    lots[0] = ea.PairedLot(big.day, big.opened_at, big.closed_at, -10.0, 890.0, -10.0, 890.0, False)
    assert _judge({"GM_5": lots, "GM_ALL": []})["GM_5"].verdict != "helps"


def test_the_two_looks_are_30_and_60_windows():
    assert _judge({"GM_5": _series(30, 2), "GM_ALL": []})["GM_5"].read == 2
