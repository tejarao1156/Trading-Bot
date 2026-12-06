"""D12 fix round (25 Nov 2026): the removed model layer's credential name stays on ``NEVER_SHARED``.

D12 deleted ``"openrouter_api_key"`` from ``config_table.NEVER_SHARED`` together with the ``llm_*`` keys, on the argument that no
code reads the name any more. The review found the argument wrong for a credential: a name on that list is refused on the way in
("a credential, or a mode flag") and purged from the shared table whether or not anything reads it. Off the list, a stray row
holding the key (the table is shared, durable and selectable by anyone with read access to the project's database) was reported as
"no such setting; nothing reads it", and ``purge_excluded(None)`` (no defaults handed in) left it there. A credential must never sit in
the shared table, whatever code reads it.
"""
from __future__ import annotations

from types import SimpleNamespace

from tbot.config import DEFAULTS, load_config
from tbot.storage.config_table import NEVER_SHARED, ConfigTable, validate_overlay

NAME = "openrouter_api_key"


class _PurgeSpy:
    """A mirror whose cursor records the keys ``purge_excluded`` deletes."""

    enabled = True

    def __init__(self):
        self.deleted: list[str] = []
        spy = self

        class _Cur:
            rowcount = 0

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def execute(self, sql, params=None):
                if sql.startswith("DELETE"):
                    spy.deleted = list(params[0])

            def fetchall(self):
                return []

        self._conn = SimpleNamespace(cursor=_Cur)

    def connect(self):
        return True


def test_the_removed_layers_credential_name_left_the_never_shared_list():
    assert NAME in NEVER_SHARED
    assert NAME not in DEFAULTS, "nothing declares it as a setting: it is a refused name, not a key"


def test_a_settings_row_holding_the_removed_layers_credential_was_called_an_unknown_setting():
    accepted, complaints = validate_overlay({NAME: "sk-or-not-a-real-key"}, load_config(env={}))
    assert accepted == {}
    assert len(complaints) == 1, complaints
    assert "credential" in complaints[0] and "never read from the settings table" in complaints[0], complaints
    assert "no such setting" not in complaints[0]


def test_a_stray_row_for_the_removed_layers_credential_was_left_in_the_table_when_no_defaults_were_given():
    """``purge_excluded(None)`` does not know which keys are dead; the excluded list alone must still delete the credential."""
    spy = _PurgeSpy()
    ConfigTable(mirror=spy).purge_excluded(None)
    assert NAME in spy.deleted, sorted(spy.deleted)
    again = _PurgeSpy()
    ConfigTable(mirror=again).purge_excluded(DEFAULTS)
    assert NAME in again.deleted


def test_the_other_credential_names_are_still_on_the_list():
    for name in ("supabase_url", "supabase_db_url", "supabase_service_key", "alpaca_api_key", "alpaca_api_secret", "fred_api_key"):
        assert name in NEVER_SHARED, name
