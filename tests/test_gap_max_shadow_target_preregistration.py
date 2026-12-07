"""His custom sell price (family ``tp-gap-E1``): its cut points, maps, tag and judged forms are fixed here, before any session they judge (7 Dec 2026).

Pins CONSTANTS only; every behaviour test is in the later commit of the build. The literals are the research's (R-G part E, section 8.1: the cut points of
``out/E_cuts.json`` and ``out/E1b_hp_cuts.json``, fitted on the TRAIN tape F2 entries on Sun 6 Dec 2026). They pass at once by design: this commit holds the constants
and their pins together, so the rule has a commit time before the open of Mon 7 Dec 2026. A refit on live lots is a new tag, never an edit.
"""
from __future__ import annotations

import tbot.research.gap_max_shadow as gm


def test_the_cut_points_are_the_ones_fitted_on_the_train_tape():
    """The 33rd and 67th percentiles, from the research's JSON, to full precision (the test_the_cut_points_were_refit_on_live_lots mistake: a refit looks like an edit)."""
    expected = {
        "HG1": (0.059018177880196386, 0.20213444072240458), "HG5": (0.1453445252994383, 0.31449565586893),
        "HG10": (0.14837682757753054, 0.30218417648999585), "HG15": (0.10429214643009156, 0.2844826784231214),
        "HG30": (0.005244510004232578, 0.19851384803152325), "RG1": (13.187242834296976, 19.230396187020972),
        "RG5": (13.494084639506305, 20.483502947579556), "RG10": (9.969775058292, 18.950261445236777),
        "RG15": (7.375655785664977, 18.23941733110698), "RG30": (-0.82586314022955, 13.813498265874113),
        "HP1": (0.00018993323416308165, 0.0006118737359913476), "HP5": (0.0008859424241683535, 0.0024709056517866197),
        "HP15": (0.0011276514889620023, 0.0031714168080412414),
    }
    assert expected == gm.TP_CUTS
    for lo, hi in gm.TP_CUTS.values():
        assert lo < hi


def test_the_maps_and_the_both_rule_are_the_pre_registered_ones():
    """UP 10/15/20, UPW 5/15/30, DOWN 20/15/10; BOTH 20% when both are high, 10% when both are low, else 15%."""
    assert gm.TP_MAPS == {"UP": (0.10, 0.15, 0.20), "UPW": (0.05, 0.15, 0.30), "DOWN": (0.20, 0.15, 0.10)}
    assert (gm.BOTH_LOW_T, gm.BOTH_HIGH_T, gm.CONTROL_T) == (0.10, 0.20, 0.15)
    assert (gm.TP_T_MIN, gm.TP_T_MAX) == (0.05, 0.30)


def test_every_target_the_family_can_set_is_inside_the_settings_range():
    """The live reader reads a value outside 0.05 to 0.30 as 0.15 without a word; no map may set one."""
    values = [v for m in gm.TP_MAPS.values() for v in m] + [gm.BOTH_LOW_T, gm.BOTH_HIGH_T, gm.CONTROL_T]
    values += [t.fixed for t in gm.TP_TARGETS if t.fixed is not None]
    assert all(gm.TP_T_MIN <= v <= gm.TP_T_MAX for v in values)


def test_the_tag_and_the_judged_forms_are_fixed():
    """K = 2 on the 5-minute timeframe, chosen by rule (the middle of the gate's 1, 5 and 15), not by results."""
    assert gm.TP_TAG == "tp-gap-E1"
    assert gm.TP_FAMILY == ("TG_HG5", "TG_BOTH5")
    a, b = gm.target_spec("TG_HG5"), gm.target_spec("TG_BOTH5")
    assert (a.measure, a.k, a.map, a.judged) == ("HG", 5, "UP", True)
    assert (b.measure, b.k, b.map, b.judged) == ("BOTH", 5, "UP", True)
    assert not set(gm.TP_FAMILY) & set(gm.TP_DESCRIPTIVE)
    assert not set(gm.TP_FAMILY) & set(gm.FAMILY), "the target family is never pooled with the gap-peak rungs"
    assert gm.target_spec("TG_T30").fixed == 0.30


def test_every_descriptive_form_has_cut_points_for_its_measure():
    """A form whose measure has no cut point could not tell a tercile: the pin of the table against the forms."""
    for t in gm.TP_TARGETS:
        if t.measure in ("HG", "RG", "HP"):
            assert f"{t.measure}{t.k}" in gm.TP_CUTS, t.name
        elif t.measure == "BOTH":
            assert f"HG{t.k}" in gm.TP_CUTS and f"RG{t.k}" in gm.TP_CUTS, t.name
            assert t.map == "UP"
        else:
            assert t.measure == "FIXED"


def test_the_target_version_is_a_stable_literal_and_moves_with_any_constant(monkeypatch):
    """test_a_changed_cut_point_kept_the_old_tag: the version hashes the cuts, the maps, the forms and the judging rule."""
    assert gm.tp_version() == "tp4305cc03"
    before = gm.tp_version()
    monkeypatch.setitem(gm.TP_CUTS, "HG5", (0.1453445252994383, 0.3145))
    assert gm.tp_version() != before
    monkeypatch.undo()
    monkeypatch.setitem(gm.TP_MAPS, "UP", (0.10, 0.15, 0.25))
    assert gm.tp_version() != before
    monkeypatch.undo()
    monkeypatch.setattr(gm, "BOTH_HIGH_T", 0.25)
    assert gm.tp_version() != before
    monkeypatch.undo()
    monkeypatch.setattr(gm, "LOOKS", (20, 60))
    assert gm.tp_version() != before


def test_the_target_version_is_not_the_peak_version():
    """Two families, two versions: a change to one never restarts the count of the other."""
    assert gm.tp_version() != gm.gm_version()
    assert gm.tp_version().startswith("tp") and gm.gm_version().startswith("gm")
