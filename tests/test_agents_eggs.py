"""sessionview agents: the egg chip at the sidebar's foot and its click."""
import importlib.machinery
import importlib.util
import json
import threading
import os
import shlex
import stat
import sys
import tempfile
import time
import unittest
from unittest import mock

from tests import support

TOOL = os.path.join(support.BIN, "sessionview-agents")


def load():
    loader = importlib.machinery.SourceFileLoader("sessionview_agents_eggs", TOOL)
    spec = importlib.util.spec_from_loader("sessionview_agents_eggs", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


A = load()
W = 38
SNAP = {"realms": {"any": [{"name": "p", "asks": 0, "seats": [
    {"name": "wren", "state": "working", "pane": "%1", "session": "main", "server": "default",
     "since": 1000, "reason": "", "ask": ""}]}]},
    "servers": [{"name": "default", "label": "kin"}],
    "sessions": [{"server": "default", "name": "main", "realm": "", "seats": 1}]}
NOSEATS = {"realms": {}, "servers": [], "sessions": []}


def draw(snap=SNAP, eggs=None, recipe=None):
    ui = {} if eggs is None else {"eggs": eggs}
    lines, hits = A.frame(snap, recipe, size=(W, 20), now=2000, ui=ui)
    return lines, hits


def census_row(lines):
    return next(i for i, l in enumerate(lines) if " agent" in A.plain(l))


class Count(unittest.TestCase):
    def test_boundary_and_unknown(self):
        day = 86400
        now = 10 * day
        rows = [{"laid": now - 2 * day}, {"laid": now - 2 * day - 1}, {"laid": 0}, {"laid": now}]
        self.assertEqual(A.egg_count(rows, 2, now), (2, 2))
        self.assertEqual(A.egg_count([], 2, now), (0, 0))


class Chip(unittest.TestCase):
    def test_new_eggs_on_the_census_line(self):
        lines, hits = draw(eggs=(3, 5))
        y = census_row(lines)
        text = A.plain(lines[y])
        self.assertTrue(text.rstrip().endswith("🥚 3"), text)
        self.assertEqual(hits[y], ("eggs",))
        self.assertIn("●1", text)                       # the stage chips stay left
        for l in lines:
            self.assertEqual(A.cols(A.plain(l)), W)
        self.assertIn(A.paint("3", A.colours(A.LOOK)["accent"], A.colours(A.LOOK)["surface"], True), lines[y])

    def test_old_eggs_only_the_glyph(self):
        lines, hits = draw(eggs=(0, 28))
        y = census_row(lines)
        text = A.plain(lines[y])
        self.assertTrue(text.rstrip().endswith("🥚"), text)
        self.assertNotIn("28", text)
        self.assertEqual(hits[y], ("eggs",))
        self.assertEqual(A.cols(text), W)

    def test_none_or_zero_is_today(self):
        base = draw()
        self.assertEqual(draw(eggs=(0, 0)), base)
        self.assertNotIn("🥚", "".join(base[0]))

    def test_no_seats_chip_alone(self):
        lines, hits = draw(NOSEATS, eggs=(2, 0))
        rows = [i for i, l in enumerate(lines) if "🥚" in l]
        self.assertEqual(len(rows), 1)
        self.assertEqual(hits[rows[0]], ("eggs",))
        self.assertTrue(A.plain(lines[rows[0]]).rstrip().endswith("🥚 2"))
        self.assertEqual(A.cols(A.plain(lines[rows[0]])), W)

    def test_recipe_without_census(self):
        recipe = {"sections": [{"kind": "realm"}, {"kind": "find"}]}
        base = draw(recipe=recipe)
        lines, hits = draw(eggs=(1, 0), recipe=recipe)
        y = next(i for i, l in enumerate(lines) if "🥚" in l)
        self.assertEqual(hits[y], ("eggs",))
        self.assertTrue(y < next(i for i, l in enumerate(lines) if "Find a project" in l))
        self.assertEqual(len(lines), len(base[0]))
        for l in lines:
            self.assertEqual(A.cols(A.plain(l)), W)


class Popup(unittest.TestCase):
    def test_popup_argv(self):
        argv = A.popup_argv("srv", "/dev/ttys1", ["/a b/x", "--from", "f"], {"Z": "1", "A": "2"})
        self.assertEqual(argv[:11], ["tmux", "-L", "srv", "display-popup", "-c", "/dev/ttys1",
                                     "-EE", "-B", "-w", "100%", "-h"])
        self.assertEqual(argv[11], "100%")
        pairs = [argv[i + 1] for i, a in enumerate(argv) if a == "-e"]
        self.assertEqual(pairs, ["A=2", "SESSIONVIEW_ASK_CLIENT=/dev/ttys1", "SESSIONVIEW_ASK_SERVER=srv", "Z=1"])
        self.assertEqual(shlex.split(argv[-1]), ["/a b/x", "--from", "f"])
        self.assertEqual(len(argv), 12 + 8 + 1)

    def test_page_argv_unchanged(self):
        want = ["tmux", "-L", "srv", "display-popup", "-c", "/dev/ttys1", "-EE", "-B", "-w", "100%", "-h", "100%",
                "-e", "PATH=/x", "-e", "SESSIONVIEW_ASK_CLIENT=/dev/ttys1", "-e", "SESSIONVIEW_ASK_SERVER=srv",
                shlex.join([os.path.join(A.ROOT, "bin", "sessionview-ask"), "<a@h>"])]
        self.assertEqual(A.page_argv("srv", "/dev/ttys1", "<a@h>", env={"PATH": "/x"}), want)


def feed(*rows):
    code = "import sys\nfor r in %r: print(r, flush=True)\n" % (list(rows),)
    return [sys.executable, "-c", code]


class Follow(unittest.TestCase):
    def run_follow(self, bar):
        sleeps = []

        def nap(s):
            sleeps.append(s)
            raise KeyboardInterrupt
        with mock.patch.object(A.time, "sleep", nap):
            with self.assertRaises(KeyboardInterrupt):
                bar.eggs_follow()
        return sleeps

    def test_feed_fills_eggs(self):
        rows = [{"repo": "r", "laid": 5}]
        bar = A.Bar(eggs_feed=feed("not json", json.dumps({"eggs": "x"}), json.dumps({"eggs": rows})))
        self.assertEqual(self.run_follow(bar), [5])
        self.assertEqual(bar.eggs, rows)

    def test_no_roots_starts_nothing(self):
        bar = A.Bar()
        with mock.patch.object(A.subprocess, "Popen") as popen:
            self.assertIsNone(bar.eggs_follow())
        popen.assert_not_called()
        self.assertIsNone(bar.eggs_proc)

    def test_roots_make_the_command(self):
        bar = A.Bar(cfg={"agents_eggs_roots": ["/r1", "/r2"]})
        with mock.patch.object(A.subprocess, "Popen", side_effect=OSError("no")) as popen:
            self.run_follow(bar)
        self.assertEqual(popen.call_args[0][0], [os.path.join(A.ROOT, "bin", "sessionview-eggs"),
                                                 "--follow", "/r1", "/r2"])


class Page(unittest.TestCase):
    def test_twice_one_file(self):
        with tempfile.TemporaryDirectory() as d:
            spawned = []
            with mock.patch.dict(os.environ, {"HOME": d}), mock.patch.object(A.tempfile, "tempdir", d):
                os.environ.pop("SESSIONVIEW_FRAME", None)
                bar = A.Bar(cfg={"agents_eggs_days": 3}, spawn=lambda a: spawned.append(a) or True)
                bar.eggs = [{"repo": "r", "laid": 1}]
                bar.focus = ("srv", "s", "%1")
                bar.tty = lambda: "/dev/ttys7"
                bar.click(("eggs",))
                bar.eggs.append({"repo": "q", "laid": 0})
                bar.click(("eggs",))
            self.assertEqual(os.listdir(d), [os.path.basename(bar.eggs_path)])     # two clicks, one file
            path = bar.eggs_path
            self.assertEqual(os.path.dirname(path), d)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            with open(path) as f:
                self.assertEqual(json.load(f), {"eggs": bar.eggs, "days": 3, "failed": []})
            self.assertEqual(len(spawned), 2)
            words = shlex.split(spawned[1][-1])
            self.assertEqual(words, [os.path.join(A.ROOT, "bin", "sessionview-eggs"), "--from", path])
            self.assertIn("/dev/ttys7", spawned[1])

    def test_no_terminal(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(os.environ, {"SESSIONVIEW_STATE": d, "HOME": d}):
                os.environ.pop("SESSIONVIEW_FRAME", None)
                spawned = []
                bar = A.Bar(spawn=lambda a: spawned.append(a) or True)
                bar.tty = lambda: ""
                bar.eggs_page()
            self.assertEqual(spawned, [])
            self.assertEqual(bar.ui["note"], "no terminal to show the eggs on")
            self.assertEqual(os.listdir(d), [])


class Settings(unittest.TestCase):
    def test_good_and_bad(self):
        bar = A.Bar(cfg={"agents_eggs_roots": ["/a", "/b"], "agents_eggs_days": 0.5})
        self.assertEqual((bar.eggs_roots, bar.eggs_days), (["/a", "/b"], 0.5))
        for bad in ("x", None, True, [1], {}):
            bar = A.Bar(cfg={"agents_eggs_roots": bad, "agents_eggs_days": bad})
            self.assertEqual(bar.eggs_days, 2)
            self.assertEqual(bar.eggs_roots, [] if bad != [1] else [])
        self.assertEqual((A.Bar().eggs, A.Bar().eggs_proc), ([], None))

    def test_template_has_them(self):
        with open(os.path.join(support.REPO, "config", "config.json")) as f:
            cfg = json.load(f)
        self.assertEqual((cfg["agents_eggs_roots"], cfg["agents_eggs_days"]), ([], 2))
        self.assertIn("_agents_eggs_roots", cfg)
        self.assertIn("_agents_eggs_days", cfg)


class HandOver(unittest.TestCase):
    def test_a_file_that_was_cleaned_away_or_replaced_by_a_link_is_made_again_private(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(os.environ, {"HOME": d}), mock.patch.object(A.tempfile, "tempdir", d):
                os.environ.pop("SESSIONVIEW_FRAME", None)
                bar = A.Bar(spawn=lambda a: True)
                bar.eggs, bar.focus, bar.tty = [{"repo": "r", "laid": 1}], ("srv", "s", "%1"), lambda: "/dev/ttys7"
                bar.click(("eggs",))
                first = bar.eggs_path
                os.unlink(first)                                  # a temp cleaner
                old = os.umask(0o022)
                try:
                    bar.click(("eggs",))
                finally:
                    os.umask(old)
                self.assertEqual(stat.S_IMODE(os.stat(bar.eggs_path).st_mode), 0o600)
                second, victim = bar.eggs_path, os.path.join(d, "victim")
                with open(victim, "w") as f:
                    f.write("keep")
                os.unlink(second)
                os.symlink(victim, second)                        # someone else's link at the known name
                bar.click(("eggs",))
                with open(victim) as f:
                    self.assertEqual(f.read(), "keep")
                self.assertNotEqual(bar.eggs_path, second)
                with open(bar.eggs_path) as f:
                    self.assertEqual(json.load(f)["eggs"], bar.eggs)


class PipsNotes(unittest.TestCase):
    """The review's notes on S1 and S2: a failed read shows, one rule for old, no flag as a root."""

    def test_a_repo_that_could_not_be_read_draws_a_question_mark(self):
        def foot(ui):
            lines, hits = A.frame(SNAP, size=(W, 20), now=2000.0, ui=ui)
            row = next(y for y, k in hits.items() if k == ("eggs",))
            self.assertEqual(A.cols(A.plain(lines[row])), W)
            return A.plain(lines[row]).rstrip()
        self.assertTrue(foot({"eggs": (0, 0), "eggs_failed": 1}).endswith(A.LOOK["glyphs"]["egg"] + "?"))
        self.assertTrue(foot({"eggs": (2, 0), "eggs_failed": 1}).endswith(A.LOOK["glyphs"]["egg"] + " 2?"))
        self.assertFalse(foot({"eggs": (2, 0)}).endswith("?"))

    def test_the_feed_s_failed_list_is_kept_written_and_drawn(self):
        line = json.dumps({"eggs": [], "failed": ["beta"]})
        bar = A.Bar(eggs_feed=[sys.executable, "-c", "print(%r)" % line])
        t = threading.Thread(target=bar.eggs_follow, daemon=True)
        t.start()
        for _ in range(100):
            if bar.eggs_failed:
                break
            time.sleep(0.05)
        if bar.eggs_proc:
            bar.eggs_proc.terminate()
        self.assertEqual(bar.eggs_failed, ["beta"])
        lines = bar.draw((W, 20))
        self.assertTrue(any(A.plain(l).rstrip().endswith("?") for l in lines))

    def test_the_sidebar_and_the_page_agree_on_which_eggs_are_old(self):
        loader = importlib.machinery.SourceFileLoader("sv_eggs_for_old", os.path.join(os.path.dirname(TOOL), "sessionview-eggs"))
        spec = importlib.util.spec_from_loader("sv_eggs_for_old", loader)
        E = importlib.util.module_from_spec(spec)
        loader.exec_module(E)
        now, days = 1_000_000, 2
        for laid in (0, now - days * 86400, now - days * 86400 - 1, now - 1, now):
            rows = [{"laid": laid}]
            new, old = E.split(rows, days, now)
            self.assertEqual(A.egg_count(rows, days, now), (len(new), len(old)), laid)

    def test_a_root_that_reads_as_a_flag_is_refused(self):
        bar = A.Bar(cfg={"agents_eggs_roots": ["-x", "", "/code", "--follow"]})
        self.assertEqual(bar.eggs_roots, ["/code"])


if __name__ == "__main__":
    unittest.main()
