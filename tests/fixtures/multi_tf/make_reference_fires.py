"""Write fires.json: the reference rule's first fire of each recorded session (G-A, 6 Dec 2026).

NOT a test. Run by hand (about 5 minutes; it reads only the fixture beside it and R-D's published arrays):
    python tests/fixtures/multi_tf/make_reference_fires.py tests/fixtures/multi_tf [RD_DIR]

Three lists, each {ISO date: [t as "HH:MM" (the END of the bar that fired), "call" or "put"]}:
  rd_published_f2_partial  R-D's own published F2 partial list: hindsight, whole-day usable flag, D5a exact (RD cands_webull
                           F4 side and labels_webull D5a). The optional RD_DIR gives the two files; without it the list is
                           recomputed from the reference copy, which gives the same 20 (a test pins both).
  pit_exact                the reference rule POINT IN TIME, D2 injected as "middle", R-D's exact D5a.
  pit_f2d                  the same with F2-d: D5a's median over the 20 most recent prior sessions whose 09:30-09:49 minutes are all present.
Point in time: a bar counts only when its final_at <= the decision time; the decision time is the final_at of the 1-minute bar
that ends at t; the decision is skipped when that is more than 120 s after t (the bot's stale limit). The idealised cycle
runs at the instant the bar is final; the real cycle runs up to 60 s later.
"""
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "rd_reference"))
import rd_reference as R  # noqa: E402


def _hhmm(t_end):
    return f"{t_end // 60:02d}:{t_end % 60:02d}"


def _dump(d):
    return {f"{k // 10000}-{(k // 100) % 100:02d}-{k % 100:02d}": [_hhmm(v[0]), "call" if v[1] > 0 else "put"]
            for k, v in sorted(d.items())}


def main(out_dir, rd_dir=None):
    S = R.load_sessions()
    hind = R.hindsight_fires(S)
    exact = R.d5a_exact(S)
    published = {int(S["dates"][i]): hind[int(S["dates"][i])] for i in range(len(S["dates"]))
                 if int(S["dates"][i]) in hind and exact[i] not in (None, "narrow")}
    if rd_dir:
        import pandas as pd
        z = np.load(Path(rd_dir) / "data/cands_webull.npz", allow_pickle=False)
        lab = pd.read_csv(Path(rd_dir) / "out/labels_webull.csv")
        rd = {int(d): (int(z["F4|fill"][i]), int(z["F4|side"][i])) for i, d in enumerate(z["dates"])
              if z["F4|side"][i] != 0 and isinstance(lab.D5a[i], str) and lab.D5a[i] != "narrow"}
        assert rd == published, "the reference copy disagrees with R-D's published arrays"
    pit_exact = R.reference_fires_point_in_time(S, d2="middle", d5a="exact")
    pit_f2d = R.reference_fires_point_in_time(S, d2="middle", d5a="f2d")
    doc = {"note": "t is the END of the 1-minute bar that fired (Eastern); first fire of each session; D2 injected as middle",
           "rd_published_f2_partial": _dump(published), "pit_exact": _dump(pit_exact), "pit_f2d": _dump(pit_f2d)}
    Path(out_dir, "fires.json").write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    print({k: len(v) for k, v in doc.items() if isinstance(v, dict)})


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
