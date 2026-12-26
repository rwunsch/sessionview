"""sessionview ask: one ask on a page, with atom stubbed.

page() is pure, so what the page shows is tested on what atom would say.
chain() and text() are given a recorded run. Through the script, atom is a
stub on $SESSIONVIEW_ATOM that answers from files, so no mail is read.
"""
import importlib.machinery
import importlib.util
import json
import os
import stat
import subprocess
import types
import unittest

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


def drawn(*args, **kw):
    lines, hits, most = K.page(*args, **kw)
    return [plain(x).rstrip() for x in lines], hits, most


class ThePage(unittest.TestCase):
    def test_root_title_stage_and_turn_then_the_chain_root_first(self):
        lines, hits, _ = drawn(ROW, 0, ("meta words", ["body"]), (60, 24))
        self.assertEqual(lines[1:3], ["  The outcome wanted", "  design · sam"])
        self.assertEqual(lines[4:7], ["▌ ask     The outcome wanted",
                                      "  └ design  How it will be done",
                                      "    └ claim   On it"])
        self.assertEqual(hits, {4: 0, 5: 1, 6: 2})

    def test_every_row_is_the_width_and_the_page_the_height(self):
        lines, _, _ = K.page(ROW, 1, ("m", ["x" * 300]), (50, 20))
        self.assertEqual(len(lines), 20)
        self.assertEqual({K.A.cols(plain(x)) for x in lines}, {50})

    def test_the_bar_is_on_the_picked_atom_and_a_pick_past_the_end_is_the_last(self):
        lines, _, _ = drawn(ROW, 1, None, (60, 24))
        self.assertEqual([x[:1] for x in lines[4:7]], [" ", "▌", " "])
        lines, _, _ = drawn(ROW, 9, None, (60, 24))
        self.assertTrue(lines[6].startswith("▌"))

    def test_the_text_shows_under_its_meta_and_reading_while_there_is_none(self):
        lines, _, _ = drawn(ROW, 0, ("ask · today", ["One.", "", "Two."]), (60, 24))
        at = lines.index("  ask · today")
        self.assertEqual(lines[at + 1:at + 5], ["", "  One.", "", "  Two."])
        lines, _, _ = drawn(ROW, 0, None, (60, 24))
        self.assertIn("  reading…", lines)

    def test_an_atom_with_no_text_says_so(self):
        lines, _, _ = drawn(ROW, 2, ("claim · today", []), (60, 24))
        self.assertTrue(any("no text" in x for x in lines), lines)

    def test_long_text_scrolls_and_the_foot_says_where(self):
        body = ["line %d" % i for i in range(1, 41)]
        lines, _, most = drawn(ROW, 0, ("m", body), (60, 20))
        room = 40 - most
        self.assertGreater(most, 0)
        self.assertIn("  line 1", lines)
        self.assertTrue(lines[-1].endswith("1-%d of 40" % room), lines[-1])
        lines, _, _ = drawn(ROW, 0, ("m", body), (60, 20), scroll=999)   # past the end: the end
        self.assertIn("  line 40", lines)
        self.assertNotIn("  line 1", lines)
        self.assertTrue(lines[-1].endswith("%d-40 of 40" % (most + 1)), lines[-1])

    def test_short_text_has_no_position_and_the_foot_names_the_keys(self):
        lines, _, most = drawn(ROW, 0, ("m", ["x"]), (60, 24))
        self.assertEqual((most, lines[-1]), (0, "  " + K.KEYS))

    def test_your_turn_is_drawn_in_the_accent_and_anothers_is_not(self):
        accent = "38;2;%d;%d;%d" % K.A.colours(K.A.LOOK)["accent"]
        turn = lambda you: K.page(ROW, 0, None, (60, 24), you=you)[0][2].split("design")[1]  # noqa: E731
        self.assertIn(accent, turn("sam"))
        self.assertNotIn(accent, turn("alex"))

    def test_before_atom_answers_the_page_says_it_is_reading_or_why_not(self):
        lines, hits, _ = drawn(None, size=(60, 10))
        self.assertEqual((lines[1], hits, len(lines)), ("  reading the ask…", {}, 10))
        lines, _, _ = drawn(None, size=(60, 10), note="atom cannot say what <x> is")
        self.assertEqual(lines[1], "  atom cannot say what <x> is")


class Chain(unittest.TestCase):
    def test_the_path_atom_gives_is_the_chain(self):
        run = answers({"--path": (0, json.dumps([ROW]))})
        self.assertEqual(K.chain("<s@h>", run), ROW)
        self.assertEqual(run.seen, [[K.ATOM, "asks", "--root", "<s@h>", "--path", "-f", "json"]])

    def test_an_atom_with_no_path_flag_gives_the_root_and_the_id(self):
        old = {k: v for k, v in ROW.items() if k != "path"}
        run = answers({"--path": (2, ""), "--root": (0, json.dumps([old]))})
        got = K.chain("s@h", run)
        self.assertEqual(got["path"], [{"id": "r@h", "type": "ask", "title": "The outcome wanted"},
                                       {"id": "s@h", "type": "", "title": "On it"}])
        self.assertEqual([a[4:] for a in run.seen], [["--path", "-f", "json"], ["-f", "json"]])

    def test_a_root_asked_for_itself_is_a_chain_of_one(self):
        own = dict(ROW, id="r@h", title="The outcome wanted", path=[])
        self.assertEqual(K.chain("<r@h>", answers({"--path": (0, json.dumps([own]))}))["path"],
                         [{"id": "r@h", "type": "", "title": "The outcome wanted"}])

    def test_an_atom_with_no_root_is_a_chain_of_itself(self):
        lone = {"id": "n@h", "title": "A note", "root": "", "root_title": "", "stage": "", "whose": "", "path": []}
        got = K.chain("<n@h>", answers({"--path": (0, json.dumps([lone]))}))
        self.assertEqual(got["path"], [{"id": "n@h", "type": "", "title": "A note"}])
        lines, _, _ = drawn(got, 0, None, (60, 12))
        self.assertEqual(lines[1], "  A note")                   # no root: its own title heads the page

    def test_an_id_atom_does_not_know_and_an_atom_that_is_missing_are_none(self):
        blank = {"id": "x@h", "title": "", "root": "", "root_title": "", "stage": "", "whose": "", "path": []}
        self.assertIsNone(K.chain("<x@h>", answers({"--root": (0, json.dumps([blank]))})))
        self.assertIsNone(K.chain("<x@h>", answers({})))
        self.assertIsNone(K.chain("<x@h>", answers({"--root": (0, "not json")})))

        def missing(argv, **kw):
            raise FileNotFoundError(argv[0])
        self.assertIsNone(K.chain("<x@h>", missing))


class Text(unittest.TestCase):
    def test_the_banner_is_the_meta_and_the_body_starts_under_the_title(self):
        run = answers({"read": (0, READ)})
        self.assertEqual(K.text("r@h", run), ("ask · Fri, 11 Dec 2026 12:24:33 +1100 · signature verifies",
                                              ["First line of the body.", "", "Second paragraph."]))
        self.assertEqual(run.seen, [[K.ATOM, "read", "<r@h>"]])

    def test_an_atom_that_is_all_title_has_no_body(self):
        self.assertEqual(K.text("c@h", answers({"read": (0, "==> claim · today <==\n<c@h>\n\nOn it\n\n")})),
                         ("claim · today", []))

    def test_output_with_no_banner_is_all_body_and_a_failure_is_nothing(self):
        self.assertEqual(K.text("x@h", answers({"read": (0, "just words\nmore\n")})), ("", ["just words", "more"]))
        self.assertEqual(K.text("x@h", answers({})), ("", []))


class Keys(unittest.TestCase):
    def setUp(self):
        self.view = K.Page("<s@h>", run=answers({"--path": (0, json.dumps([ROW])), "read": (0, READ)}))
        self.addCleanup(os.close, self.view.wake_r)
        self.addCleanup(os.close, self.view.wake_w)
        self.view.load()
        self.view.draw((60, 24))

    def test_load_reads_the_chain_and_every_atoms_text(self):
        self.assertEqual(self.view.row, ROW)
        self.assertEqual(sorted(self.view.texts), [0, 1, 2])

    def test_down_and_up_pick_and_stop_at_the_ends(self):
        for keys, want in (("j", 1), ("\x1b[B", 2), ("j", 2), ("k", 1), ("\x1b[A\x1b[A", 0)):
            self.view.keys(keys, 24)
            self.assertEqual(self.view.pick, want, repr(keys))

    def test_a_click_on_a_chain_row_picks_it_and_one_elsewhere_does_not(self):
        self.view.keys("\x1b[<0;10;7M\x1b[<0;10;7m", 24)       # row 7 on screen: the third of the chain
        self.assertEqual(self.view.pick, 2)
        self.view.keys("\x1b[<0;10;15M", 24)
        self.assertEqual(self.view.pick, 2)

    def test_space_and_the_wheel_move_the_text_within_its_ends_and_a_pick_starts_at_its_top(self):
        self.view.texts[0] = ("m", ["line %d" % i for i in range(60)])
        self.view.draw((60, 24))
        self.view.keys("\x1b[<65;5;5M", 24)                      # the wheel, down
        self.assertEqual(self.view.scroll, 3)
        self.view.keys("\x1b[<64;5;5M\x1b[<64;5;5M", 24)         # up, twice: stops at the top
        self.assertEqual(self.view.scroll, 0)
        self.view.keys(" " * 6, 24)                          # past the end: stops at the end
        self.assertEqual(self.view.scroll, self.view.most)
        self.view.keys("b", 24)
        self.assertLess(self.view.scroll, self.view.most)
        self.view.keys(" j", 24)
        self.assertEqual((self.view.pick, self.view.scroll), (1, 0))

    def test_q_and_a_lone_escape_close(self):
        for key in ("q", "\x1b"):
            with self.assertRaises(K.Close):
                self.view.keys(key, 24)

    def test_an_id_atom_cannot_place_leaves_a_note_and_no_row(self):
        view = K.Page("<x@h>", run=answers({}))
        self.addCleanup(os.close, view.wake_r)
        self.addCleanup(os.close, view.wake_w)
        view.load()
        self.assertIsNone(view.row)
        self.assertIn("<x@h>", view.note)


STUB = """#!/bin/sh
# atom, for the suite: `asks ...` prints asks.json, `read ...` prints read.txt; exit 1 with neither.
here="$(dirname "$0")"
case "$1" in
  asks) [ -f "$here/asks.json" ] && cat "$here/asks.json" && exit 0;;
  read) [ -f "$here/read.txt" ] && cat "$here/read.txt" && exit 0;;
esac
exit 1
"""


class ThroughTheScript(unittest.TestCase):
    def run_tool(self, *args, asks=None, read=None):
        with support.scratch_env() as (env, home):
            stub = os.path.join(home, "atom")
            with open(stub, "w", encoding="utf-8") as f:
                f.write(STUB)
            os.chmod(stub, os.stat(stub).st_mode | stat.S_IXUSR)
            for name, words in (("asks.json", asks), ("read.txt", read)):
                if words is not None:
                    with open(os.path.join(home, name), "w", encoding="utf-8") as f:
                        f.write(words)
            env["SESSIONVIEW_ATOM"] = stub
            return subprocess.run([TOOL, *args], env=env, capture_output=True, text=True, timeout=60,
                                  cwd=home, stdin=subprocess.DEVNULL)

    def test_plain_prints_the_page_once_the_roots_text_first(self):
        r = self.run_tool("<s@h>", "--plain", "--cols", "50", "--rows", "16", asks=json.dumps([ROW]), read=READ)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(len(lines), 16)
        self.assertEqual(lines[1], "  The outcome wanted")
        self.assertIn("  First line of the body.", lines)
        self.assertNotIn("\x1b", r.stdout)

    def test_an_id_atom_cannot_place_is_exit_1_and_says_which(self):
        r = self.run_tool("<x@h>", "--plain")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("<x@h>", r.stderr)

    def test_the_page_refuses_without_a_terminal(self):
        r = self.run_tool("<s@h>", asks=json.dumps([ROW]), read=READ)
        self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertIn("needs a terminal", r.stderr)

    def test_no_id_two_ids_and_a_size_without_plain_refuse(self):
        for args, names in (((), "needs an ID"), (("<a@h>", "<b@h>"), "<b@h>"),
                            (("<a@h>", "--cols", "40"), "go with --plain"), (("<a@h>", "--rows"), "--rows")):
            with self.subTest(args=args):
                r = self.run_tool(*args)
                self.assertEqual((r.returncode, r.stdout), (2, ""))
                self.assertIn(names, r.stderr.splitlines()[0])


if __name__ == "__main__":
    unittest.main()
