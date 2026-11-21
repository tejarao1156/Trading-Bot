# Gap hunt, 20 Nov 2026 evening

The operator's words (about 21:1x ET): "just do it, dont have to wait do reaseach and find all gaps". Six read-only researchers
(paper, data, learning, the in-session page, operations, CLAUDE.md rules against the code) looked for gaps that the gap register
(`docs/research/gap-register-2026-11-20.md`) and the 20 Nov plan did not know. Three independent refuters then tried to break each one
against the live code (`base_tsla` = `32c4ed56`, live from 21:33:09 ET). Written 22:01 ET.

| Result | Count |
|---|---|
| Gaps reported | 63 (paper 6, data 9, operations 10, learning 11, rules 13, in-session page 14) |
| Confirmed, severity as reported | 25 |
| Confirmed, severity lower than reported | 31 |
| Already known (named row elsewhere) | 6 |
| Fixed tonight (a tool outside the repo) | 1 (OPS-2) |
| Refuted | 0 (parts of OPS-3, PAPER-3, RULES-2, RULES-4, RULES-6, RULES-9 and LEARN-2 were refuted inside their rows) |
| Duplicates | OPS-1 = RULES-9 = UIS-13 (one defect: the Postgres mirror's dead connection); RULES-10 is part of UIS-13 |
| Touch a real or paper order | 0 confirmed. PAPER-2 (no resting stop at the venue) is a known money-path decision. RULES-2 changes shadow rows only |

Files: `summary-table.md` (one row a gap: verdict, severity, phase), the five researchers' files (`paper.md`, `data.md`,
`learning.md`, `ui-session.md`, `rules.md`), the three refuters' files (`refute-A.md`, `refute-B.md`, `refute-C.md`) and the brief.
The operations researcher's own file was not written: its write was refused. Its table reached the integrator in its final message and
was given to refuter A in full; `refute-A.md` holds the evidence per OPS row, and `summary-table.md` a one-line text per OPS row.
Phase: B no decision needed; C needs the operator's word; R research first. Labels in the files: M measured, I inferred, O opinion.

One more display gap found by the integrator after the hunt: **UI-N25.** After the 21:33 restart the page header read "PAGE NOT CURRENT:
last refresh drew no header" in three GET-only renders (21:46-21:58 ET). The header was drawn. A refresh took about 22 s (its last
requests run one after another; `watch_macd_rsi?symbol=all` took 5.0 s and `all_trades?days=5` 4.3 s inside the page, 0.03 s and 0.11 s
alone), and the watchdog dates a refresh by its start, so any refresh over 20 s reads "not current" with the wrong reason. The logic dates
from 23 Sep (`d88db16b`); tonight's join added no request to the page. At 16:41 ET (old code) the header read LIVE. Cause of the slow
in-page answers not found (I: requests queue in the bot's one process). Phase: B for the wording, R for the refresh time.

Not claimed: that this list is complete. A refuter removes wrong claims; it cannot prove none are missing.

**LINT-1** (found while committing): `ruff check` at the repo root reports 33 errors, all in three files tracked since 8 Sep
(`docs/research/scripts/indicator_edge.py`, `docs/research/scripts/indicator_edge_stress.py`, `test_selfcheck.py`). The
working-practice line "`ruff check` ... pass before anything is called done" holds for `src` and `tests` only. Phase B: fix the three
files or exclude them in `pyproject.toml`.
