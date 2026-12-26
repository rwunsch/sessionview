"""Each file that has fence reds marks them `needs_host`, and only them.

The count per file is the rows marked at base plus the rows this change marks.
At base (3c6f2a6) the counts were: test_frame_hijack 13, test_state_home 1,
test_store_session 2, and 0 in the other seven files. test_pypi_dist came
later (0 at 7236802): two refusals and the five tests of PypiDist.
"""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: file -> (needs_host rows at base, rows added for the fence reds)
EXPECTED = {
    "test_autostart_ask": (0, 5),
    "test_dock_app_compile": (0, 1),
    "test_frame_hijack": (13, 1),
    "test_front_door": (0, 9),
    "test_project_messages": (0, 2),
    "test_pypi_dist": (0, 7),
    "test_remote_servers": (0, 10),
    "test_remote_tabs": (0, 10),
    "test_state_home": (1, 4),
    "test_store_session": (2, 4),
    "test_wheel_links": (0, 4),
}

COUNTER = r'''
import json, sys, unittest
WHY = "needs_host: HERMETIC=1"
def walk(s):
    for t in s:
        if isinstance(t, unittest.TestSuite):
            yield from walk(t)
        else:
            yield t
out = {}
for name in sys.argv[1:]:
    n = 0
    for t in walk(unittest.defaultTestLoader.loadTestsFromName("tests." + name)):
        f = getattr(t, t._testMethodName)
        if (getattr(type(t), "__unittest_skip_why__", None) == WHY
                or getattr(f, "__unittest_skip_why__", None) == WHY):
            n += 1
    out[name] = n
print(json.dumps(out))
'''


class FenceMarkCounts(unittest.TestCase):
    def test_each_file_marks_its_fence_reds(self):
        env = dict(os.environ, HERMETIC="1", PYTHONPATH=str(ROOT))
        r = subprocess.run([sys.executable, "-B", "-c", COUNTER, *EXPECTED],
                           cwd=ROOT, env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(got, {k: sum(v) for k, v in EXPECTED.items()})


if __name__ == "__main__":
    unittest.main()
