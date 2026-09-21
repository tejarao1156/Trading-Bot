"""The header was missing. The cache was not.

The ir_tesla spec note concluded::

    No Age header appeared on any of the twelve requests made two minutes
    apart, so no shared cache was observed holding it.

The first clause is true and the inference from it is wrong. There is no
standard ``Age`` header on this feed. Every other cache header is there, and
they were in the same responses the whole time. Measured 2026-09-21, five
requests twelve seconds apart with the declared user agent::

    Cache-Control: max-age=3600, public
    X-TZLA-EDGE-Cache-Hit: Hit        (4 of 5; the fifth was a miss)
    X-TZLA-EDGE-Cache-Hits: 1
    X-TZLA-EDGE-Age: 3600.000
    X-TZLA-EDGE-WAS-304: true
    X-Drupal-Cache: HIT
    X-Varnish: 659635598 661888769

So a shared cache **was** observable and is holding this feed. "No ``Age``
header" is a statement about one header name, not about the infrastructure, and
reading absence of evidence as evidence of absence is the same mistake as
"unknown is not zero" wearing different clothes.

**What the numbers do and do not support.** ``X-TZLA-EDGE-Age`` read 3600.000
unchanged across all five requests, so it is a configured value, not the
object's live age, and it cannot be used to date the body. One of the five
landed on a second edge node (``...vr004`` rather than ``...vr002``) as a miss,
so the fleet is not one cache. ``X-TZLA-EDGE-WAS-304: true`` on the hits says
the edge revalidates upstream rather than serving blind for an hour.

**And the number that still is not measured**: how long a new press release
takes to cross that edge. ``Last-Modified`` did not move across any
measurement, so the feed's own regeneration cadence is unknown too. Against a
``max-age=3600`` cache, the spec's 60-second poll floor may buy nothing at all,
and until a live publication is watched -- the next is the Q3 production and
deliveries release -- nobody can say otherwise. That is the honest position and
this test exists to keep the note holding it.
"""
import pytest

from tbot.data.sources import NEWS_SOURCES

SPEC = next(s for s in NEWS_SOURCES if s.name == "ir_tesla")

# The cache evidence that was in the responses all along.
OBSERVED_CACHE_HEADERS = (
    "X-TZLA-EDGE-Cache-Hit",
    "X-TZLA-EDGE-Age",
    "X-Drupal-Cache",
    "X-Varnish",
    "max-age=3600",
)


def test_no_age_header_was_read_as_no_shared_cache():
    """The retracted inference must not come back."""
    note = SPEC.note or ""
    assert "no shared cache was observed" not in note, (
        "the note still concludes no shared cache was observed. There is no "
        "standard Age header and there is very much a shared cache: "
        "X-TZLA-EDGE-Cache-Hit: Hit, X-Drupal-Cache: HIT, X-Varnish, "
        "Cache-Control: max-age=3600, public.")


def test_the_cache_that_was_there_is_named_in_the_note():
    """Naming what was seen is what stops the next reader repeating the read."""
    note = SPEC.note or ""
    missing = [h for h in OBSERVED_CACHE_HEADERS if h not in note]
    assert not missing, (
        f"the note does not name {missing}, so a reader cannot check the "
        f"claim without re-running the measurement")


def test_the_vendor_age_is_not_passed_off_as_the_objects_age():
    """3600.000 unchanged across five requests is a setting, not an age.

    Quoting it as the body's age would be a modelled number presented as a
    recorded one, which is the rule this repository breaks least willingly.
    """
    note = SPEC.note or ""
    assert "configured" in note and "NOT the object" in note, (
        "the note quotes X-TZLA-EDGE-Age without saying it never moved, so "
        "the next reader will take 3600 seconds as a measured staleness")


def test_the_poll_floor_does_not_claim_a_latency_it_never_measured():
    """60s against a 3600s cache is a hope until a live publication is watched.

    `min_interval_s` is a courtesy floor, not a promise about how fast this
    source sees news, and the note must not let the two be confused -- this is
    the one number that would decide whether the source is worth having on.
    """
    assert SPEC.min_interval_s == 60.0
    note = SPEC.note or ""
    assert "may buy nothing" in note, (
        "the note does not say that a 60s poll against a max-age=3600 edge "
        "may buy nothing")
    assert "NOT measured" in note or "not measured" in note, (
        "the note does not say the release-to-feed latency is unmeasured")


@pytest.mark.network
def test_the_shared_cache_is_still_in_front_of_the_feed():
    """Re-run the measurement rather than re-read it. ``--network``.

    If Tesla ever puts this feed behind no cache, the note is stale in the
    other direction and should be corrected rather than left standing.
    """
    import httpx

    from tbot.data.sources import IR_TESLA_USER_AGENT

    r = httpx.get(SPEC.url, headers={"User-Agent": IR_TESLA_USER_AGENT},
                  timeout=25.0)
    assert r.status_code == 200

    evidence = [h for h in ("X-TZLA-EDGE-Cache-Hit", "X-TZLA-EDGE-Age",
                            "X-Drupal-Cache", "X-Varnish")
                if h in r.headers]
    cache_control = r.headers.get("Cache-Control", "")

    assert evidence or "max-age" in cache_control, (
        f"no cache evidence in {dict(r.headers)!r}. The note claims a shared "
        f"cache sits in front of this feed; re-measure before trusting it.")

    if "Age" in r.headers:
        pytest.skip("a standard Age header now appears; the note's phrasing "
                    "about its absence can be simplified")
