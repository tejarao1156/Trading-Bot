"""The prompt scrub listed every credential except the trading venue's.

`_build_agents` hands the OpenRouter client an exact-value scrub list, under a
comment that says "every configured credential is scrubbed from every prompt".
The list held the Alpaca pair, the Supabase service key and DB URL, and the
OpenRouter key. It did not hold `WEBULL_APP_KEY`, `WEBULL_APP_SECRET`,
`WEBULL_ACCOUNT_ID`, or the market-data pair `WEBULL_DATA_APP_KEY` /
`WEBULL_DATA_APP_SECRET` -- the credentials of the venue this desk trades at --
and none of the pattern shapes in `llm/client.py` (sk-, PK..., JWT,
postgres://, email) matches a plain alphanumeric key. Free tiers train on their
inputs, so every prompt is public: a venue credential reaching one through an
exception string or a context field would have gone out verbatim.

No path from a Webull secret to a prompt was traced today; this is the
defence-in-depth the comment already claimed. Both directions: every venue
credential is scrubbed, and a short non-secret value such as a region code is
not, because scrubbing "us" out of a prompt would mangle every sentence in it.
"""
from tbot.llm.client import redact

SECRETS = {
    "WEBULL_APP_KEY": "wbAppKey0123456789abcdefABCDEF",
    "WEBULL_APP_SECRET": "wbAppSecret9876543210zyxwvuZYXW",
    "WEBULL_ACCOUNT_ID": "ACCT7766554433",
    "WEBULL_DATA_APP_KEY": "wbDataKey1122334455667788",
    "WEBULL_DATA_APP_SECRET": "wbDataSecret99887766554433",
}


def _client_secrets(tmp_path, monkeypatch, extra=None) -> tuple[str, ...]:
    from tbot.app import _build_agents
    from tbot.config import load_config

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-test-key-not-used")
    monkeypatch.setattr("tbot.llm.catalog.fetch_free_models", lambda **kw: None)
    for name, value in {**SECRETS, **(extra or {})}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("WEBULL_REGION", "us")
    cfg = {**load_config(env={}), "data_dir": str(tmp_path)}
    panel, closers = _build_agents(cfg)
    try:
        assert panel is not None, "the agent layer did not build"
        client = closers[0].__self__
        return tuple(client.secrets)
    finally:
        for close in closers:
            close()


def test_the_trading_venues_credentials_were_not_scrubbed_from_prompts(
        tmp_path, monkeypatch):
    secrets = _client_secrets(tmp_path, monkeypatch)
    for name, value in SECRETS.items():
        assert value in secrets, f"{name} is not on the prompt scrub list"
    prompt = ("headline: Tesla recall; context: "
              + "; ".join(f"{k}={v}" for k, v in SECRETS.items()))
    scrubbed = redact(prompt, secrets)
    for name, value in SECRETS.items():
        assert value not in scrubbed, f"{name} reached the prompt verbatim"


# Short settings whose NAMES look like credentials. The prefix-and-word match
# in `_prompt_secrets` picks every one of them up (TOKEN, ACCOUNT), so the only
# thing keeping them off the scrub list is the length floor. A region code such
# as WEBULL_REGION=us never reaches that floor -- its name carries no credential
# word -- which is why checking "us" alone passed with the floor deleted.
SHORT_CREDENTIAL_NAMED = {
    "WEBULL_TOKEN_TTL_DAYS": "15",
    "WEBULL_ACCOUNT_TYPE": "cash",
}


def test_a_short_non_secret_setting_is_not_scrubbed_from_every_sentence(
        tmp_path, monkeypatch):
    secrets = _client_secrets(tmp_path, monkeypatch, SHORT_CREDENTIAL_NAMED)
    for name, value in {**SHORT_CREDENTIAL_NAMED, "WEBULL_REGION": "us"}.items():
        assert value not in secrets, (
            f"{name}={value!r} was put on the scrub list; exact-value scrubbing "
            f"would cut {value!r} out of every prompt that says it")
    # The floor did not cost a real credential its place on the list.
    for name, value in SECRETS.items():
        assert value in secrets, f"{name} fell off the scrub list"
