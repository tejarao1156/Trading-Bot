"""EX-D N4: the `exit_shadow` table comment named the wrong `exit_trend_mode`
default.

DESIGN-exits-v2.md §3: "switch `exit_trend_mode` = `off` | `shadow` | `act`,
default `off`". The comment above `CREATE TABLE exit_shadow` in `schema.sql`
said "config default stays `shadow`" -- a factual claim about the config an
operator or a future implementer (G-F, which owns `config.py`) could read and
wire up wrong, arming the shadow write path by default when the design calls
for it to be off until someone turns it on.

A comment is not code a test can execute, so this reads the one place that
claim is written and checks it says what the design says, guarding against
someone "fixing" it back the way an auditor's first instinct might.
"""
import pathlib

SCHEMA = pathlib.Path("src/tbot/storage/schema.sql").read_text()


def test_the_schema_comment_says_the_default_is_off_not_shadow():
    section = SCHEMA.index("exits v2: trend shadow")
    end = SCHEMA.index("CREATE TABLE IF NOT EXISTS exit_shadow")
    comment_block = SCHEMA[section:end]
    assert "default stays `off`" in comment_block, (
        "the exit_shadow comment does not say the exit_trend_mode default is "
        "off")
    assert "default stays `shadow`" not in comment_block, (
        "the exit_shadow comment still claims the exit_trend_mode default is "
        "shadow, which contradicts DESIGN-exits-v2.md §3 ('default off') and "
        "could arm the shadow write path by default")
