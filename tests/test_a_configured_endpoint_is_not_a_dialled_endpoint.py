"""The value in ``.env`` is not the host that gets dialled, and nothing said so.

**The mistake, measured on 2026-09-19.** ``.env`` line 43 reads::

    WEBULL_DATA_ENDPOINT=api.webull.com      # only if y

``load_dotenv`` (``storage/postgres.py``) strips whitespace and quotes and does
not strip an inline comment, so ``WebullQuotes.from_env`` received the literal
31-character string ``'api.webull.com      # only if y'``. Handing the URL the
SDK builds from that to ``requests``' own parser gives::

    https://api.webull.com%20%20%20%20%20%20/#%20only%20if%20y/api/...

-- the spaces land in the *host*, which is why the live failure read
``Failed to resolve 'api.webull.com%20%20%20%20%20%20'``: once a cycle, caught
and logged as "snapshot failed", with nothing naming the cause.

**Two wrong fixes are guarded here, because both are tempting.**

*Teaching ``load_dotenv`` to strip everything after a ``#``* would corrupt any
secret containing one -- and that file holds API keys and a database password.
``a#b`` would silently become ``a``: silent, security-relevant, and worse than
the bug it fixes. ``test_a_dotenv_value_containing_a_hash_is_never_truncated``
pins the property any safe implementation must keep, and fails the naive one.

*Falling back to the sandbox default* when the configured host is unusable
would read a different venue from the one the operator configured, under a
provenance string (``webull_quotes``) that names neither.
``test_a_refused_endpoint_does_not_silently_become_the_sandbox_default`` pins
that. Unknown is not zero; a misconfigured venue is not the default venue.

**None of this makes the source work.** The binding blocker is the credential:
``api.webull.com`` and ``api.sandbox.webull.com`` both answered
``{"error_code":"UNAUTHORIZED","http_status":401}`` to the ``WEBULL_DATA_*``
pair (measured by a prior session, not re-run here -- it would cost a request
to a venue). This turns "cannot resolve" into "401", which is a better error
and not a working source.
"""
import logging
import os
import pathlib
import sys
import types

import pytest

from tbot.data.webull_quotes import (
    ARM_KEY,
    DEFAULT_DATA_ENDPOINT,
    WebullQuotes,
    endpoint_problem,
)
from tbot.storage.postgres import load_dotenv

# Byte-for-byte what `load_dotenv`'s own parse returns for `.env` line 43 on
# the operator's machine, re-measured 2026-09-19. Kept verbatim: a test written
# against a tidied-up version of the value is a test against a bug nobody had.
LIVE_BAD_ENDPOINT = "api.webull.com      # only if y"

ARMED = {
    ARM_KEY: "1",
    "WEBULL_DATA_APP_KEY": "k",
    "WEBULL_DATA_APP_SECRET": "s",
}


# --------------------------------------- the SDK's loggers leave this file as they came
def _sdk_logger_names() -> list[str]:
    """``webull`` and every ``webull.*`` logger that exists now."""
    return sorted({"webull", *(n for n in list(logging.root.manager.loggerDict)
                               if n.startswith("webull."))})


def _sdk_logger_state() -> dict:
    out = {}
    for name in _sdk_logger_names():
        lg = logging.getLogger(name)
        out[name] = (lg.level, lg.propagate, lg.disabled, list(lg.handlers))
    return out


@pytest.fixture(scope="module", autouse=True)
def _what_the_sdk_loggers_were_when_this_file_began():
    """The state of the SDK's loggers when this file's first test starts, for the witness at
    the end of the file. Module scope: it is taken before any function-scoped fixture runs."""
    return _sdk_logger_state()


@pytest.fixture(autouse=True)
def _the_sdk_loggers_leave_each_test_as_they_came():
    """``test_a_clean_endpoint_is_dialled_exactly_as_it_was_configured`` builds the reader's
    client, and the reader's ``_silence_sdk_logging`` sets the ``webull`` logger to CRITICAL with
    ``propagate = False`` -- process-global state, never put back. Measured by the
    FINAL-INTEGRATION verifier (14 Oct 2026): run before
    ``test_webull_stream_probe.py::test_the_real_client_was_built_with_retries_or_logging_on``
    it left that test comparing a handler list that pytest's own capture handlers (attached to
    every non-propagating logger) had changed. The probe test was made order-independent; the
    leak itself stayed. This puts the SDK's loggers back after EVERY test of this file: level,
    propagation, ``disabled`` and the handlers that are not pytest's own (pytest attaches and
    removes its capture handlers itself at each phase). A logger created inside the test goes
    back to the defaults a new logger has."""
    before = _sdk_logger_state()
    yield
    for name in _sdk_logger_names():
        lg = logging.getLogger(name)
        level, propagate, disabled, handlers = before.get(
            name, (logging.NOTSET, True, False, None))
        lg.setLevel(level)
        lg.propagate = propagate
        lg.disabled = disabled
        if handlers is None:
            continue
        mine = [h for h in handlers if not type(h).__module__.startswith("_pytest")]
        for handler in list(lg.handlers):
            if handler not in mine and not type(handler).__module__.startswith("_pytest"):
                lg.removeHandler(handler)
        for handler in mine:
            if handler not in lg.handlers:
                lg.addHandler(handler)


# --------------------------------------------------------------- the trap
def test_a_dotenv_inline_comment_is_refused_as_an_endpoint_not_dialled(caplog):
    """The exact live value, refused, with the operator told why and how."""
    assert len(LIVE_BAD_ENDPOINT) == 31, "the fixture drifted from the file"

    with caplog.at_level(logging.ERROR):
        built = WebullQuotes.from_env(
            {**ARMED, "WEBULL_DATA_ENDPOINT": LIVE_BAD_ENDPOINT})

    assert built is None, "a string with a comment in it was accepted as a host"

    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert errors, "the source disarmed itself and said nothing"
    said = errors[0].getMessage()
    assert "WEBULL_DATA_ENDPOINT" in said, (
        "the log does not name the variable the operator has to edit")
    assert "#" in said, "the log does not name the character that broke it"
    assert LIVE_BAD_ENDPOINT in said, (
        "the log does not show the value that was read, so the operator "
        "cannot see that the comment is part of it")


def test_a_refused_endpoint_does_not_silently_become_the_sandbox_default():
    """The wrong fix: fall back to the default and carry on.

    The operator typed a *production* host. Answering with sandbox quotes
    labelled ``webull_quotes`` would be a book from a venue nobody configured,
    under a provenance string that cannot tell the two apart -- and this
    repository has already paid for "never mix sources inside one snapshot".
    """
    for bad in (LIVE_BAD_ENDPOINT,
                "api.webull.com # prod",
                "api webull com",
                "#api.webull.com",
                "api.webull.com\tprod",
                "api.webull.com\x01"):
        built = WebullQuotes.from_env({**ARMED, "WEBULL_DATA_ENDPOINT": bad})
        assert built is None, (
            f"{bad!r} built a reader; if it silently used "
            f"{DEFAULT_DATA_ENDPOINT!r} the book would name the wrong venue")


def test_an_absent_endpoint_is_still_the_documented_default_not_a_refusal():
    """Absent means "use the documented default", and surrounding whitespace is
    a typo the existing ``.strip()`` already repairs. The refusal must not
    spread to either -- that would disarm working configurations in the name of
    fixing a broken one."""
    built = WebullQuotes.from_env(dict(ARMED))
    assert built is not None
    assert built._endpoint == DEFAULT_DATA_ENDPOINT

    built = WebullQuotes.from_env({**ARMED, "WEBULL_DATA_ENDPOINT": "   "})
    assert built is not None, "whitespace-only is absent, not malformed"
    assert built._endpoint == DEFAULT_DATA_ENDPOINT

    built = WebullQuotes.from_env(
        {**ARMED, "WEBULL_DATA_ENDPOINT": "  api.webull.com \t"})
    assert built is not None, "a trailing space is stripped, as it always was"
    assert built._endpoint == "api.webull.com"


def test_a_malformed_endpoint_never_raises_out_of_from_env():
    """A cycle never raises. ``app.build`` calls this with no try/except around
    it, so a refusal that threw would stop the bot from starting -- trading the
    bug for a worse one."""
    for bad in (LIVE_BAD_ENDPOINT, "\x00", "a b", "#", "\n", "", "   "):
        WebullQuotes.from_env({**ARMED, "WEBULL_DATA_ENDPOINT": bad})


def test_the_reason_names_the_character_rather_than_saying_invalid():
    """"Invalid" sends an operator hunting. The live value fails two rules at
    once and the one reported must be the actionable one."""
    assert "#" in endpoint_problem(LIVE_BAD_ENDPOINT)
    assert endpoint_problem("api.webull.com ") == "it contains whitespace"
    assert endpoint_problem("") == "it is empty"
    assert endpoint_problem("api.webull.com\x01") == \
        "it contains a control character"
    # Narrow on purpose. `webull/core/http/response.py` prefixes `https://`
    # only when the host does not already carry a scheme, so a scheme is a
    # configuration the SDK accepts verbatim (MEASURED in its source) and
    # refusing it here would delete a working source. A port is untested and
    # left to fail at the vendor, where the answer is real.
    assert endpoint_problem("api.webull.com") is None
    assert endpoint_problem("api.sandbox.webull.com") is None
    assert endpoint_problem("https://api.webull.com") is None
    assert endpoint_problem("api.webull.com:443") is None


# -------------------------------------------------------- the dialled host
def _fake_sdk(monkeypatch) -> dict:
    """Stand in for the SDK so the test can watch which host the client is
    actually pointed at, without constructing the real one."""
    seen: dict = {}

    class ApiClient:
        def __init__(self, key, secret, region, connect_timeout=None,
                     timeout=None, auto_retry=None):
            # `auto_retry` accepted (G1, `docs/audit/DESIGN-webull-primary-
            # chain.md` §6/F8): the real constructor call now pins it to
            # `False` explicitly rather than leaving it to the SDK's own
            # default, and this fake has to accept the same keyword the real
            # one is called with or every test using it breaks on a change
            # this file never made.
            seen["credentials"] = (key, secret, region)
            seen["auto_retry"] = auto_retry

        def add_endpoint(self, region, endpoint):
            seen["dialled"] = (region, endpoint)

    class DataClient:
        def __init__(self, client):
            self.option_market_data = object()

    for name in ("webull", "webull.core", "webull.data"):
        pkg = types.ModuleType(name)
        pkg.__path__ = []                        # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, name, pkg)
    core = types.ModuleType("webull.core.client")
    core.ApiClient = ApiClient                   # type: ignore[attr-defined]
    data = types.ModuleType("webull.data.data_client")
    data.DataClient = DataClient                 # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "webull.core.client", core)
    monkeypatch.setitem(sys.modules, "webull.data.data_client", data)
    return seen


def test_a_clean_endpoint_is_dialled_exactly_as_it_was_configured(monkeypatch):
    """The other half of the fix, and the half that proves the value is
    load-bearing: what ``from_env`` accepts is what ``add_endpoint`` receives,
    unedited. A validator that rejected the bad value and then quietly rewrote
    the good one would be a second bug wearing the first one's test.
    """
    seen = _fake_sdk(monkeypatch)
    built = WebullQuotes.from_env(
        {**ARMED, "WEBULL_DATA_ENDPOINT": "api.webull.com"})
    assert built is not None
    built._client()
    assert seen["dialled"] == ("us", "api.webull.com")


def test_a_script_building_the_reader_directly_is_refused_at_construction():
    """``scripts/compare_webull_chain.py`` reads the environment itself and
    calls the constructor. It must not learn about a malformed host from a DNS
    error either."""
    with pytest.raises(ValueError) as exc:
        WebullQuotes(app_key="k", app_secret="s", endpoint=LIVE_BAD_ENDPOINT)
    assert "hostname" in str(exc.value)


# ---------------------------------------------------- the cycle's own guard
def test_a_refused_endpoint_leaves_the_cycle_with_no_supplement_not_a_crash():
    """Trace the call path rather than trusting it.

    ``app.build`` assigns ``WebullQuotes.from_env(env)`` into
    ``measured_quotes``, and ``_measure_quotes`` returns the snapshot untouched
    when that is ``None``. That is what makes the refusal safe: the degraded
    mode is "no sizes this cycle", never "no chain". If either half moves, this
    fails the build rather than waiting for someone to re-read it.
    """
    src = pathlib.Path("src/tbot/app.py").read_text()
    assert "WebullQuotes.from_env(" in src, (
        "nothing builds the quotes reader from the environment any more -- "
        "the refusal in from_env is no longer on the cycle's path")
    assert "measured_quotes is None" in src, (
        "the cycle no longer guards on a missing quotes reader, so a refused "
        "endpoint would reach the overlay as None")


# --------------------------------------------- the fix that must not be made
def test_a_dotenv_value_containing_a_hash_is_never_truncated(tmp_path):
    """The dangerous fix, pinned so it cannot arrive later.

    Stripping everything after a ``#`` would silently truncate a secret --
    ``a#b`` to ``a`` -- in a file that holds API keys and a database password.
    A wrong credential fails as an authentication error, days later, nowhere
    near the line that caused it.

    This asserts the two properties any correct implementation must keep, and
    **not** today's exact behaviour: the conventional dotenv rule (strip a
    comment only when it is preceded by whitespace *and* the value is not
    quoted) passes this unchanged. The naive one fails both assertions.
    """
    keys = ("TBOT_T11_HASH_IN_SECRET", "TBOT_T11_QUOTED_SECRET")
    f = tmp_path / ".env"
    f.write_text(f'{keys[0]}=pa$$w0rd#1\n{keys[1]}="pa$$ w0rd #1"\n')
    try:
        for k in keys:
            os.environ.pop(k, None)
        assert load_dotenv(f) == 2
        assert os.environ[keys[0]] == "pa$$w0rd#1", (
            "a '#' with no whitespace before it is never a comment; "
            "truncating here silently corrupts a credential")
        assert os.environ[keys[1]] == "pa$$ w0rd #1", (
            "a quoted value is literal to its closing quote")
    finally:
        for k in keys:
            os.environ.pop(k, None)


# ------------------------------------------------ the witness: nothing leaves this file
def test_the_clean_endpoint_test_left_the_webull_logger_silenced_for_every_later_test(
        _what_the_sdk_loggers_were_when_this_file_began):
    """The named mistake: ``test_a_clean_endpoint_is_dialled_exactly_as_it_was_configured`` set
    the ``webull`` logger to CRITICAL and cut it off from the root, and nothing put it back, so
    every test file that sorts after this one met a silenced SDK logger.

    Defined LAST, so by the file's own order it runs after the test above. It compares the SDK's
    loggers with what they were when this file's first test began (not with a hard-coded
    default: another file may have left them in a state of its own, and that is not this
    file's to judge). Run alone it passes trivially; run as a file it fails the day the
    restore fixture above stops restoring."""
    began = _what_the_sdk_loggers_were_when_this_file_began
    now = _sdk_logger_state()

    def own(handlers):
        return [h for h in handlers if not type(h).__module__.startswith("_pytest")]

    for name, (level, propagate, disabled, handlers) in now.items():
        was = began.get(name, (logging.NOTSET, True, False, []))
        assert (level, propagate, disabled) == was[:3], (
            f"{name}: level/propagate/disabled are {(level, propagate, disabled)}, "
            f"this file found {was[:3]}")
        assert own(handlers) == own(was[3]), f"{name}: handlers differ from what this file found"
