"""The `sidebar` setting picks which sidebar the supervisor runs.

`sessionview sidebar` is the supervisor in the frame's left pane. It reads
the setting each time round: `agents` runs bin/sessionview-agents, anything
else the classic bin/tmux-sidebar. Without a terminal the two tell
themselves apart: the classic one draws a frame and exits 0 (the supervisor
runs it again until the run is killed), the agents one refuses with exit 2
(the supervisor holds that on screen, reads no answer, and stops).
"""
import json
import os
import unittest

from tests import support
from tests import test_verb_help as vh

CONFIG = os.path.join(support.BIN, "sessionview-config")


class SidebarSetting(unittest.TestCase):
    def supervisor(self, value=None):
        box = vh.Sandbox()
        self.addCleanup(box.cleanup)
        if value is not None:
            rc, _, err, _, _ = box.run([CONFIG, "set", "sidebar", value])
            self.assertEqual(rc, 0, err[-300:])
        rc, out, err, _, calls = box.run([vh.DISPATCHER, "sidebar"])
        return rc, out, err, [c for c in calls if c.startswith("python ")]

    def test_the_template_says_classic(self):
        with open(os.path.join(support.CONFIG, "config.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["sidebar"], "classic")

    def test_unset_runs_the_classic_sidebar(self):
        rc, out, err, ran = self.supervisor()
        self.assertIsNone(rc, err[-300:])                      # it redraws until killed
        self.assertTrue(any("tmux-sidebar" in c for c in ran), ran)
        self.assertFalse(any("sessionview-agents" in c for c in ran), ran)

    def test_agents_runs_the_agents_sidebar(self):
        rc, out, err, ran = self.supervisor("agents")
        self.assertEqual(rc, 0, err[-300:])
        self.assertIn("sessionview-agents: the sidebar needs a terminal", err)
        self.assertIn("sidebar crashed (exit 2)", out)
        self.assertTrue(any("sessionview-agents" in c for c in ran), ran)
        self.assertFalse(any("tmux-sidebar" in c for c in ran), ran)

    def test_any_other_value_runs_the_classic_sidebar(self):
        rc, out, err, ran = self.supervisor("sideways")
        self.assertIsNone(rc, err[-300:])
        self.assertTrue(any("tmux-sidebar" in c for c in ran), ran)
        self.assertFalse(any("sessionview-agents" in c for c in ran), ran)


if __name__ == "__main__":
    unittest.main()
