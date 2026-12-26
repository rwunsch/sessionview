"""sessionview-eggs: the eggs page, a list then one egg, drawn pure and driven by keys."""
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

from tests import support

TOOL = os.path.join(support.BIN, "sessionview-eggs")


def load():
    loader = importlib.machinery.SourceFileLoader("sessionview_eggs_page", TOOL)
    spec = importlib.util.spec_from_loader("sessionview_eggs_page", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


E = load()
K = E.ask_mod()
plain = K.A.plain
NOW = 2_000_000_000
H = 3600


def egg(branch, repo="alpha", laid=NOW - H, title="A title", approval="none", commit="abcdef123456"):
    return {"repo": repo, "path": "/r/" + repo, "branch": branch, "tag": "egg/" + branch,
            "commit": commit, "approval": approval, "laid": laid, "by": "amy", "title": title}


def cp(out="", rc=0):
    return types.SimpleNamespace(stdout=out, stderr="", returncode=rc)


ROWS = [egg("feat/a"), egg("feat/b", laid=NOW - 2 * H), egg("old/c", laid=NOW - 9 * 86400),
        egg("feat/d", repo="beta", laid=NOW - 30 * 60), egg("old/e", repo="gamma", laid=0)]
MSG = ("# The subject\n\nFirst para.\n\nSee <body@h> too.\n\n"
       "Kind: feature\nChange: <change@h>\nKind: second\n")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        env = {"HOME": self.tmp, "TMPDIR": self.tmp, "GIT_CONFIG_GLOBAL": os.devnull,
               "GIT_CONFIG_SYSTEM": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)

    def widths(self, lines, size):
        self.assertEqual(len(lines), size[1])
        for l in lines:
            self.assertEqual(K.A.cols(plain(l)), size[0], repr(plain(l)))


class Pure(Base):
    def test_ago(self):
        self.assertEqual(E.ago(47 * H), "47h")
        self.assertEqual(E.ago(48 * H), "2d")
        self.assertEqual(E.ago(10 * 86400 + 5), "10d")
        self.assertEqual(E.ago(30), "now")

    def test_shown(self):
        self.assertEqual([r["branch"] for r in E.shown(ROWS, 2, NOW)], ["feat/a", "feat/b", "feat/d"])
        self.assertEqual([r["branch"] for r in E.shown(ROWS, 2, NOW, older=True)],
                         ["feat/a", "feat/b", "feat/d", "old/c", "old/e"])

    def test_asks_in(self):
        self.assertEqual(E.asks_in("a <x@h> b <y@h>, <x@h> <no space@h> <nohost>"), ["<x@h>", "<y@h>"])
        self.assertEqual(E.asks_in(""), [])


class Listing(Base):
    def test_head_counts_marker_and_keys(self):
        lines, hits = E.listing(ROWS, 1, (60, 20), now=NOW, days=2)
        text = [plain(l) for l in lines]
        self.assertEqual(text[0].rstrip(), " Eggs: 3 not hatched")
        alpha = next(t for t in text if t.startswith(" alpha"))
        self.assertTrue(alpha.rstrip().endswith("2 eggs"))
        self.assertTrue(next(t for t in text if t.startswith(" beta")).rstrip().endswith("1 egg"))
        marked = [t for t in text if "▸" in t]
        self.assertEqual(len(marked), 1)
        self.assertIn("feat/b", marked[0])
        self.assertTrue(marked[0].rstrip().endswith("2h"))
        self.assertEqual(text[-1].strip(), "↑↓ move   Enter the egg   o older   q close")
        self.widths(lines, (60, 20))

    def test_older_line_and_its_absence(self):
        text = [plain(l) for l in E.listing(ROWS, 0, (60, 20), now=NOW, days=2)[0]]
        self.assertIn(" 2 older in 2 projects · o shows them", [t.rstrip() for t in text])
        text = [plain(l) for l in E.listing(ROWS, 0, (60, 20), now=NOW, days=2, older=True)[0]]
        self.assertEqual(text[0].rstrip(), " Eggs: 5 not hatched")
        self.assertFalse(any("older in" in t for t in text))
        self.assertTrue(any("old/e" in t for t in text))

    def test_hits_both_lines_of_each_egg(self):
        lines, hits = E.listing(ROWS, 0, (60, 20), now=NOW, days=2)
        text = [plain(l) for l in lines]
        eggs = E.shown(ROWS, 2, NOW)
        for i, r in enumerate(eggs):
            rows = sorted(y for y, v in hits.items() if v == i)
            self.assertEqual(len(rows), 2)
            self.assertIn(r["branch"], text[rows[0]])
            self.assertIn(r["title"], text[rows[1]])
            self.assertEqual(rows[1], rows[0] + 1)

    def test_widths_with_wide_and_long_titles(self):
        rows = [egg("x", title="漢字の題名 " * 20), egg("y", title="z" * 200), egg("w" * 90)]
        for size in ((40, 12), (41, 12), (80, 30)):
            self.widths(E.listing(rows, 0, size, now=NOW)[0], size)

    def test_none_shown(self):
        text = [plain(l) for l in E.listing([egg("o", laid=0)], 0, (50, 10), now=NOW)[0]]
        self.assertEqual(text[0].rstrip(), " Eggs: 0 not hatched")
        self.assertEqual(text[1].strip(), "No new eggs.")

    def test_scroll_keeps_the_pick_in_view(self):
        rows = [egg("b%02d" % i, repo="p%d" % (i // 10), laid=NOW - i) for i in range(30)]
        for pick in (0, 15, 29):
            lines, hits = E.listing(rows, pick, (50, 12), now=NOW)
            self.widths(lines, (50, 12))
            text = [plain(l) for l in lines]
            at = [y for y, t in enumerate(text) if "b%02d" % pick in t]
            self.assertEqual(sorted(y for y, v in hits.items() if v == pick), [at[0], at[0] + 1])
            self.assertTrue(any("▸" in t and "b%02d" % pick in t for t in text[1:-1]), pick)
            self.assertIn("Eggs: 30", text[0])
            self.assertIn("q close", text[-1])


class TagText(Base):
    def test_fields(self):
        run = lambda argv, **kw: cp(MSG + "-----BEGIN PGP SIGNATURE-----\nabc\n-----END PGP SIGNATURE-----\n")
        t = E.tag_text("/r", "egg/x", run)
        self.assertEqual(t["subject"], "The subject")
        self.assertEqual(t["body"], "First para.\n\nSee <body@h> too.")
        self.assertEqual(t["trailers"], {"Kind": "feature", "Change": "<change@h>"})

    def test_one_call(self):
        seen = []
        E.tag_text("/r", "egg/x", lambda argv, **kw: seen.append(argv) or cp(MSG))
        self.assertEqual(seen, [["git", "-C", "/r", "for-each-ref", "--format=%(contents)", "refs/tags/egg/x"]])

    def test_no_trailers_when_last_paragraph_is_prose(self):
        t = E.tag_text("/r", "egg/x", lambda argv, **kw: cp("Subj\n\nBody: yes\nand prose\n"))
        self.assertEqual((t["trailers"], t["body"]), ({}, "Body: yes\nand prose"))

    def test_gone_and_failed(self):
        self.assertIsNone(E.tag_text("/r", "egg/x", lambda argv, **kw: cp("")))
        self.assertIsNone(E.tag_text("/r", "egg/x", lambda argv, **kw: cp("x", 128)))

        def boom(argv, **kw):
            raise OSError("no git")
        self.assertIsNone(E.tag_text("/r", "egg/x", boom))

    def test_control_characters_gone(self):
        t = E.tag_text("/r", "egg/x", lambda argv, **kw: cp("S\x1b]0;x\x07\n\nB\x1b]0;x\x07\n\nK: v\x1b]0;x\x07\n"))
        for s in (t["subject"], t["body"], *t["trailers"].values()):
            self.assertNotIn("\x1b", s)
            self.assertNotIn("\x07", s)
        self.assertEqual(t["subject"], "S]0;x")

    def test_a_real_tag(self):
        path = os.path.join(self.tmp, "repo")
        os.makedirs(path)
        for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "first"],
                     ["tag", "-a", "--cleanup=verbatim", "-m", MSG, "egg/feat/x"]):
            r = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
        t = E.tag_text(path, "egg/feat/x")
        self.assertEqual(t["subject"], "The subject")
        self.assertEqual(t["trailers"]["Change"], "<change@h>")
        self.assertIsNone(E.tag_text(path, "egg/feat/gone"))


class Polish(unittest.TestCase):
    def test_a_title_too_long_for_the_list_ends_in_an_ellipsis(self):
        lines, _ = E.listing([egg("a", title="x" * 200)], 0, (40, 10), now=NOW)
        t = [plain(l).rstrip() for l in lines]
        self.assertTrue(any(x.endswith("x…") for x in t), t)
        self.assertEqual([K.A.cols(plain(l)) for l in lines], [40] * 10)

    def test_the_repos_that_could_not_be_read_are_named_in_the_list(self):
        lines, _ = E.listing([egg("a")], 0, (60, 12), now=NOW, failed=["beta", "gamma"])
        self.assertIn(" could not read: beta, gamma", [plain(l).rstrip() for l in lines])
        lines, _ = E.listing([egg("a")], 0, (60, 12), now=NOW)
        self.assertFalse(any("could not read" in plain(l) for l in lines))

    def test_from_reads_failed_and_the_wheel_moves_the_pick_in_the_list(self):
        self.assertEqual(E._rows_of({"eggs": [], "failed": ["a\x1bb", 3]})[2], ["ab"])
        view = E.Eggs([egg("a"), egg("b")])
        view.clock = lambda: NOW
        view.keys("\x1b[<65;1;1M", 20)             # wheel down
        self.assertEqual(view.pick, 1)
        view.keys("\x1b[<64;1;1M", 20)             # wheel up
        self.assertEqual((view.pick, view.view), (0, "list"))


class Typed(unittest.TestCase):
    """What the page tells him to type, and what --from lets in."""

    def test_a_branch_with_shell_words_is_quoted_in_both_commands(self):
        bad = "a;echo${IFS}x|sh"
        text = {"subject": "s", "body": "", "trailers": {}}
        lines, _ = E.egg_page(egg(bad), text, (90, 20), now=NOW)
        t = [plain(l).rstrip() for l in lines]
        self.assertIn(" next      git egg approve 'a;echo${IFS}x|sh'", t)
        self.assertIn(" then      git egg hatch 'a;echo${IFS}x|sh'", t)
        self.assertFalse(any(x.endswith("approve " + bad) or x.endswith("hatch " + bad) for x in t))

    def test_the_page_says_which_folder_the_commands_run_in(self):
        text = {"subject": "s", "body": "", "trailers": {}}
        row = dict(egg("feat/a"), path=os.path.join(os.path.expanduser("~"), "code", "alpha"))
        t = [plain(l).rstrip() for l in E.egg_page(row, text, (90, 20), now=NOW)[0]]
        at = t.index(" in        ~/code/alpha")
        self.assertEqual(t[at + 1], " next      git egg approve feat/a")
        t = [plain(l).rstrip() for l in E.egg_page(egg("feat/a"), text, (90, 20), now=NOW)[0]]
        self.assertIn(" in        /r/alpha", t)

    def test_from_cleans_every_string_of_a_row(self):
        rows, days, failed = E._rows_of({"eggs": [dict(egg("a\x07b"), title="x\x1b]0;PWNED\x07y", repo="r\x9bq")],
                                         "days": 3})
        self.assertEqual((rows[0]["title"], rows[0]["branch"], rows[0]["repo"], days), ("x]0;PWNEDy", "ab", "rq", 3))


class EggPage(Base):
    TEXT = {"subject": "The subject", "body": "Line one.\n\nSee <body@h>.", "trailers": {"Kind": "fix"}}

    def text_of(self, row, text, size=(70, 30), scroll=0):
        lines, most = E.egg_page(row, text, size, scroll, now=NOW)
        self.widths(lines, size)
        return [plain(l).rstrip() for l in lines], most

    def test_fields(self):
        t, most = self.text_of(egg("feat/a"), self.TEXT)
        self.assertEqual(t[0], " egg/feat/a")
        self.assertEqual(t[2], " The subject")
        self.assertTrue(t[4].startswith(" project   alpha") and t[4].endswith("laid 1h ago"))
        self.assertTrue(t[5].startswith(" branch    feat/a") and t[5].endswith("commit abcdef1"))
        self.assertIn(" by        amy", t)
        self.assertIn(" kind      fix", t)
        self.assertIn(" Line one.", t)
        self.assertEqual(most, 0)

    def test_approvals(self):
        for approval, words, nxt in (
                ("none", "none yet", [" next      git egg approve feat/a", " then      git egg hatch feat/a"]),
                ("stale", "stale: laid again since it was approved",
                 [" next      git egg approve feat/a", " then      git egg hatch feat/a"]),
                ("approved", "approved", [" next      git egg hatch feat/a"])):
            t, _ = self.text_of(egg("feat/a", approval=approval), self.TEXT)
            self.assertIn(" approval  " + words, t, approval)
            at = t.index(nxt[0])
            self.assertEqual(t[at:at + len(nxt)], nxt, approval)      # one command a line, in order
            self.assertEqual(sum(1 for x in t if "git egg approve" in x), approval != "approved")

    def test_gone(self):
        t, _ = self.text_of(egg("feat/a", title="Row title"), None)
        self.assertEqual(t[2], " Row title")
        self.assertIn(" gone: hatched or laid again since", t)
        self.assertFalse(any(l.startswith((" approval", " by ", " next")) for l in t))
        self.assertEqual(t[-1], " Space b page   q back")

    def test_its_ask_only_with_an_ask(self):
        t, _ = self.text_of(egg("a"), self.TEXT)
        self.assertEqual(t[-1], " a its ask   Space b page   q back")
        t, _ = self.text_of(egg("a"), dict(self.TEXT, body="no ask here"))
        self.assertEqual(t[-1], " Space b page   q back")
        t, _ = self.text_of(egg("a"), dict(self.TEXT, body="", trailers={"Change": "<c@h>"}))
        self.assertEqual(t[-1], " a its ask   Space b page   q back")

    def test_scroll_and_most(self):
        text = dict(self.TEXT, body="\n".join("line %d" % i for i in range(40)))
        t, most = self.text_of(egg("a"), text, (60, 20))
        head = 13                                   # tag, blank, subject, blank, 8 fields, blank
        self.assertEqual(most, 40 - (20 - head - 1))
        self.assertIn(" line 0", t)
        t, most2 = self.text_of(egg("a"), text, (60, 20), scroll=5)
        self.assertEqual(most2, most)
        self.assertNotIn(" line 4", t)
        self.assertIn(" line 5", t)
        t, _ = self.text_of(egg("a"), text, (60, 20), scroll=999)
        self.assertIn(" line 39", t)

    def test_widths(self):
        text = dict(self.TEXT, subject="漢" * 100, body="x" * 500)
        for size in ((30, 14), (31, 25)):
            self.text_of(egg("w" * 80), text, size)


def ask_run(msg=MSG):
    return lambda argv, **kw: cp(msg)


class Live(Base):
    def eggs(self, rows=ROWS, run=None, call=None):
        e = E.Eggs(rows, 2, run=run or ask_run(), call=call or (lambda argv: 0))
        e.clock = lambda: NOW
        e.frame((100, 40))
        return e

    def test_move_and_ends(self):
        e = self.eggs()
        e.keys("k", 20)
        self.assertEqual(e.pick, 0)
        e.keys("jj", 20)
        self.assertEqual(e.pick, 2)
        e.keys("j\x1b[B", 20)
        self.assertEqual(e.pick, 2)
        e.keys("\x1b[A", 20)
        self.assertEqual(e.pick, 1)

    def test_enter_opens_and_q_goes_back_then_closes(self):
        seen = []
        e = self.eggs(run=lambda argv, **kw: seen.append(argv) or cp(MSG))
        e.keys("j\r", 20)
        self.assertEqual((e.view, e.scroll, e.text["subject"]), ("egg", 0, "The subject"))
        self.assertEqual(seen[-1][-1], "refs/tags/egg/feat/b")
        e.keys("q", 20)
        self.assertEqual(e.view, "list")
        with self.assertRaises(K.Close):
            e.keys("q", 20)
        e.keys("\r", 20)
        e.keys("\x1b", 20)
        self.assertEqual(e.view, "list")

    def test_o_flips_older_and_keeps_pick_in_range(self):
        e = self.eggs()
        e.keys("o", 20)
        self.assertTrue(e.older)
        e.keys("jjjjjj", 20)
        self.assertEqual(E.shown(ROWS, 2, NOW, True)[e.pick]["branch"], "old/e")
        e.keys("o", 20)
        self.assertFalse(e.older)
        self.assertEqual(e.pick, 2)

    def test_press_outside_closes_in_both_views(self):
        e = self.eggs()
        with self.assertRaises(K.Close):
            e.keys("\x1b[<0;1;1M", 20)
        e.keys("\r", 20)
        e.frame((100, 40))
        with self.assertRaises(K.Close):
            e.keys("\x1b[<0;1;1M", 20)

    def test_press_on_an_egg_opens_it(self):
        e = self.eggs()
        left, top = e.at[:2]
        y = max(y for y, v in e.hits.items() if v == 2)     # feat/d's title line
        e.keys("\x1b[<0;%d;%dM" % (left + 5, top + 1 + y + 1), 20)
        self.assertEqual((e.view, e.pick), ("egg", 2))

    def test_paging_in_an_egg(self):
        body = "\n".join("l%d" % i for i in range(100))
        e = self.eggs(run=ask_run("S\n\n" + body + "\n"))
        e.keys("\r", 20)
        e.frame((100, 40))
        e.keys(" ", 30)
        self.assertEqual(e.scroll, 18)
        e.keys("b", 30)
        self.assertEqual(e.scroll, 0)
        e.keys("\x1b[<65;20;10M", 30)
        self.assertEqual(e.scroll, 3)
        e.keys("\x1b[6~", 13)
        self.assertEqual(e.scroll, 4)

    def test_ask(self):
        calls = []
        e = self.eggs(call=lambda argv: calls.append(argv) or 0)
        e.out = io.StringIO()
        e.shown = ["x"]
        e.keys("\ra", 20)
        self.assertEqual(calls, [[os.path.join(os.path.dirname(os.path.realpath(TOOL)), "sessionview-ask"), "<change@h>"]])
        self.assertEqual(e.out.getvalue(), E.LEAVE + E.ENTER)
        self.assertIsNone(e.shown)
        self.assertEqual(E.ENTER, "\x1b[?1049h\x1b[?25l\x1b[?1000h\x1b[?1006h\x1b[2J")
        self.assertEqual(E.LEAVE, "\x1b[?1000l\x1b[?1006l\x1b[0m\x1b[?25h\x1b[?1049l")

    def test_ask_without_one_does_nothing(self):
        calls = []
        e = self.eggs(run=ask_run("S\n\nno ask\n"), call=lambda argv: calls.append(argv) or 0)
        e.out = io.StringIO()
        e.keys("\ra", 20)
        self.assertEqual((calls, e.out.getvalue()), ([], ""))


class Main(Base):
    def run_tool(self, *args):
        env = dict(os.environ, SESSIONVIEW_PYTHON=sys.executable)
        return subprocess.run([TOOL, *args], capture_output=True, text=True, env=env,
                              stdin=subprocess.DEVNULL)

    def test_from_plain(self):
        path = os.path.join(self.tmp, "eggs.json")
        with open(path, "w") as f:
            json.dump({"eggs": [egg("feat/a", laid=0), egg("feat/b", laid=4_000_000_000)], "days": 2}, f)
        r = self.run_tool("--from", path, "--plain", "--cols", "50", "--rows", "12")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout.splitlines()
        self.assertEqual(len(out), 12)
        self.assertEqual(out[0], " Eggs: 1 not hatched")
        self.assertTrue(any("feat/b" in l for l in out))
        self.assertTrue(any("1 older in 1 project" in l for l in out))

    def test_bare_list_too(self):
        path = os.path.join(self.tmp, "eggs.json")
        with open(path, "w") as f:
            json.dump([egg("feat/b", laid=4_000_000_000)], f)
        r = self.run_tool("--from", path, "--plain")
        self.assertEqual((r.returncode, r.stdout.splitlines()[0]), (0, " Eggs: 1 not hatched"))

    def test_bad_file(self):
        path = os.path.join(self.tmp, "bad.json")
        with open(path, "w") as f:
            f.write("{nope")
        for p in (path, os.path.join(self.tmp, "none.json")):
            r = self.run_tool("--from", p, "--plain")
            self.assertEqual(r.returncode, 1)
            self.assertEqual(len(r.stderr.strip().splitlines()), 1)

    def test_no_terminal(self):
        path = os.path.join(self.tmp, "eggs.json")
        with open(path, "w") as f:
            json.dump({"eggs": []}, f)
        r = self.run_tool("--from", path)
        self.assertEqual(r.returncode, 2)
        self.assertIn("--plain prints it once", r.stderr)

    def test_census_still_answers(self):
        r = self.run_tool("--census", self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), {"eggs": [], "failed": []})

    def test_census_does_not_load_the_page(self):
        mod = load()
        self.assertIsNone(mod._K)


if __name__ == "__main__":
    unittest.main()
