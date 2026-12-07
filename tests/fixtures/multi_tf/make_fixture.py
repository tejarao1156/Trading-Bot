"""Build bars_webull_1m.csv.gz and sessions.json from the bot's own bar files.

NOT a test and not collected by pytest. Run by hand, read only:
    python tests/fixtures/multi_tf/make_fixture.py ~/.trading-bot/bars tests/fixtures/multi_tf

It copies R-D's selection rule (RD/scripts/rd_lib.py, load_webull): per bar_ts keep the "final" record with
the LATEST final_at, join it to its "version" record by content_hash, regular hours only. Each CSV row keeps
that final's final_at, so a test can replay "what was final at time D". Floats are written with repr(): the
round trip is exact. The calendar closes come from tbot.market_calendar once, here, and are stored in
sessions.json so the reference copy needs no calendar.
"""
import csv
import datetime as dt
import glob
import gzip
import json
import sys
from pathlib import Path

from tbot.market_calendar import ET, session_for


def main(bars_dir: str, out_dir: str) -> None:
    versions, finals = {}, {}
    for f in sorted(glob.glob(str(Path(bars_dir).expanduser() / "webull-*.jsonl"))):
        with open(f) as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if r.get("symbol") != "TSLA" or r.get("interval") != "1m":
                    continue
                if r["kind"] == "version":
                    versions[r["content_hash"]] = r
                elif r["kind"] == "final":
                    prev = finals.get(r["bar_ts"])
                    if (prev is not None and prev["content_hash"] != r["content_hash"]
                            and r.get("final_at", "") < prev.get("final_at", "")):
                        continue
                    finals[r["bar_ts"]] = r
    rows, days = [], set()
    for ts, fr in finals.items():
        v = versions.get(fr["content_hash"])
        if v is None:
            continue
        t = dt.datetime.fromisoformat(ts).astimezone(ET)
        s = session_for(t.date())
        if s is None or not (s.open <= t < s.close):
            continue
        days.add(t.date())
        rows.append((t.isoformat(), repr(v["o"]), repr(v["h"]), repr(v["l"]), repr(v["c"]), repr(v["v"]), fr["final_at"]))
    rows.sort()
    out = Path(out_dir)
    with gzip.open(out / "bars_webull_1m.csv.gz", "wt", newline="", compresslevel=9) as fh:
        w = csv.writer(fh)
        w.writerow(["bar_ts", "o", "h", "l", "c", "v", "final_at"])
        w.writerows(rows)
    sessions = {d.isoformat(): [session_for(d).open.isoformat(), session_for(d).close.isoformat()] for d in sorted(days)}
    (out / "sessions.json").write_text(json.dumps(sessions, indent=1, sort_keys=True) + "\n")
    print(len(rows), "bars", len(days), "sessions")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
