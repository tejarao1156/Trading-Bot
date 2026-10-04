#!/bin/bash
# Why did (or did not) the opening drive trade? The ten-second view.
#
#   bash scripts/ten_seconds.sh           (about 2 seconds; run it from anywhere)
#
# READ-ONLY. Plain GETs to the local dashboard (curl -m 5 each) and one tail of the service log.
# Nothing is written, nothing is acted on, no credential is read. Hides the CALENDAR_STALE
# refusal rows, which refuse nothing and fill the newest rows. For the longer, eight-section
# view see scripts/why_no_order.sh.
#
# Every section prints either an answer or a line saying NO ANSWER, including a section whose
# answer arrived but could not be parsed. A section that printed nothing when its fetch failed
# looked exactly like a quiet, healthy bot.
#
#   TBOT_BASE   the dashboard, default http://127.0.0.1:8787
#   TBOT_LOG    the service log, default <repository>/logs/tbot.err.log, found from this file's own
#               directory so a copy or a second checkout reads its own log
#
# The parsing uses python3 (3.9 is enough) and no other tool.

# The bot is called stalled after 300 s without a beat (app.py WATCHDOG_TIMEOUT_S). This view
# names it at 100 s, so the operator hears before the supervisor acts.
HEARTBEAT_LIMIT_S=100
T=5
B=${TBOT_BASE:-http://127.0.0.1:8787}
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
LOG=${TBOT_LOG:-$HERE/../logs/tbot.err.log}

# ask PATH PYTHON_CODE [args]: fetch the path and run the code on the JSON (stdin). The code's output is
# printed only if the code finished: a fetch that failed, a body that is not JSON and an answer of the
# wrong shape all say NO ANSWER, never nothing and never a half-printed section.
ask() {
  local path=$1 code=$2 body out
  shift 2
  if ! body=$(curl -sf -m $T "$B$path" 2>/dev/null) || [ -z "$body" ]; then
    echo "  NO ANSWER from $path: the dashboard is down, restarting, slow, or the machine was asleep"
    return 1
  fi
  if ! out=$(printf '%s' "$body" | python3 -c "$code" "$@" 2>/dev/null); then
    echo "  NO ANSWER from $path: it answered, but not with JSON in the shape this section reads"
    return 1
  fi
  echo "$out"
}

# One helper for every time this script prints: Eastern, from the stamp's own offset.
# (Python 3.9 reads only 3 or 6 fractional digits, so an unreadable stamp is shown raw, not hidden.)
ET_HELPER='
import datetime as dt, zoneinfo as zi
ET = zi.ZoneInfo("America/New_York")
def et(s):
    try:
        return dt.datetime.fromisoformat(s).astimezone(ET).strftime("%a %H:%M:%S")
    except Exception:
        return "%s (unparsed)" % s
'

echo "== $(TZ=America/New_York date '+%a %d %b %H:%M:%S ET')"

echo "== 1. is the bot alive? (/api/status; a heartbeat over ${HEARTBEAT_LIMIT_S} s is named STALE)"
ask /api/status '
import sys, json
d = json.load(sys.stdin)
limit = sys.argv[1]
print("  run_state:", d.get("run_state"), "| level:", d.get("level"), "| market_open:", d.get("market_open"))
h = d.get("heartbeat_age_s")
if not isinstance(h, (int, float)) or isinstance(h, bool) or h != h:
    print("  heartbeat: NO HEARTBEAT (heartbeat_age_s is %s; it is never read as zero)" % json.dumps(h))
elif h <= float(limit):
    print("  heartbeat: OK (%s s, limit %s s)" % (h, limit))
else:
    print("  heartbeat: STALE (%s s, over the %s s limit; the supervisor acts at 300 s)" % (h, limit))
' "$HEARTBEAT_LIMIT_S"

echo "== 2. the drive's own reading this cycle (/api/opening_drive)"
ask /api/opening_drive '
import sys, json
d = json.load(sys.stdin)
print("  at:", d.get("at"), "| fires:", d.get("fires"), "| move:", d.get("move"))
print("  why:", d.get("why"))
'

echo "== 3. the last 4 cycles: level, orders, and the drive-relevant reasons (/api/cycles)"
ask "/api/cycles?limit=4" '
import sys, json, re
K = re.compile(r"opening drive|forbids|VENUE|no chain snapshot|ingest over|truncat", re.I)
for c in json.load(sys.stdin):
    why = "; ".join(e[:170] for e in (c.get("errors") or []) if K.search(e))
    e = c.get("elapsed_s")
    took = ("%.1f" % e) if isinstance(e, (int, float)) and not isinstance(e, bool) else "unknown"
    print("  ", c["summary"], "| orders", c["orders"], "|", took, "s |", why or "-")
'

echo "== 4. the venue and the refusal log, without the calendar noise (/api/webull, /api/refusals)"
ask /api/webull '
import sys, json
d = json.load(sys.stdin)
print("  venue connected:", d.get("connected"), "| halted:", d.get("halted"), "|", (d.get("halt_reason") or d.get("detail") or "")[:120])
'
ask "/api/refusals?limit=80" "$ET_HELPER"'
import sys, json
rows = [r for r in json.load(sys.stdin)["recent"] if r["rule_code"] != "CALENDAR_STALE"][:6]
for r in rows:
    print("  ", et(r["as_of"]), r["rule_code"], r["detail"][:110])
if not rows:
    print("   (no refusal other than CALENDAR_STALE in the newest 80 rows)")
'

echo "== 5. the data-source lines in the service log (newest 8)"
if [ ! -r "$LOG" ]; then
  echo "  NO ANSWER: cannot read the log $LOG (set TBOT_LOG)"
else
  lines=$(tail -n 600 "$LOG" 2>/dev/null | grep -E "webull_bars:|webull quotes:|webull_chain: (hot|no quotable)|capability:|VENUE HALTED|cycle truncated|opening drive: no contract" | tail -n 8 | cut -c1-230)
  if [ -n "$lines" ]; then echo "$lines"; else echo "  (no matching line in the last 600 log lines)"; fi
fi
