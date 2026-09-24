"""Which contract is instrument 1426063843? Nothing on this disk knows.

**The blocker, stated plainly.** The cached OPRA CSVs identify a contract by one
integer and nothing else. There is no symbol column, no strike, no expiry and no
right, because the original pulls did not pass ``map_symbols=true`` and did not
also fetch the ``definition`` schema. 4,982 integers, three sessions, and no way
in this repository to say which of them is ``TSLA260918C00370000``.

**Why this module refuses instead of guessing.** Every shortcut available is a
fabrication with a plausible face:

* *Infer the strike from the price.* An option's premium is a function of
  strike, spot, time and volatility, four unknowns behind one number. Inverting
  it needs the other three, and two of them are the thing being inferred.
* *Infer the expiry from how the price decays.* Same circularity, and it would
  read a quiet contract as long-dated.
* *Assume the identity does not matter.* It does. ``should_exit`` reads the
  expiry twice -- once for the "already expired" guard and once for the DTE
  floor that flattens a short-dated contract half an hour before the bell -- and
  ``trend_favours`` reads the right out of the OCC symbol to decide whether the
  underlying is moving a position's way. A replay that fed those guards a
  convenient constant would be measuring the constant.

So: a replay over unidentified contracts is refused, by
:func:`load_resolver`, with the exact request the operator has to make written
into the error. A parse failure is never a trade, and an unidentified contract
is never a backtest row.

**The seam.** :class:`SymbolResolver` is the one place identity enters. Today
there are two implementations -- one that reads a vendor map off disk and one
that a test supplies by hand -- and every row that leaves the replay carries
:attr:`ContractIdentity.provenance` saying which produced it, so a fixture
identity can never be read back as a vendor one. :func:`tbot.research.intraday_exit_replay.summarise`
refuses to publish a margin at all unless the provenance is ``"vendor_map"``.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

from tbot.data.chain import occ_symbol, parse_occ_symbol
from tbot.research.opra_cache import cache_dir

__all__ = [
    "OPERATOR_REQUEST",
    "SYMBOL_MAP_FILENAME",
    "ContractIdentity",
    "FixtureResolver",
    "JsonMapResolver",
    "SymbolMapMissing",
    "SymbolResolver",
    "build_symbol_map",
    "load_resolver",
]

SYMBOL_MAP_FILENAME = "symbol_map.json"
"""What :class:`JsonMapResolver` looks for, beside the ``*.bin`` slices.

``{"1426063843": "TSLA260918C00370000", ...}`` -- instrument id as a string key
(JSON has no integer keys), OCC symbol as the value, in this repository's one
canonical unpadded spelling. Nothing else is needed: the expiry, right and
strike are all inside the symbol, and :func:`tbot.data.chain.parse_occ_symbol`
is the only thing that takes them out. A map that also carried them separately
would be two answers to one question.
"""

OPERATOR_REQUEST = """\
The replay needs a map from Databento instrument_id to OCC symbol. It is not on
this disk and this process may not buy one: arming TBOT_ALLOW_DATABENTO is a
host action reserved to the operator. Three steps, the first of which is free.

1. PRICE IT. metadata.get_cost delivers no market data and is listed in
   tbot.data.databento.FREE_ENDPOINTS, so this buys nothing:

     python -m tbot.data.databento_cli price \\
       --dataset OPRA.PILLAR --schema definition --symbols TSLA.OPT \\
       --stype-in parent --start 2026-09-11T13:30 --end 2026-09-16T20:00

   A definition pull is one row per contract per session -- about 5,000 rows a
   session against the 1,904,325 a session's cbbo-1m holds -- so it is EXPECTED
   to be a small fraction of what the quote files cost. That expectation has
   NOT been verified, because verifying it meant running the command above and
   this process did not.

2. IF AFFORDABLE, BUY IT. This is the only step that spends:

     TBOT_ALLOW_DATABENTO=1 python -m tbot.data.databento_cli fetch \\
       --dataset OPRA.PILLAR --schema definition --symbols TSLA.OPT \\
       --stype-in parent --start 2026-09-11T13:30 --end 2026-09-16T20:00 \\
       --out ~/.trading-bot/databento_cache/tsla_definitions.csv

3. BUILD THE MAP, which is free and local:

     python scripts/replay_exit_edge.py \\
       --build-map ~/.trading-bot/databento_cache/tsla_definitions.csv

   That writes symbol_map.json beside the quote files, and the replay then runs.

The definition schema is expected to publish `instrument_id` and `raw_symbol`
columns; build_symbol_map reads those two and nothing else, and refuses -- naming
the columns it actually found -- if they are spelled differently, rather than
guessing which column is a symbol.

Until that file exists, this replay reports nothing about contract identity and
no margin is published."""


@dataclass(frozen=True, slots=True)
class ContractIdentity:
    """What an instrument id turns out to be, and who says so."""

    instrument_id: int
    occ_symbol: str
    expiry: dt.date
    right: str                  # "C" | "P"
    strike: float
    provenance: str             # "vendor_map" | "fixture"

    @property
    def root(self) -> str:
        """The underlying root, parsed back out rather than stored twice.

        ``OptionQuote.root`` needs it -- ``is_standard`` reads it to refuse a
        non-100 deliverable -- and a second stored copy is a second answer to
        "what is this contract" that could disagree with the symbol beside it.
        """
        return parse_occ_symbol(self.occ_symbol)[0]

    @classmethod
    def from_symbol(cls, instrument_id: int, symbol: str, *,
                    provenance: str) -> ContractIdentity:
        """Parse an OCC symbol into an identity, or raise.

        ``parse_occ_symbol`` is reused rather than re-written. A second OCC
        parser in this repository would be a second answer to "what does
        ``260918C00370000`` mean", and the two would agree until the day a
        corporate action issued a ``TSLA1`` root.
        """
        root, expiry, right, strike = parse_occ_symbol(symbol)
        return cls(instrument_id=int(instrument_id),
                   occ_symbol=occ_symbol(root, expiry, right, strike),
                   expiry=expiry, right=right, strike=strike,
                   provenance=provenance)


class SymbolMapMissing(RuntimeError):
    """No identity map on disk. Carries :data:`OPERATOR_REQUEST` verbatim."""


@runtime_checkable
class SymbolResolver(Protocol):
    """instrument_id -> contract identity, or ``None``.

    ``None`` means "this id is not in the map", and every caller must drop the
    contract rather than fall back to anything. There is no default identity.
    """

    provenance: str

    def resolve(self, instrument_id: int) -> ContractIdentity | None: ...

    def __len__(self) -> int: ...


@dataclass(frozen=True, slots=True)
class _MappingResolver:
    """Shared body of both resolvers: a dict, and the provenance it carries."""

    _by_id: dict[int, ContractIdentity]
    provenance: str

    def resolve(self, instrument_id: int) -> ContractIdentity | None:
        return self._by_id.get(int(instrument_id))

    def __len__(self) -> int:
        return len(self._by_id)


class JsonMapResolver(_MappingResolver):
    """Identity read from ``symbol_map.json`` in the cache directory.

    ``provenance="vendor_map"``, which is the only provenance a published margin
    is allowed to carry.
    """

    @classmethod
    def from_path(cls, path: Path | str) -> JsonMapResolver:
        raw = json.loads(Path(path).read_text())
        if not isinstance(raw, dict):
            raise ValueError(f"{path}: expected an object of id -> OCC symbol")
        by_id: dict[int, ContractIdentity] = {}
        bad: list[str] = []
        for key, value in raw.items():
            try:
                by_id[int(key)] = ContractIdentity.from_symbol(
                    int(key), str(value), provenance="vendor_map")
            except (TypeError, ValueError):
                bad.append(f"{key}={value!r}")
        if bad:
            # Refused rather than dropped. A map with unreadable rows is a map
            # nobody has checked, and a replay that quietly used the readable
            # 90% would report a sample that is missing whichever contracts the
            # map got wrong -- which is not a random subset.
            raise ValueError(
                f"{path}: {len(bad)} entries are not OCC symbols, "
                f"first few: {', '.join(bad[:3])}")
        return cls(by_id, "vendor_map")


class FixtureResolver(_MappingResolver):
    """Identity supplied by a test. ``provenance="fixture"``, always.

    It exists so the whole pipeline -- loader, ranker, the live ``should_exit``,
    the fill model, the statistics -- can be proved end to end on **real
    recorded quotes**. It cannot be used to publish a margin: the provenance it
    stamps on every row is what
    ``test_a_fixture_identity_is_never_published_as_a_measured_margin`` checks.
    """

    @classmethod
    def from_symbols(cls, mapping: dict[int, str]) -> FixtureResolver:
        return cls({int(k): ContractIdentity.from_symbol(int(k), v,
                                                         provenance="fixture")
                    for k, v in mapping.items()}, "fixture")

    @classmethod
    def arbitrary(cls, instrument_ids: Iterable[int],
                  expiry: dt.date) -> FixtureResolver:
        """Stand-in identity for a set of ids. **A harness, never a measurement.**

        This is how the replay is exercised against the real 226MB sessions
        before any map has been bought: the loader, the funnel, the live
        ``should_exit``, the fill model and the statistics all run on real
        recorded quotes, and the only thing that is made up is which contract
        each integer is.

        The strikes here are a counter and the rights alternate. They are not an
        estimate of anything and no attempt is made to make them plausible --
        a plausible-looking fabrication is worse than an obvious one, because
        somebody eventually reads it as data. What keeps it out of a result is
        not its implausibility but :attr:`ContractIdentity.provenance`, which is
        ``"fixture"`` on every row and which
        :func:`tbot.research.intraday_exit_replay.summarise` refuses to publish
        a statistic off.

        **Implausible, but one-to-one.** The strike was ``300 + i % 200``, so ids
        ``i`` and ``i + 200`` shared a strike and a right and came out as the
        same symbol: a real session's 4,982 ids collapsed onto 200 contracts.
        The replay keys marks and committed dollars by ``occ_symbol``, so about
        25 quote streams overwrote each other under every key and the harness
        exercised a different risk path from the real one. The strike is now
        ``300 + i``, unique per id; the eight-digit OCC field holds it for any
        book under 99,700 ids, about twenty times a session's.
        """
        out: dict[int, str] = {}
        for i, iid in enumerate(sorted(instrument_ids)):
            right = "C" if i % 2 == 0 else "P"
            out[int(iid)] = (f"TSLA{expiry:%y%m%d}{right}"
                             f"{(300 + i) * 1000:08d}")
        return cls.from_symbols(out)


def load_resolver(directory: Path | str | None = None) -> JsonMapResolver:
    """The vendor map, or a refusal naming the request that would produce it.

    Never returns a guess and never returns a partial map silently: the two
    failure modes are "here is the map" and "here is exactly what to buy".
    """
    root = Path(directory) if directory is not None else cache_dir()
    path = root / SYMBOL_MAP_FILENAME
    if not path.is_file():
        raise SymbolMapMissing(
            f"no contract identity for the cached OPRA quotes: {path} does not "
            f"exist.\n\n{OPERATOR_REQUEST}")
    resolver = JsonMapResolver.from_path(path)
    if len(resolver) == 0:
        raise SymbolMapMissing(
            f"{path} maps no instruments.\n\n{OPERATOR_REQUEST}")
    return resolver


def build_symbol_map(definitions_csv: Path | str, *,
                     out: Path | str | None = None) -> dict[int, str]:
    """Turn a Databento ``definition`` CSV into ``symbol_map.json``.

    Step 3 of :data:`OPERATOR_REQUEST`, and the reason that request is a task
    rather than a blocker: the writer that produces this replay's input exists,
    is free, is local, and is tested.

    **Two columns and no guessing.** ``instrument_id`` and ``raw_symbol`` are
    read by name. If either is spelled differently in the file the vendor
    actually returns, this raises and prints every column it did find, because
    the alternative -- picking whichever column looks most like a symbol -- is
    how a map gets built that is wrong for exactly the contracts a corporate
    action has touched. The column names are what the schema is **expected** to
    publish; no file in this schema has been seen by this code, and that is
    stated rather than assumed away.

    OPRA publishes ``raw_symbol`` in the 21-character space-padded OSI form.
    :func:`tbot.data.chain.parse_occ_symbol` already accepts both that and this
    repository's unpadded spelling, and the identity stores the unpadded one, so
    the map cannot introduce a second spelling of a contract -- which would make
    the same option two different contracts everywhere above the adapter.

    A row whose symbol will not parse is refused, not dropped. The same reasoning
    as :meth:`JsonMapResolver.from_path`: an unreadable minority is not a random
    minority.

    **One id, one contract.** The pull spans several sessions, so an honest file
    repeats every id once per session, and that repetition is accepted -- in
    either OSI spelling, since both parse to one canonical symbol. An id defined
    as two *different* contracts is refused, naming both. It used to be kept as
    whichever row came last, silently, and every quote for that id would then
    have been replayed as that contract under ``vendor_map`` provenance. Whether
    OPRA ever reuses an id across sessions has not been verified; if it does, a
    single id -> symbol map is the wrong shape for this replay, and saying so is
    better than publishing a margin built on a coin toss.
    """
    path = Path(definitions_csv)
    mapping: dict[int, str] = {}
    bad: list[str] = []
    conflicts: list[str] = []
    with path.open("r", newline="") as fh:
        reader = csv.DictReader(fh)
        columns = reader.fieldnames or []
        missing = [c for c in ("instrument_id", "raw_symbol") if c not in columns]
        if missing:
            raise ValueError(
                f"{path}: no {', '.join(missing)} column. The columns present "
                f"are: {', '.join(columns) or '(none)'}. This builder reads "
                f"those two by name and refuses to guess which column is a "
                f"symbol.")
        for row in reader:
            raw = (row.get("raw_symbol") or "").strip()
            try:
                iid = int(row["instrument_id"])
                identity = ContractIdentity.from_symbol(
                    iid, raw, provenance="vendor_map")
            except (TypeError, ValueError, KeyError):
                bad.append(f"{row.get('instrument_id')}={raw!r}")
                continue
            prev = mapping.setdefault(iid, identity.occ_symbol)
            if prev != identity.occ_symbol:
                conflicts.append(
                    f"{iid} is both {prev} and {identity.occ_symbol}")
    if bad:
        raise ValueError(
            f"{path}: {len(bad)} rows carry a raw_symbol that is not an OCC "
            f"symbol, first few: {', '.join(bad[:3])}")
    if conflicts:
        raise ValueError(
            f"{path}: {len(conflicts)} rows define an instrument_id already "
            f"defined as a different contract, first few: "
            f"{'; '.join(conflicts[:3])}. No map was written: which one a "
            f"quote belongs to is not something this builder will pick.")
    if not mapping:
        raise ValueError(f"{path}: no rows; nothing to map")
    if out is not None:
        Path(out).write_text(json.dumps({str(k): v for k, v in
                                         sorted(mapping.items())}, indent=1))
    return mapping
