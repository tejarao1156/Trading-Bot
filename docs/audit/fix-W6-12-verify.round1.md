# W6-12 — refused at the MERGE GATE (not by its verifier)
Commit 147aa3a was verified SAFE on its own. safe_merge merged it onto base_tsla (which by then contained W6-19,
scripts/replay_exit_edge.py) and the FULL suite was red: 1 failure,
tests/test_replay_exit_edge_exit_code.py::test_a_vendor_identity_run_below_the_sample_floor_never_e... (junit kept
by safe_merge under workflows/scripts/failed-W6-12-*.xml).
BLOCKING: carry W6-12 onto today's base_tsla and make BOTH W6-12's regression tests and W6-19's tests pass together,
without weakening either; find why the combination fails (shared helper, changed exit code, sample-floor constant).
