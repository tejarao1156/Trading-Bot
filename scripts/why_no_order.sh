#!/bin/bash
# "There was no order at 09:35 -- why?" on one screen.
#
#   bash scripts/why_no_order.sh          (about 1 second; run it from anywhere)
#
# READ-ONLY. Plain GETs to the local dashboard (curl -m 4), a tail of the service log, and the
# macOS `pmset -g log`. It writes nothing, calls no venue, reads no credential and changes no
# process. The dashboard is read-only too (CLAUDE.md section 7); this is a reader of the reader.
#
# Read sections 1 (alive? what level), 2 (the last two cycles with every refusal sentence) and
# 3 (the drive's reading and why) first.
#
# Every section that asks the dashboard prints either an answer or a line saying NO ANSWER. A
# section that printed nothing when its curl failed looked exactly like a quiet, healthy bot.
#
#   TBOT_BASE   the dashboard, default http://127.0.0.1:8787
#   TBOT_LOG    the service log, default <repository>/logs/tbot.err.log, found from this file's own
#               directory so a copy or a second checkout reads its own log
#   TBOT_OS     test hook: override `uname -s`; section 8 is host-specific (macOS pmset only) and
#               says NO ANSWER anywhere else
#
# Times in sections 2, 3 and 6 are printed with the UTC offset they were recorded with: a cycle
# stamp is Eastern (-04:00 in summer), a refusal stamp is UTC (+00:00).

# The bot is called stalled after 300 s without a beat (app.py WATCHDOG_TIMEOUT_S). This view
# names it at 100 s, so the operator hears before the supervisor acts. The original note said
# 70 s, which is tight when a 13 s cycle follows a 3 s one.
HEARTBEAT_LIMIT_S=100
T=4
B=${TBOT_BASE:-http://127.0.0.1:8787}
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
LOG=${TBOT_LOG:-$HERE/../logs/tbot.err.log}
OS=${TBOT_OS:-$(uname -s)}

BODY=""
# get PATH: fetch the path into BODY. Success only if the body is JSON. A 4xx/5xx (curl -f), a
# timeout, an empty body and an HTML page served with status 200 are all "no answer".
get() {
  BODY=$(curl -sf -m $T "$B$1" 2>/dev/null) || return 1
  [ -n "$BODY" ] || return 1
  printf '%s' "$BODY" | jq . >/dev/null 2>&1
}

# ask PATH FILTER [jq options]: print what the filter makes of the answer. A filter that cannot
# read the answer (wrong shape) is no answer; a filter that prints nothing says so.
ask() {
  local path=$1 filter=$2 out
  shift 2
  if ! get "$path"; then
    echo "   NO ANSWER from $path: the dashboard is down, restarting, slow, or the machine was asleep"
    return 1
  fi
  if ! out=$(printf '%s' "$BODY" | jq "$@" "$filter" 2>/dev/null); then
    echo "   NO ANSWER from $path: it answered, but not in the shape this section reads"
    return 1
  fi
  if [ -n "$out" ]; then echo "$out"; else echo "   (answered; nothing to list)"; fi
}

now_et=$(TZ=America/New_York date '+%a %d %b %H:%M:%S ET')
echo "== $now_et"
if ! command -v jq >/dev/null 2>&1; then
  echo "   jq is not installed: every section below will say NO ANSWER"
fi

echo "-- 1 process + clock (level L3/L4 = may open; market_open true from 09:30)"
if ask /api/status '{live, run_state, heartbeat_age_s, level, market_open, dry_run, profile}' -c; then
  printf '%s' "$BODY" | jq -r --argjson limit $HEARTBEAT_LIMIT_S '
    .heartbeat_age_s as $h
    | if ($h | type) != "number" then
        "   heartbeat: NO HEARTBEAT (heartbeat_age_s is \($h | tojson); it is never read as zero)"
      elif $h <= $limit then
        "   heartbeat: OK (\($h) s, limit \($limit) s)"
      else
        "   heartbeat: STALE (\($h) s, over the \($limit) s limit; the supervisor acts at 300 s)"
      end' 2>/dev/null || echo "   NO ANSWER from /api/status: no readable heartbeat"
fi

echo "-- 2 last two cycles (level + every refusal sentence the engine wrote)"
ask "/api/cycles?limit=2" '
  def hms: .[11:19] + " " + .[-6:];
  .[] | "   \(.at | hms) \(.summary) | elapsed \(.elapsed_s | if type == "number" then (floor | tostring) + "s" else "unknown" end) | orders \(.orders) | errors: \((.errors // []) | map(.[0:170]) | join(" || "))"' -r

echo "-- 3 the drive's own reading (only refreshed on cycles where the ladder let the proposer run)"
ask /api/opening_drive '
  def hms: .[11:19] + " " + .[-6:];
  {available, at: (if .at then (.at | hms) else null end), in_window, fires, direction, move, bar_age_s, why: ((.why // "") | .[0:200])}' -c

echo "-- 4 sources that decide the ladder (critical webull_chain; webull_bars; the usual L3 binder pr_newswire)"
ask /api/health '
  .[] | select(.source == "webull_chain" or .source == "webull_bars" or .source == "pr_newswire")
  | "   \(.source): \(.status) | critical \(.critical) | failures \(.consecutive_failures) | staleness \(.effective_staleness_s // "none") s | \(.detail[0:90])"' -r

echo "-- 5 venue + halts + account"
ask /api/webull '{connected, checked_age_s, halted, halt_reason: (.halt_reason // null)}' -c
ask /api/drawdown '{paper_halts_off, drawdown_breached: .breached, drawdown_latched: .latched, streak_armed: .consecutive_losses.armed, streak_latched: .consecutive_losses.latched}' -c
ask /api/account '{cash, float_equity, reserve, friction_today, friction_budget, paper_r7_off, open_positions}' -c

echo "-- 6 refusals filed today, by rule (NO_CANDIDATE carries the drive's own sentences)"
ask "/api/refusals?limit=3" '
  def hms: .[11:19] + " " + .[-6:];
  "   today: \(.today.by_rule | tostring)  | writer silent: \(.writer.silent)\n"
  + ((.recent[0:3]) | map("   \(.as_of | hms) \(.rule_code): \(.detail[0:170])") | join("\n"))' -r

echo "-- 7 the log, last relevant lines (chain floor, breaker, bars, capability, drive refusals, reconcile)"
if [ ! -r "$LOG" ]; then
  echo "   NO ANSWER: cannot read the log $LOG (set TBOT_LOG)"
else
  lines=$(tail -n 400 "$LOG" 2>/dev/null | grep -E "webull_chain: (hot|no usable|parity|measured)|breaker|bars fetch failed|webull_bars:|capability:|opening drive: no contract|reconcile|VENUE HALTED|webull is not answering|ERROR" | tail -n 8 | cut -c1-230)
  if [ -n "$lines" ]; then echo "$lines"; else echo "   (no matching line in the last 400 log lines)"; fi
fi

echo "-- 8 did the machine sleep? (host-specific: macOS pmset only; Clamshell Sleep = lid closed)"
if [ "$OS" = Darwin ] && command -v pmset >/dev/null 2>&1; then
  sleeps=$(pmset -g log 2>/dev/null | awk '$4 ~ /^(Sleep|Wake|DarkWake)$/ && $5 != "Requests"' | tail -n 4 | cut -c1-150)
  if [ -n "$sleeps" ]; then echo "$sleeps"; else echo "   (pmset answered; no sleep or wake event in its log)"; fi
  pmset -g batt 2>/dev/null | head -2 | cut -c1-100
else
  echo "   NO ANSWER: this read needs macOS pmset (host-specific) and this host is $OS"
fi
echo "== done"
