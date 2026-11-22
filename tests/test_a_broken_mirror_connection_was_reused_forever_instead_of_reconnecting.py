"""A mirror connection broken by the network must be dropped, not retried.

Live 2026-09-27: a macOS dark-wake at 12:32 ET killed the network under the
Postgres mirror mid-session ("Can't assign requested address"). Every cycle
from 12:32 to 19:03 -- 6.5 hours -- logged "could not read the mirror's own
schema: OperationalError" from ``_query``, which caught the error, logged it,
and returned ``None`` without ever closing ``self._conn``. Because psycopg does
not reliably flip a connection's ``.closed`` flag for every way its socket can
die, ``connect()``'s cheap check (``self._conn is not None and not closed``)
kept reporting the link as fine and reused the same dead socket forever. Only a
process restart (19:03:44, "mirrored 78 local rows to Postgres") reconnected
it. Meanwhile a fresh connection from the same host answered ``select 1`` in
0.59s -- the network was not the problem by then, the stuck reference was.

``_query`` only ever runs a read-only catalogue probe (columns, unique
indexes) against Postgres itself, never caller data, so any exception it sees
is a broken link, never a bad row: closing unconditionally on failure is safe
and is the "smallest fix that closes it".

**Superseded in part (S3-2, 21 Nov 2026).** That premise no longer holds. OPS-1 (D1) made ``_execute`` drop the link
itself, and only for an error that shows a dead link; a server that ANSWERED a probe with an error is a live link,
and ``_query`` no longer closes it (it holds that probe off ``retry_base_s`` instead:
``test_a_failed_catalogue_select_redialled_every_cycle.py``). ``_query`` also serves ``_same_ledger``'s one data row.
What this file guards is unchanged and still passes: a link error (here ``OperationalError`` with no SQLSTATE) drops
the dead connection so the next ``connect()`` dials fresh.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

psycopg = pytest.importorskip("psycopg")

from tbot.storage.postgres import PostgresMirror  # noqa: E402

UNREACHABLE = "postgresql://u:p@127.0.0.1:1/none?sslmode=disable"


class _BrokenCursor:
    """A cursor whose every statement fails as a dead socket would.

    No ``fileno`` on the connection means ``_execute`` skips its own timer and
    calls ``cur.execute`` directly, so the exception raised here is exactly
    what a caller of ``_query`` sees.
    """

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def execute(self, sql, params=None):
        raise psycopg.OperationalError(
            "could not receive data from server: Can't assign requested address")


class _BrokenButNotClosedConnection:
    """Mimics the live connection: broken on the wire, ``.closed`` never set.

    This is not a hypothetical shape -- it is what psycopg left behind live on
    2026-09-27 after the dark-wake network drop.
    """

    closed = False

    def cursor(self):
        return _BrokenCursor()


def _mirror_with_broken_connection() -> PostgresMirror:
    mirror = PostgresMirror(dsn=UNREACHABLE, enabled=True)
    mirror._conn = _BrokenButNotClosedConnection()
    mirror._was_connected = True
    return mirror


def test_a_broken_mirror_connection_was_reused_forever_instead_of_reconnecting():
    """A fake connection that is not ``.closed`` but raises OperationalError
    must be dropped by ``_query``'s failure, not kept and retried."""
    mirror = _mirror_with_broken_connection()

    result = mirror._query("SELECT 1")

    assert result is None
    # The defect: `_conn` was left in place, `.closed` still False, so every
    # later call believed the link was healthy.
    assert mirror._conn is None, (
        "a connection that raised must be dropped so the next connect() "
        "dials fresh, instead of being kept and re-hit every cycle")


def test_the_next_connect_dials_fresh_after_a_query_broke_the_link():
    """The consequence that mattered live: after the drop, the very next
    ``connect()`` must attempt a real dial rather than reusing nothing."""
    mirror = _mirror_with_broken_connection()
    mirror._query("SELECT 1")  # breaks the link, per the test above
    # A drop now holds the next dial off `retry_base_s` (review D2, 20 Nov 2026), so a link that
    # dials fine and then dies is not redialled in every cycle; the cycle that follows is a
    # `retry_base_s` later. What this test guards is unchanged: the dead object is not reused.
    import time
    mirror.clock = lambda: time.monotonic() + mirror.retry_base_s + 1.0

    with patch("psycopg.connect") as fake_connect:
        fake_connect.side_effect = OSError("still no network")
        connected = mirror.connect()

    assert connected is False
    assert fake_connect.called, (
        "connect() must actually try to dial once the broken connection was "
        "dropped -- reusing it silently is the bug this guards against")
