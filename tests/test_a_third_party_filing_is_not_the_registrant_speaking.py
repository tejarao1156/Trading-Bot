"""Sharing a CIK is not the same as being the company.

Everything from ``sec_edgar`` inherits reliability 1.00 **and** corroboration
1.00, because the source is tier one. The obvious way to widen the old
``type=8-K`` feed is to drop the form filter entirely, and that is the mistake
this file is named after: it would hand a hedge fund's SCHEDULE 13G and an
activist's PX14A6G the score reserved for "the registrant said this".

Measured on data.sec.gov, the 365 days to 2026-09-20 -- 91 filings under
Tesla's CIK:

    DEFA14A         31   Tesla's, but proxy boilerplate around one meeting
    4               17   individual insiders
    PX14A6G         11   THIRD PARTY activist solicitations
    144             10   individual insiders' proposed sales
    8-K              9   <- the registrant, saying something new
    SCHEDULE 13G/A   4   institutional holders
    10-Q             3   <-
    S-8              2
    SD, 10-K, 10-K/A, SCHEDULE 13G  1 each

Dropping the filter takes the tier-one item count from 9 to 91 a year. Every
one of the extra 82 would be scored as Tesla speaking.
"""
from tbot.data.sources import SEC_FORMS, parse_sec_submissions

# One filing of each form, with the real form strings EDGAR emits.
FORMS = ["8-K", "10-Q", "10-K", "10-K/A", "DEFA14A", "4", "PX14A6G", "144",
         "SCHEDULE 13G", "SCHEDULE 13G/A", "S-8", "SD", "425", "SC 13D/A"]


def _payload(forms):
    def col(name, values):
        joined = ",".join(f'"{v}"' for v in values)
        return f'"{name}":[{joined}]'

    n = len(forms)
    body = "{" + ",".join([
        '"cik":"0001318605"', '"name":"Tesla, Inc."', '"tickers":["TSLA"]',
        '"filings":{"recent":{' + ",".join([
            col("accessionNumber", [f"0001628280-26-{i:06d}" for i in range(n)]),
            col("acceptanceDateTime",
                [f"2026-07-{i + 1:02d}T20:35:52.000Z" for i in range(n)]),
            col("form", forms),
            col("items", [""] * n),
            col("primaryDocument", [f"doc{i}.htm" for i in range(n)]),
        ]) + "}}",
    ]) + "}"
    return body.encode()


def test_a_third_party_solicitation_is_not_given_the_registrants_reliability():
    """PX14A6G, 13G and insider forms must not reach the scorer at all."""
    items = parse_sec_submissions(_payload(FORMS))
    kept = {i.title.split(" - ")[0] for i in items}
    assert kept == set(SEC_FORMS), (
        f"kept {sorted(kept)}; anything outside {sorted(SEC_FORMS)} is scored "
        f"as the registrant speaking when it is not")

    for laundered in ("PX14A6G", "SCHEDULE 13G", "SCHEDULE 13G/A", "4", "144",
                      "DEFA14A", "S-8", "SD", "425", "SC 13D/A"):
        assert not any(i.title.startswith(laundered + " ") for i in items), (
            f"{laundered} reached the news list at reliability 1.00 and "
            f"corroboration 1.00")


def test_the_amended_annual_report_is_kept_and_the_amended_13g_is_not():
    """The "/A" suffix is part of the form, so matching is exact, not prefix.

    A ``startswith`` or a stripped-suffix match would let SCHEDULE 13G/A
    through on the strength of 10-K/A being allowed.
    """
    items = parse_sec_submissions(_payload(["10-K/A", "SCHEDULE 13G/A"]))
    assert len(items) == 1
    assert items[0].title.startswith("10-K/A - Tesla, Inc. (TSLA)")


def test_the_eight_k_items_are_named_only_where_the_name_was_verified():
    """Unmapped item codes render as numbers rather than as invented labels.

    Tesla has used 13 item codes; two of them could not be read back out of a
    filing, so they have no entry. An honest number beats a plausible label.
    """
    body = _payload(["8-K"]).replace(b'"items":[""]', b'"items":["2.02,3.02"]')
    title = parse_sec_submissions(body)[0].title
    assert "Results of Operations and Financial Condition" in title, (
        "2.02 was read out of Tesla's own filings and must be named")
    assert "Item 3.02" in title, (
        "3.02 could not be verified, so it must appear as its code and never "
        "as a guess at its heading")
