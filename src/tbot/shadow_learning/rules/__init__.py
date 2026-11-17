"""The rule loop: custom trading rules, judged on replays of recorded data, shadow only.

LEARNING-LOOP (17 Nov 2026), docs/LEARNING-LOOP-PLAN-2026-11-16.md. A rule is a JSON file
that the operator, Claude, a learner or a model proposes. It is validated, hashed and
counted as a trial before any data is read, replayed after the close on the bot's own
recorded option book and bars, and judged through stages S0-S7.

Nothing here places an order, writes a setting or writes the live database. The running
bot (``tbot.app``, ``tbot.engine``, ``tbot.web``) imports nothing from this package; the
isolation tests of task T1.0 fail the build if that changes. Modules that read the
research replay engine or the bought-data cache live in the ``research`` subpackage,
because a guard test allows those imports only from a directory named ``research``.
"""
