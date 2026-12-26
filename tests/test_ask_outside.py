"""sessionview ask: the full-screen popup, its backdrop, its box and the click outside it.

tmux is a recorded run throughout: no server is started and none is asked.
Each test has its own HOME and TMPDIR.
"""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import tempfile
import types
import unittest
from unittest import mock

from tests import support

TOOL = os.path.join(support.BIN, "sessionview-ask")


def load():
    loader = importlib.machinery.SourceFileLoader("sessionview_ask_page", TOOL)
    spec = importlib.util.spec_from_loader("sessionview_ask_page", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


K = load()
plain = K.A.plain

PATH = [{"id": "r@h", "type": "ask", "title": "The outcome wanted"},
        {"id": "d@h", "type": "design", "title": "How it will be done"},
        {"id": "s@h", "type": "claim", "title": "On it"}]
ROW = {"id": "s@h", "title": "On it", "root": "r@h", "root_title": "The outcome wanted",
       "stage": "design", "whose": "sam", "path": PATH}
READ = ("==> ask · Fri, 11 Dec 2026 12:24:33 +1100 · signature verifies <==\n<r@h>\n\n"
        "The outcome wanted\n\nFirst line of the body.\n\nSecond paragraph.\n\n")


def answers(replies):
    """A run that answers `atom ARGS` from REPLIES: {a word of the argv: (rc, stdout)},
    the first key found in the argv; an argv with none is rc 1. It keeps each argv."""
    seen = []

    def run(argv, **kw):
        seen.append(list(argv))
        for word, (rc, out) in replies.items():
            if word in argv:
                return types.SimpleNamespace(returncode=rc, stdout=out)
        return types.SimpleNamespace(returncode=1, stdout="")
    run.seen = seen
    return run


def tmux(status="off bottom", fail="", error=None):
    """A run that is tmux: one window with two panes side by side. The call named FAIL
    (display-message, list-panes, or a pane id for its capture) is rc 1, or raises ERROR."""
    shots = {"%1": "left one\nleft two\n", "%2": "right one\nright two\n"}

    def run(argv, **kw):
        command = argv[3]
        name = argv[-1] if command == "capture-pane" else command
        if name == fail:
            if error:
                raise error
            return types.SimpleNamespace(returncode=1, stdout="")
        if command == "display-message":
            out = "@7 %s\n" % status
        elif command == "list-panes":
            out = "%1 0 0 10 3\n%2 12 2 10 3\n"
        else:
            out = shots[name]
        run.seen.append(list(argv))
        return types.SimpleNamespace(returncode=0, stdout=out)
    run.seen = []
    return run


def rows(*words):
    return [w.ljust(24) for w in words]


class Sealed(unittest.TestCase):
    """HOME and TMPDIR are this test's own, and nothing of the caller's tmux or sessionview."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="sessionview-test-")
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"HOME": tmp.name, "TMPDIR": tmp.name})
        patch.start()
        self.addCleanup(patch.stop)
        for name in list(os.environ):
            if name.startswith(("SESSIONVIEW_", "TMUX")):
                del os.environ[name]


class Box(Sealed):
    def test_the_box_is_70_by_80_percent_and_centred(self):
        self.assertEqual(K.box((100, 50)), (15, 5, 70, 40))

    def test_on_a_tiny_screen_the_box_is_at_least_3_by_3(self):
        for size in ((1, 1), (3, 3), (4, 3), (0, 0)):
            with self.subTest(size=size):
                self.assertEqual(K.box(size)[2:], (3, 3))


class Backdrop(Sealed):
    def test_each_pane_is_placed_at_its_offset(self):
        run = tmux()
        self.assertEqual(K.backdrop("srv", "/dev/ttys9", 24, 6, run),
                         rows("left one", "left two", "            right one", "            right two", "", ""))
        self.assertEqual([a[:4] for a in run.seen],
                         [["tmux", "-L", "srv", c] for c in
                          ("display-message", "list-panes", "capture-pane", "capture-pane")])
        self.assertIn("/dev/ttys9", run.seen[0])
        self.assertIn("@7", run.seen[1])

    def test_a_status_line_on_top_lifts_the_rows_by_one(self):
        self.assertEqual(K.backdrop("srv", "c", 24, 6, tmux("on top")),
                         rows("", "left one", "left two", "            right one", "            right two", ""))

    def test_a_status_line_at_the_bottom_or_off_lifts_nothing(self):
        for status in ("on bottom", "off top"):
            with self.subTest(status=status):
                self.assertEqual(K.backdrop("srv", "c", 24, 6, tmux(status))[0], "left one".ljust(24))

    def test_with_no_server_or_no_client_it_is_empty_and_tmux_is_not_asked(self):
        for server, client in (("", "c"), ("srv", ""), ("", "")):
            with self.subTest(server=server, client=client):
                run = tmux()
                self.assertEqual(K.backdrop(server, client, 24, 6, run), [])
                self.assertEqual(run.seen, [])

    def test_any_failed_tmux_call_empties_it(self):
        errors = (None, FileNotFoundError("tmux"), subprocess.TimeoutExpired("tmux", 5))
        for fail in ("display-message", "list-panes", "%1", "%2"):
            for error in errors:
                with self.subTest(fail=fail, error=error):
                    self.assertEqual(K.backdrop("srv", "c", 24, 6, tmux(fail=fail, error=error)), [])


class Screen(Sealed):
    SIZE = (40, 20)                              # its box: (6, 2, 28, 16)

    def setUp(self):
        super().setUp()
        # 40 columns each; a wide character straddles the box's right side (columns 33-34).
        self.back = ["%02dabcx" % y + "d" * 27 + "界efghi" for y in range(20)]
        self.page = [K.A.paint("p" * 26, (1, 1, 1), (2, 2, 2))] * 14
        self.out = K.screen(self.page, self.back, self.SIZE)

    def test_rows_outside_the_box_carry_the_backdrop_in_muted_on_surface(self):
        P = K.A.colours(K.A.LOOK)
        for y in (0, 1, 18, 19):
            with self.subTest(y=y):
                self.assertEqual(plain(self.out[y]).rstrip(), self.back[y])
                self.assertEqual(self.out[y], K.A.paint(plain(self.out[y]), P["muted"], P["surface"]))

    def test_the_box_is_framed_with_rounded_corners_around_the_page(self):
        got = [plain(x) for x in self.out]
        self.assertTrue(got[2].startswith(self.back[2][:6] + "╭" + "─" * 26 + "╮"), got[2])
        self.assertTrue(got[17].startswith(self.back[17][:6] + "╰" + "─" * 26 + "╯"), got[17])
        for y in range(3, 17):                   # the backdrop shows on both sides of the box
            self.assertEqual(got[y].rstrip(), self.back[y][:6] + "│" + "p" * 26 + "│ efghi", y)

    def test_every_line_is_the_screens_width_with_a_backdrop_and_without(self):
        for name, back in (("wide", self.back), ("none", []), ("short", ["x"]), ("long", ["界" * 60] * 30)):
            with self.subTest(back=name):
                out = K.screen(self.page, back, self.SIZE)
                self.assertEqual(len(out), 20)
                self.assertEqual([K.A.cols(plain(x)) for x in out], [40] * 20)

    def test_a_wide_character_across_the_boxs_left_side_keeps_the_width(self):
        back = ["abcde界"] * 20                   # columns 5-6; the box starts at 6
        out = K.screen(self.page, back, self.SIZE)
        self.assertEqual([K.A.cols(plain(x)) for x in out], [40] * 20)


class Leap(Sealed):
    def test_a_page_leap_is_less_than_the_rows_the_box_shows(self):
        view = K.Page("<s@h>", run=answers({}))
        self.addCleanup(os.close, view.wake_r)
        self.addCleanup(os.close, view.wake_w)
        rows = view.seen((100, 50))
        self.assertEqual(rows, 38)                # 80% of 50 is 40, less its frame
        view.most = 500
        view.typed("\x1b[6~", rows)
        self.assertGreater(view.scroll, 0)
        self.assertLess(view.scroll, rows)


class ClickOutside(Sealed):
    AT = (15, 5, 70, 40)                          # columns 15-84, rows 5-44, from 0

    def setUp(self):
        super().setUp()
        self.view = K.Page("<s@h>", run=answers({"--path": (0, json.dumps([ROW])), "read": (0, READ)}))
        self.addCleanup(os.close, self.view.wake_r)
        self.addCleanup(os.close, self.view.wake_w)
        self.view.load()
        self.view.texts[0] = ("m", ["line %d" % i for i in range(80)])
        self.view.draw((68, 38))
        self.view.at = self.AT

    def click(self, x, y, button=0, end="M"):
        """An SGR mouse report at the screen's column X, row Y, from 0."""
        self.view.keys("\x1b[<%d;%d;%d%s" % (button, x + 1, y + 1, end), 50)

    def test_a_press_outside_the_box_closes(self):
        for x, y in ((0, 0), (14, 20), (85, 20), (40, 4), (40, 45)):
            for button in (0, 2):
                with self.subTest(x=x, y=y, button=button), self.assertRaises(K.Close):
                    self.click(x, y, button)

    def test_a_press_inside_the_box_and_on_its_frame_does_not_close(self):
        for x, y in ((15, 5), (84, 5), (15, 44), (84, 44), (40, 30)):
            with self.subTest(x=x, y=y):
                self.click(x, y)
        self.assertEqual(self.view.pick, 0)

    def test_a_release_outside_does_not_close(self):
        self.click(0, 0, end="m")

    def test_the_wheel_outside_does_not_close_and_still_scrolls(self):
        self.click(0, 0, button=65)
        self.assertEqual(self.view.scroll, 3)
        self.click(99, 49, button=64)
        self.assertEqual(self.view.scroll, 0)

    def test_a_press_on_a_hit_row_picks_it_offset_by_the_boxes_top_and_edge(self):
        self.assertEqual(self.view.hits, {4: 0, 5: 1, 6: 2})
        top = self.AT[1]
        self.click(40, top + 1 + 6)
        self.assertEqual(self.view.pick, 2)
        self.click(40, top + 1 + 5)
        self.assertEqual(self.view.pick, 1)
        self.click(40, 6)                         # the page's row 0, not the screen's row 6
        self.assertEqual(self.view.pick, 1)


class PageArgv(Sealed):
    def test_a_borderless_full_screen_popup_that_names_its_screen(self):
        argv = K.A.page_argv("srv", "/dev/ttys9", "<a@h>", env={"PATH": "/x"})
        popup = argv[:-1]                         # the last word is the page's command
        self.assertIn("-B", popup)
        self.assertEqual(popup[popup.index("-w") + 1], "100%")
        self.assertEqual(popup[popup.index("-h") + 1], "100%")
        pairs = [popup[i + 1] for i, word in enumerate(popup) if word == "-e"]
        self.assertEqual(sorted(pairs), ["PATH=/x", "SESSIONVIEW_ASK_CLIENT=/dev/ttys9",
                                         "SESSIONVIEW_ASK_SERVER=srv"])
        self.assertNotIn("-b", popup)
        self.assertNotIn("rounded", popup)


if __name__ == "__main__":
    unittest.main()
