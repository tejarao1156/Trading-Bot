# CR-2b, round 2: the four decorative tests (orchestrator)

Start from commit `5d9c832`. Read `docs/audit/fix-CR-2b-verify.md` §2 ("Decorative (4 of 18)"). Every test must fail
with its own defect reinstated. The merge gate admits 0 decorative. The code is judged correct; change tests only,
unless making a test honest exposes a real defect, in which case fix it test-first.

1. `test_the_monotonic_budget_diverged_silently_resets_between_cycles`: assert on
   `CycleResult.monotonic_elapsed_s` across two cycles, so that removing `self._offset = 0.0` from
   `MonotonicHarnessClock.__enter__` fails it.
2. `test_boot_builds_frozen_at_the_boot_instant_and_installs_the_recorded_chain_fetch`: make the fake app's
   `run_once` call `dashboard.chain_router.fetch`, and give the fake live router a fetch that raises. Commenting
   out `seams.install_seams(...)` in `ArmRunner.boot` must then fail the test.
3. `test_install_seams_raises_before_touching_anything_when_several_seams_are_missing`: assert that every target
   is still its original object after the raise, so that installing present seams before `probe.require()` fails
   it.
4. `test_build_dataclass_from_mapping_rejects_a_non_dataclass`: use a non-dataclass fixture whose `__init__`
   accepts the mapping's keys. Then only the explicit `is_dataclass` guard can raise, and removing it fails the
   test.

Re-prove all 18 of CR-2b's tests by mutation (18 of 18 genuine, 0 decorative), then ruff and the full suite,
counted from junit.

## Round 2, second attempt (orchestrator)

The first round-2 author merged `5d9c832` onto base as `008b7af` and edited `tests/controlled_replay/test_arm_runner.py`
and `test_seams.py`. It then ended its turn while the full suite was still running, and left the edits uncommitted
in worktree `wf_089f342b-df6-1`. **Start from `008b7af`**, which is already on current base. You may read those
uncommitted edits as a starting point, but re-derive and re-prove every change yourself. Commit, then return.
