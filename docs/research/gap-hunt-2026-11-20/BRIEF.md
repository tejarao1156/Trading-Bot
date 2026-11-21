# Gap hunt, 20 Nov 2026 evening: common brief (read this first)

The operator asked (20 Nov 21:1x ET): "just do it, dont have to wait do reaseach and find all gaps". You are one of
six read-only researchers, each on one area of a TSLA options paper-trading bot. Your job: find gaps that are NOT
already known. A gap is a defect, a risk, a missing piece, a wrong or misleading text, a data problem, a rule in
CLAUDE.md that the code does not keep, or a promise that nothing delivers.

## Already known (do not report these again; check before you report)
- `docs/research/gap-register-2026-11-20.md` (181 gaps, 18-20 Nov, with status)
- `docs/PLAN-2026-11-20-EVENING-BUILD.md` (55 master rows, sections 0-10, including UI-N1 to UI-N24)
- `docs/research/ui-audit-2026-11-20.md`, `docs/research/completeness-check-2026-11-20.md`,
  `docs/research/gap-audit-2026-11-19.md` (+ folder), `docs/rules-daily/2026-11-19.md` (+ folder),
  `docs/research/daily-review-process-2026-11-20.md` (+ folder), `docs/LESSONS.md`
- Tonight's join (goes live tonight): `~/tbot-wt/n-join` branch `ll/n-join` head `316fca0a`; reviews and verifier
  reports in `~/tbot-wt/n-*/REVIEW.md`, `VERIFY*.md`, `~/tbot-wt/n-join/VERIFY-JOIN.md`, `~/tbot-wt/JOIN-NOTES-2026-11-20.md`.
A gap that is known but whose evidence is now worse, or whose plan row is wrong, IS worth reporting (say so).

## Where things are
- Repo (read only): `~/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git` (the live
  bot runs this code, `base_tsla` at `6a426998` plus docs). Code under `src/tbot/`, tests under `tests/`, scripts.
- The bot's rules: `CLAUDE.md` (they win). Read the sections for your area.
- Live data, read only: the ledger `~/.trading-bot/tbot.sqlite3` ONLY via
  `sqlite3.connect("file:<path>?mode=ro", uri=True)` then `PRAGMA query_only=ON`; other files under `~/.trading-bot/`
  read only; the API with GET only at `http://127.0.0.1:8787` (`/api/...`); the log `logs/tbot.err.log` (read only).

## Hard rules
- Change nothing: no code, setting, file in the repo, file under `~/.trading-bot`, process, LaunchAgent.
- Never read `.env` or any credential file. No network except GET to 127.0.0.1:8787. No pytest. `nice -n 19` for
  any script. Do not invoke any skill and do not spawn subagents. Use quoted heredocs (`<<'EOF'`) so the shell never
  runs words of your text, and never use the live checkout as the working directory of a command that writes.
- The live bot may be restarted tonight by the integrator onto `316fca0a`; if the API stops answering for a minute,
  wait and retry.

## Output (one file each, in this folder)
`<scratchpad>/gap-hunt/<your-area>.md`:
a table of NEW gaps only: id (<AREA>-n) | the gap in one plain sentence | evidence (file:line, a query and its
result, a log line, an API answer) | severity (money path / data honesty / learning / display / ops / docs) | how
fixed tonight? (no, unless the join head fixes it: check) | proposed plan row text | phase (B: no decision needed;
C: needs his word; R: research first). Then a short list of known gaps whose evidence got worse. Label claims
M (measured), I (inferred), O (opinion). Be strict: a gap without evidence is not reported. Plain short sentences.
Final message: the file path, the count of NEW gaps, and the NEW table in full.
