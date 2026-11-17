"""One symbol map per session, and a report when an instrument id changes meaning.

LEARNING-LOOP T2.1. Quotes name a contract by an integer id and nothing else.
The first map builder keeps one id -> symbol answer for the whole file. That is
only right if the vendor never reuses an id for a different contract on another
day. Nothing in this repository has verified that. A reuse would not fail loudly:
every quote for the id would replay as whichever contract was written last.

So a map is built for each session from that session's own definitions file,
and any id that names two contracts across sessions is reported. The replay for
a session reads only its own map; no session ever borrows another's.

Every test builds its files in ``tmp_path``. None reads the real cache.
"""
from __future__ import annotations

import datetime as dt
import gzip
import logging
from pathlib import Path

import pytest

from tbot.research.opra_symbols import (
    NoDefinitions,
    SymbolMapMissing,
    build_session_symbol_maps,
    build_symbol_map,
    find_reused_instrument_ids,
)

HEADER = ("ts_recv,ts_event,rtype,publisher_id,instrument_id,raw_symbol,"
          "expiration,strike_price,instrument_class")

D1 = dt.date(2026, 9, 11)
D2 = dt.date(2026, 9, 14)
D3 = dt.date(2026, 9, 15)

CALL_370 = "TSLA  260918C00370000"
PUT_340 = "TSLA  260918P00340000"
CALL_370_OCC = "TSLA260918C00370000"
PUT_340_OCC = "TSLA260918P00340000"


def _row(iid: int, raw: str) -> str:
    return f"1,2,19,30,{iid},{raw},2026-09-18,370000000000,C"


def _defs(tmp: Path, name: str, rows: list[str]) -> Path:
    path = tmp / name
    path.write_text(HEADER + "\n" + "\n".join(rows) + ("\n" if rows else ""))
    return path


# ----------------------------------------------------------------- the build
def test_a_definitions_file_per_session_builds_one_map_per_session(tmp_path):
    result = build_session_symbol_maps({
        D1: _defs(tmp_path, "d1.csv", [_row(7, CALL_370), _row(8, PUT_340)]),
        D2: _defs(tmp_path, "d2.csv", [_row(7, CALL_370), _row(9, PUT_340)]),
    })

    assert result.maps == {
        D1: {7: CALL_370_OCC, 8: PUT_340_OCC},
        D2: {7: CALL_370_OCC, 9: PUT_340_OCC},
    }
    assert result.excluded == {}
    assert result.reused == {}


def test_the_resolver_for_a_session_knows_only_that_sessions_ids(tmp_path):
    """Id 8 exists on the first day only. The second day's replay must not see it."""
    result = build_session_symbol_maps({
        D1: _defs(tmp_path, "d1.csv", [_row(7, CALL_370), _row(8, PUT_340)]),
        D2: _defs(tmp_path, "d2.csv", [_row(7, CALL_370)]),
    })

    first, second = result.resolver(D1), result.resolver(D2)
    assert first.provenance == second.provenance == "vendor_map"
    assert first.resolve(8).occ_symbol == PUT_340_OCC
    assert second.resolve(8) is None, "a session borrowed an id from another session"
    assert len(first) == 2 and len(second) == 1


# --------------------------------------------------------- the reuse check
def test_an_instrument_id_that_names_two_contracts_across_sessions_went_unreported(
        tmp_path, caplog):
    """The vendor may reuse an id for a new contract. Nothing verified it does not.

    Each session's own map is right for that session, and that is why the build
    does not refuse. The reuse is returned, and logged, so that anything which
    wants one map for all sessions can see that it cannot have one.
    """
    with caplog.at_level(logging.WARNING, logger="tbot.research.opra_symbols"):
        result = build_session_symbol_maps({
            D1: _defs(tmp_path, "d1.csv", [_row(7, CALL_370), _row(8, PUT_340)]),
            D2: _defs(tmp_path, "d2.csv", [_row(7, PUT_340), _row(8, PUT_340)]),
            D3: _defs(tmp_path, "d3.csv", [_row(7, CALL_370)]),
        })

    assert result.reused == {
        7: {CALL_370_OCC: [D1, D3], PUT_340_OCC: [D2]},
    }
    assert "7" in caplog.text and CALL_370_OCC in caplog.text
    # Each session still resolves the id to its own contract.
    assert result.resolver(D1).resolve(7).occ_symbol == CALL_370_OCC
    assert result.resolver(D2).resolve(7).occ_symbol == PUT_340_OCC
    assert result.resolver(D3).resolve(7).occ_symbol == CALL_370_OCC


def test_the_single_map_builder_still_refuses_what_per_session_maps_report(tmp_path):
    """One file spanning both sessions cannot be one map. That refusal stays."""
    both = _defs(tmp_path, "both.csv", [_row(7, CALL_370), _row(7, PUT_340)])
    with pytest.raises(ValueError, match="already defined as a different contract"):
        build_symbol_map(both)


def test_the_same_id_and_the_same_contract_in_every_session_is_not_reuse(tmp_path):
    result = build_session_symbol_maps({
        D1: _defs(tmp_path, "d1.csv", [_row(7, CALL_370)]),
        D2: _defs(tmp_path, "d2.csv", [_row(7, "TSLA260918C00370000")]),
    })
    assert result.reused == {}


def test_reuse_is_found_in_maps_built_by_any_means():
    maps = {D1: {1: CALL_370_OCC}, D2: {1: PUT_340_OCC}, D3: {2: PUT_340_OCC}}
    assert find_reused_instrument_ids(maps) == {
        1: {CALL_370_OCC: [D1], PUT_340_OCC: [D2]}}
    assert find_reused_instrument_ids({}) == {}
    assert find_reused_instrument_ids({D1: {}}) == {}


# ------------------------------------------------------ what is not built
def test_a_header_only_definitions_file_excludes_its_session_by_name(tmp_path):
    """Two definition files in the plan hold a header and no rows.

    That day has no map and is left out, with the reason. Its neighbour's map is
    never used in its place.
    """
    result = build_session_symbol_maps({
        D1: _defs(tmp_path, "d1.csv", [_row(7, CALL_370)]),
        D2: _defs(tmp_path, "d2.csv", []),
        D3: _defs(tmp_path, "d3.csv", [_row(7, CALL_370)]),
    })

    assert sorted(result.maps) == [D1, D3]
    assert list(result.excluded) == [D2]
    assert "no rows" in result.excluded[D2]
    with pytest.raises(SymbolMapMissing, match="2026-09-14") as err:
        result.resolver(D2)
    assert "no rows" in str(err.value)


def test_a_session_that_was_never_given_has_no_resolver(tmp_path):
    result = build_session_symbol_maps({
        D1: _defs(tmp_path, "d1.csv", [_row(7, CALL_370)])})
    with pytest.raises(SymbolMapMissing, match="2026-09-15"):
        result.resolver(D3)


def test_an_empty_definitions_error_is_still_a_value_error(tmp_path):
    """The single-map builder's callers catch ``ValueError``. They still can."""
    assert issubclass(NoDefinitions, ValueError)
    with pytest.raises(ValueError, match="no rows"):
        build_symbol_map(_defs(tmp_path, "d.csv", []))


def test_one_contradictory_session_refuses_the_whole_batch_and_names_the_session(
        tmp_path):
    """A map that contradicts itself is not a map. No session is built from a bad batch."""
    files = {
        D1: _defs(tmp_path, "d1.csv", [_row(7, CALL_370)]),
        D2: _defs(tmp_path, "d2.csv", [_row(7, CALL_370), _row(7, PUT_340)]),
    }
    with pytest.raises(ValueError, match="2026-09-14") as err:
        build_session_symbol_maps(files)
    assert "7" in str(err.value) and PUT_340_OCC in str(err.value)


def test_an_unparseable_row_in_one_session_refuses_the_batch_and_names_the_session(
        tmp_path):
    files = {D1: _defs(tmp_path, "d1.csv", [_row(7, "SPX WEEKLY GARBAGE")])}
    with pytest.raises(ValueError, match="2026-09-11"):
        build_session_symbol_maps(files)


def test_no_sessions_is_refused_not_an_empty_success():
    with pytest.raises(ValueError, match="no sessions"):
        build_session_symbol_maps({})


# ------------------------------------------------------------ both forms
def test_a_compressed_definitions_file_builds_the_same_map(tmp_path):
    """The vendor client stores every download compressed, definitions included."""
    plain = _defs(tmp_path, "d.csv", [_row(7, CALL_370), _row(8, PUT_340)])
    gz = tmp_path / "d.bin.gz"
    gz.write_bytes(gzip.compress(plain.read_bytes()))

    from_plain = build_session_symbol_maps({D1: plain})
    from_gz = build_session_symbol_maps({D1: gz})
    assert from_gz.maps == from_plain.maps == {
        D1: {7: CALL_370_OCC, 8: PUT_340_OCC}}
    assert build_symbol_map(gz) == build_symbol_map(plain)
