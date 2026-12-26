"""The frame names its own window. Unnamed, tmux names it from the
sidebar's start command, `exec "..." sidebar`, and stops at that command's
first double quote, which leaves a lone backslash (shown escaped, as two).
With automatic-rename off in the user's tmux config, that name stayed."""
import os
import unittest

from tests import support
from tests.test_first_width import FrameOpen


@support.needs_host
@unittest.skipUnless(support.have_tmux(), support.TMUX_SKIP)
class FrameWindowName(unittest.TestCase):
    def test_the_frame_window_is_named_with_automatic_rename_off(self):
        fo = FrameOpen(support.REPO)
        self.addCleanup(fo.close)
        with open(os.path.join(fo.home, ".tmux.conf"), "w") as f:
            f.write("set -g automatic-rename off\n")
        fo.start()
        session = fo.wait_session()
        r = fo.tmux("list-windows", "-t", "=" + session, "-F", "#{window_name}")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.split(), ["sessionview"])


if __name__ == "__main__":
    unittest.main()
