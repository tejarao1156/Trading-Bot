"""The one thing the cached quotes cannot say: which contract this is.

4,982 integers and no symbol column, because the original pulls did not ask for
one. Every test here is about refusing rather than filling the gap in.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest

from tbot.research.opra_symbols import (
    OPERATOR_REQUEST,
    SYMBOL_MAP_FILENAME,
    ContractIdentity,
    FixtureResolver,
    JsonMapResolver,
    SymbolMapMissing,
    build_symbol_map,
    load_resolver,
)


def test_a_missing_symbol_map_refuses_and_names_the_request_that_would_fix_it(
        tmp_path):
    """The failure has to be actionable, not just loud.

    An error saying "cannot resolve instrument ids" leaves the operator with a
    research run that does not work and no idea what to buy. The message
    carries the dataset, the schema, the symbol, the window and the file to
    write, because that is the difference between a blocker and a task.
    """
    with pytest.raises(SymbolMapMissing) as caught:
        load_resolver(tmp_path)
    message = str(caught.value)
    assert SYMBOL_MAP_FILENAME in message
    for needed in ("OPRA.PILLAR", "definition", "raw_symbol", "TSLA.OPT",
                   "2026-09-11", "2026-09-16", "TBOT_ALLOW_DATABENTO",
                   "databento_cli", "--build-map", "FREE_ENDPOINTS"):
        assert needed in message, f"the request does not say {needed!r}"
    assert OPERATOR_REQUEST in message


def test_an_empty_symbol_map_is_the_same_refusal_as_no_map_at_all(tmp_path):
    (tmp_path / SYMBOL_MAP_FILENAME).write_text("{}")
    with pytest.raises(SymbolMapMissing):
        load_resolver(tmp_path)


def test_a_half_readable_map_is_refused_rather_than_partly_used(tmp_path):
    """Dropping the unreadable rows silently would drop a biased subset.

    Whatever the map got wrong is not a random sample of the book -- it is
    whatever the vendor spells unusually, which is exactly the contracts a
    corporate action has touched. A sample missing those is not a smaller
    sample, it is a different one.
    """
    (tmp_path / SYMBOL_MAP_FILENAME).write_text(json.dumps({
        "1": "TSLA260918C00370000",
        "2": "not-an-occ-symbol",
    }))
    with pytest.raises(ValueError, match="not OCC symbols"):
        load_resolver(tmp_path)


def test_a_vendor_map_resolves_to_an_identity_that_says_where_it_came_from(
        tmp_path):
    (tmp_path / SYMBOL_MAP_FILENAME).write_text(json.dumps({
        "1426063843": "TSLA260918C00370000"}))
    resolver = load_resolver(tmp_path)
    identity = resolver.resolve(1426063843)
    assert identity is not None
    assert identity.provenance == "vendor_map"
    assert identity.expiry == dt.date(2026, 9, 18)
    assert identity.right == "C"
    assert identity.strike == pytest.approx(370.0)
    assert identity.occ_symbol == "TSLA260918C00370000"
    assert len(resolver) == 1


def test_an_unknown_instrument_id_resolves_to_none_and_never_to_a_default():
    """There is no default identity, and a resolver that invented one would
    put every unmapped contract into the sample under one expiry."""
    resolver = FixtureResolver.from_symbols({1: "TSLA260918C00370000"})
    assert resolver.resolve(1) is not None
    assert resolver.resolve(2) is None
    assert resolver.resolve(0) is None


def test_a_fixture_identity_never_claims_to_be_a_vendor_one():
    resolver = FixtureResolver.from_symbols({1: "TSLA260918P00340000"})
    assert resolver.provenance == "fixture"
    assert resolver.resolve(1).provenance == "fixture"
    assert JsonMapResolver({}, "vendor_map").provenance == "vendor_map"


def test_the_strike_is_never_guessed_from_a_price():
    """Recorded here as an executable statement of the rule.

    Inverting a premium for a strike needs spot, time and volatility, two of
    which are the thing being inferred. There is no constructor on this class
    that takes a price, and adding one is what this test forbids.
    """
    fields = ContractIdentity.__dataclass_fields__
    assert "price" not in fields and "premium" not in fields
    constructors = [name for name in dir(ContractIdentity)
                    if name.startswith("from_")]
    assert constructors == ["from_symbol"]


# -------------------------------------------------------- the map the operator builds
DEFINITION_HEADER = ("ts_recv,ts_event,rtype,publisher_id,instrument_id,"
                     "raw_symbol,expiration,strike_price,instrument_class")


def _definitions(tmp_path, rows):
    path = tmp_path / "defs.csv"
    path.write_text(DEFINITION_HEADER + "\n" + "\n".join(rows) + "\n")
    return path


def test_the_operator_command_in_the_refusal_actually_builds_a_usable_map(tmp_path):
    """The refusal is only a task if its last step works.

    A message naming a command nobody has run is a blocker with better prose, so
    step 3 of OPERATOR_REQUEST is exercised here against the definition rows the
    vendor is expected to return -- including the 21-character space-padded OSI
    spelling OPRA publishes, which must come back as this repository's one
    canonical unpadded form.
    """
    path = _definitions(tmp_path, [
        "1,2,19,30,1426063843,TSLA  260918C00370000,2026-09-18,370000000000,C",
        "1,2,19,30,1426090135,TSLA260918P00340000,2026-09-18,340000000000,P",
    ])
    out = tmp_path / SYMBOL_MAP_FILENAME
    mapping = build_symbol_map(path, out=out)
    assert mapping == {1426063843: "TSLA260918C00370000",
                       1426090135: "TSLA260918P00340000"}

    resolver = load_resolver(tmp_path)          # the replay's own entry point
    assert resolver.resolve(1426063843).right == "C"
    assert resolver.provenance == "vendor_map"


def test_a_definition_file_with_different_column_names_is_refused_not_guessed_at(
        tmp_path):
    """No file in this schema has ever been seen by this code.

    So the builder reads two columns by name and says what it found when they
    are absent. Picking "whichever column looks like a symbol" is how a map gets
    built that is wrong for exactly the contracts a corporate action touched.
    """
    path = tmp_path / "defs.csv"
    path.write_text("instrument_id,symbol,expiry\n1,TSLA260918C00370000,x\n")
    with pytest.raises(ValueError) as caught:
        build_symbol_map(path)
    assert "raw_symbol" in str(caught.value)
    assert "symbol" in str(caught.value)        # it names what it did find


def test_an_unparseable_row_refuses_the_whole_map_rather_than_dropping_it(tmp_path):
    path = _definitions(tmp_path, [
        "1,2,19,30,1,TSLA  260918C00370000,2026-09-18,370000000000,C",
        "1,2,19,30,2,SPX WEEKLY GARBAGE,2026-09-18,340000000000,P",
    ])
    with pytest.raises(ValueError, match=r"not an OCC symbol"):
        build_symbol_map(path)


def test_the_pipeline_harness_identity_can_never_pass_for_a_bought_one():
    """``FixtureResolver.arbitrary`` exists so the replay can be run against the
    real 226MB sessions before any map is bought.

    The strikes are a counter and the rights alternate; none of it is an
    estimate of anything. What keeps it out of a result is the provenance it
    stamps, which is checked here and refused in ``summarise``.
    """
    resolver = FixtureResolver.arbitrary([9, 7, 5], dt.date(2026, 9, 18))
    assert resolver.provenance == "fixture"
    assert len(resolver) == 3
    identities = [resolver.resolve(i) for i in (5, 7, 9)]
    assert {i.provenance for i in identities} == {"fixture"}
    assert {i.right for i in identities} == {"C", "P"}
    assert all(i.expiry == dt.date(2026, 9, 18) for i in identities)
    assert resolver.resolve(11) is None


# ------------------------------------------ W6-5: identity must be one-to-one
def test_an_instrument_id_defined_as_two_contracts_was_kept_as_whichever_came_last(
        tmp_path):
    """The definition pull spans five sessions, so one id appears many times.

    ``mapping[iid] = symbol`` kept the last spelling it saw with no error, so a
    file in which one integer was defined as a 370 call on one day and a 340 put
    on another built a map anyway -- and every quote for that id would have been
    replayed as whichever contract happened to be written last, under provenance
    ``vendor_map``, the one provenance ``summarise`` publishes. The builder
    already refused rows it could not parse; a row it can parse that contradicts
    another is no better, and is refused the same way, naming both answers.
    """
    path = _definitions(tmp_path, [
        "1,2,19,30,1426063843,TSLA  260918C00370000,2026-09-18,370000000000,C",
        "1,2,19,30,1426063843,TSLA  260918P00340000,2026-09-18,340000000000,P",
    ])
    out = tmp_path / SYMBOL_MAP_FILENAME
    with pytest.raises(ValueError) as caught:
        build_symbol_map(path, out=out)
    message = str(caught.value)
    assert "1426063843" in message
    assert "TSLA260918C00370000" in message
    assert "TSLA260918P00340000" in message
    assert not out.exists(), "a contradictory map was written anyway"


def test_the_same_contract_defined_once_per_session_still_builds_its_map(tmp_path):
    """Requirement zero for the guard above: repetition is not contradiction.

    A definition pull is one row per contract per session, so an honest file
    carries every id once for each session it spans -- and OPRA's padded OSI
    spelling beside the unpadded one is the same contract, not two. None of that
    may be refused, or the operator's step 3 fails on exactly the file step 2
    buys.
    """
    path = _definitions(tmp_path, [
        "1,2,19,30,1426063843,TSLA  260918C00370000,2026-09-18,370000000000,C",
        "1,2,19,30,1426090135,TSLA  260918P00340000,2026-09-18,340000000000,P",
        "1,2,19,30,1426063843,TSLA  260918C00370000,2026-09-18,370000000000,C",
        "1,2,19,30,1426090135,TSLA260918P00340000,2026-09-18,340000000000,P",
        "1,2,19,30,1426063843,TSLA260918C00370000,2026-09-18,370000000000,C",
    ])
    mapping = build_symbol_map(path, out=tmp_path / SYMBOL_MAP_FILENAME)
    assert mapping == {1426063843: "TSLA260918C00370000",
                       1426090135: "TSLA260918P00340000"}
    assert len(load_resolver(tmp_path)) == 2


def test_the_harness_identity_folded_every_two_hundredth_id_onto_one_contract():
    """``strike = 300 + i % 200`` with rights alternating on ``i % 2``.

    Ids ``i`` and ``i + 200`` shared both, so a real session's 4,982 ids came
    out as 200 symbols -- about 25 instruments behind every key. The replay
    keys marks and committed dollars by ``occ_symbol``, so the pipeline proof
    was exercising a book in which 25 different quote streams overwrote each
    other: a different risk path from the one it exists to prove. Made-up
    identity may be implausible; it may not be non-injective.
    """
    ids = range(1_426_000_000, 1_426_000_000 + 4_982)
    resolver = FixtureResolver.arbitrary(ids, dt.date(2026, 9, 25))
    symbols = {resolver.resolve(i).occ_symbol for i in ids}
    assert len(resolver) == 4_982
    assert len(symbols) == 4_982, (
        f"{4_982 - len(symbols)} ids share a made-up contract with another id")
    assert {resolver.resolve(i).provenance for i in ids} == {"fixture"}
