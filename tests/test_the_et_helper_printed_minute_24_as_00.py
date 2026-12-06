"""`ET_PARTS` (index.html) turned a part reading "24" into "00" for EVERY part (item 17 review, S1).

Intl's `hour12:false` can print midnight as hour "24", so the helper maps "24" to "00" -- but it
did that to the minute and the day too. A stamp at 14:24 ET printed as 14:00 and every stamp on the
24th of a month printed day "-00". The mapping is for the HOUR only. Run through node, the way the
other page tests run the served helpers.
"""
import json
import re
import shutil
import subprocess

import pytest

from tests.offline_support import load_tolerant_timeout
from tests.test_dashboard_render import script_source


def _run(expr: str):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH; the served helpers cannot be run here")
    src = script_source()
    parts = [re.search(r"^const ET_PARTS=.*?\n\};\n", src, re.S | re.M).group(0)]
    for name in ("etStamp", "etTime"):
        parts.append(re.search(rf"^function {name}\(.*?\n\}}\n", src, re.S | re.M).group(0))
    prog = "\n".join(parts) + f"\nconsole.log(JSON.stringify({expr}));\n"
    proc = subprocess.run([node, "-e", prog], capture_output=True, text=True,
                          timeout=load_tolerant_timeout(60))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_a_stamp_at_minute_24_printed_as_minute_00():
    assert _run('etStamp("2026-11-18T19:24:00Z")') == "11-18 14:24 ET"
    assert _run('etTime("2026-11-18T19:24:24Z")') == "14:24:24 ET"
    assert _run('etTime("2026-11-18T19:30:24Z")') == "14:30:24 ET", "second 24 is not an hour"


def test_a_stamp_on_the_24th_printed_day_00():
    assert _run('etStamp("2026-11-24T15:00:00Z")') == "11-24 10:00 ET"
    assert _run('ET_PARTS("2026-11-24T15:00:00Z",{day:"numeric"})("day")') == "24"
    assert _run('ET_PARTS("2026-11-24T15:24:00Z",{minute:"2-digit"})("minute")') == "24"


def test_midnight_still_prints_hour_00():
    """The reason the mapping exists: an engine that prints midnight as hour 24 must still read 00."""
    assert _run('etStamp("2026-11-19T05:00:00Z")') == "11-19 00:00 ET"
    assert _run('etTime("2026-11-19T05:00:00Z")') == "00:00:00 ET"
    assert _run('(()=>{const g=ET_PARTS("2026-11-19T05:00:00Z",{hour:"2-digit"});'
                'return g("hour");})()') == "00"
