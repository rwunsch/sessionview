"""The needs_localhost and needs_host marks skip under HERMETIC=1 and name themselves."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

from tests import support

ROOT = Path(__file__).resolve().parent.parent


@support.needs_localhost
class HermeticSampleLocalhost(unittest.TestCase):
    def test_it(self):
        pass


@support.needs_host
class HermeticSampleHost(unittest.TestCase):
    def test_it(self):
        pass


class HermeticSamplePlain(unittest.TestCase):
    def test_it(self):
        pass


def _run(hermetic):
    env = {k: v for k, v in os.environ.items() if k != "HERMETIC"}
    if hermetic:
        env["HERMETIC"] = "1"
    return subprocess.run(
        [sys.executable, "-B", "-m", "unittest", "-v", "-k", "HermeticSample", "tests.test_hermetic_marks"],
        cwd=ROOT, env=env, capture_output=True, text=True)


class HermeticMarksTest(unittest.TestCase):
    def test_hermetic_skips_each_mark_by_name(self):
        r = _run(True)
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, out)
        self.assertIn("skipped 'needs_localhost: HERMETIC=1'", out)
        self.assertIn("skipped 'needs_host: HERMETIC=1'", out)
        self.assertIn("OK (skipped=2)", out)

    def test_without_hermetic_nothing_is_skipped(self):
        r = _run(False)
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, out)
        self.assertIn("OK", out)
        self.assertNotIn("skipped", out)
