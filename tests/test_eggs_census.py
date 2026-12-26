"""sessionview-eggs: the census of open eggs, with real repos and a fake git egg."""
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
    loader = importlib.machinery.SourceFileLoader("sessionview_eggs_census", TOOL)
    spec = importlib.util.spec_from_loader("sessionview_eggs_census", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


E = load()


def cp(out="", rc=0):
    return types.SimpleNamespace(stdout=out, stderr="", returncode=rc)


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

    def git(self, path, *args):
        r = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def repo(self, *parts):
        path = os.path.join(self.tmp, *parts)
        os.makedirs(path)
        self.git(path, "init", "-q")
        self.git(path, "config", "user.name", "t")
        self.git(path, "config", "user.email", "t@example.com")
        self.git(path, "commit", "-q", "--allow-empty", "-m", "first")
        return path


class Fake:
    """A fake run: `git egg tags` answers TAGS (None: fails); counts its calls."""
    def __init__(self, tags, refs="", fp="tip1"):
        self.tags, self.refs, self.fp = tags, refs, fp
        self.egg_calls = 0

    def __call__(self, argv, **kw):
        self.egg_calls += argv[3:4] == ["egg"]
        if "egg" in argv[3:4]:
            return cp(json.dumps(self.tags), 0) if self.tags is not None else cp("", 1)
        if "for-each-ref" in argv and "refs/tags/egg/" in argv:
            return cp(self.refs)
        if "show-ref" in argv:
            return cp("")
        if "config" in argv:
            return cp("main\n")
        if "for-each-ref" in argv:
            return cp(f"refs/heads/main  {self.fp}\n")
        return cp("", 1)


def tag(branch, commit="c1"):
    return {"tag": f"egg/{branch}", "branch": branch, "commit": commit,
            "approval": "ok", "state": "open", "source": "local"}


def ref(branch, date, by="Ann", subj="# Title"):
    return f"refs/tags/egg/{branch}\0{date}\0\0{by}\0{subj}\n"


class Pure(Base):
    def test_clean(self):
        self.assertEqual(E.clean("a\x1b]0;x\x07b"), "a]0;xb")
        self.assertEqual(E.clean("a\n\tb\x00\x7f\x85c"), "a\n\tbc")

    def test_split_boundary(self):
        d = 86400
        rows = [{"laid": 1000 - 3 * d}, {"laid": 1000 - 3 * d - 1}, {"laid": 0}, {"laid": 999}]
        new, old = E.split(rows, 3, 1000)
        self.assertEqual([r["laid"] for r in new], [1000 - 3 * d, 999])
        self.assertEqual([r["laid"] for r in old], [1000 - 3 * d - 1, 0])


class Real(Base):
    def test_repos(self):
        a = self.repo("root", "a")
        self.repo("root", "b")
        os.makedirs(os.path.join(self.tmp, "root", "plain"))
        self.assertEqual(E.repos([os.path.join(self.tmp, "root"), "/no/such"]),
                         sorted([a, os.path.join(self.tmp, "root", "b")]))
        self.assertEqual(E.repos([a]), [a])
        self.assertEqual(E.repos(["/no/such"]), [])
        self.assertEqual(E.repos(["~/root"]), E.repos([os.path.join(self.tmp, "root")]))

    def test_common_and_worktree(self):
        a = self.repo("a")
        wt = os.path.join(self.tmp, "wt")
        self.git(a, "worktree", "add", "-q", wt, "-b", "side")
        self.assertEqual(E.common(a), os.path.realpath(os.path.join(a, ".git")))
        self.assertEqual(E.common(wt), E.common(a))
        self.assertIsNone(E.common(os.path.join(self.tmp, "nope")))

    def test_has_eggs(self):
        a = self.repo("a")
        cd = E.common(a)
        self.assertFalse(E.has_eggs(cd))
        self.git(a, "tag", "-a", "-m", "m", "egg/x")
        self.assertTrue(E.has_eggs(cd))
        self.git(a, "pack-refs", "--all")
        self.assertFalse(os.path.exists(os.path.join(cd, "refs", "tags", "egg")))
        self.assertTrue(E.has_eggs(cd))
        self.git(a, "tag", "-d", "egg/x")
        self.assertFalse(E.has_eggs(cd))

    def test_worktree_counted_once(self):
        a = self.repo("r", "a")
        self.git(a, "tag", "-a", "-m", "m", "egg/x")
        self.git(a, "worktree", "add", "-q", os.path.join(self.tmp, "r", "b"), "-b", "side")
        fake = Fake([tag("x")], ref("x", 100))
        out = E.census([os.path.join(self.tmp, "r")], {}, fake)
        self.assertEqual(len(out["eggs"]), 1)
        self.assertEqual(fake.egg_calls, 1)

    def test_a_worktree_met_first_gives_its_repos_name_and_path(self):
        b = self.repo("r", "b")
        self.git(b, "tag", "-a", "-m", "m", "egg/x")
        self.git(b, "worktree", "add", "-q", os.path.join(self.tmp, "r", "a"), "-b", "side")
        out = E.census([os.path.join(self.tmp, "r")], {}, Fake([tag("x")], ref("x", 100)))
        self.assertEqual([(r["repo"], r["path"]) for r in out["eggs"]], [("b", b)])

    def test_a_folder_name_with_a_control_character_is_cleaned(self):
        a = self.repo("r", "a\x1bb")
        self.git(a, "tag", "-a", "-m", "m", "egg/x")
        out = E.census([os.path.join(self.tmp, "r")], {}, Fake([tag("x")], ref("x", 100)))
        self.assertEqual([(r["repo"], r["path"]) for r in out["eggs"]], [("ab", os.path.join(self.tmp, "r", "ab"))])

    def test_cache_and_hatch(self):
        a = self.repo("r", "a")
        self.git(a, "tag", "-a", "-m", "m", "egg/x")
        root, cache = os.path.join(self.tmp, "r"), {}
        fake = Fake([tag("x")], ref("x", 100))
        self.assertEqual(len(E.census([root], cache, fake)["eggs"]), 1)
        E.census([root], cache, fake)
        self.assertEqual(fake.egg_calls, 1)          # same fingerprint: not read again
        fake.fp = "tip2"
        E.census([root], cache, fake)
        self.assertEqual(fake.egg_calls, 2)          # moved: read again
        self.assertEqual(len(cache), 1)
        self.git(a, "tag", "-d", "egg/x")             # the hatch
        self.assertEqual(E.census([root], cache, fake), {"eggs": [], "failed": []})
        self.assertEqual(cache, {})

    def test_failed_eggs_of_not_cached(self):
        a = self.repo("r", "a")
        self.git(a, "tag", "-a", "-m", "m", "egg/x")
        cache = {}
        out = E.census([os.path.join(self.tmp, "r")], cache, Fake(None))
        self.assertEqual((out, cache), ({"eggs": [], "failed": ["a"]}, {}))   # named, not "no eggs"

    def test_main_census(self):
        a = self.repo("r", "a")
        self.git(a, "tag", "-a", "-m", "# Hello", "egg/x")
        env = dict(os.environ, SESSIONVIEW_PYTHON=sys.executable)
        r = subprocess.run([TOOL, "--census", os.path.join(self.tmp, "r")],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(r.stdout.splitlines()), 1)
        self.assertIn("eggs", json.loads(r.stdout))   # no git egg here: may be empty


class Rows(Base):
    def test_eggs_of_rows(self):
        refs = (ref("a", 200, "Ann", "# Pipe | in it") + ref("b", 300, "Bo", "Esc\x1b[2Jhere")
                + "refs/tags/egg/c\x00\x00150\x00Cy\0plain\n")
        fake = Fake([tag("a"), tag("b"), tag("c")], refs)
        rows = E.eggs_of("/x/repo", fake)
        self.assertEqual([r["branch"] for r in rows], ["b", "a", "c"])
        self.assertEqual(rows[0], {"repo": "repo", "path": "/x/repo", "branch": "b",
                                   "tag": "egg/b", "commit": "c1", "approval": "ok",
                                   "laid": 300, "by": "Bo", "title": "Esc[2Jhere"})
        self.assertEqual(rows[1]["title"], "Pipe | in it")
        self.assertEqual(rows[2]["laid"], 150)
        self.assertIsNone(E.eggs_of("/x/repo", Fake(None)))

    def test_fingerprint(self):
        self.assertEqual(E.fingerprint("/x", Fake([])), ("tip1", ""))
        def bad(argv, **kw):
            return cp("", 128)
        self.assertIsNone(E.fingerprint("/x", bad))

    def test_follow_stops_on_closed_pipe(self):
        class Closed(io.StringIO):
            def write(self, s):
                raise BrokenPipeError
        with mock.patch.object(sys, "stdout", Closed()), \
                mock.patch.object(E.time, "sleep", side_effect=AssertionError("kept looping")):
            self.assertEqual(E.main(["--follow"]), 0)

    def test_follow_prints_on_change_only(self):
        outs = []
        seq = iter([{"eggs": []}, {"eggs": []}, {"eggs": [1]}])
        sleeps = []
        def sleep(n):
            sleeps.append(n)
            if len(sleeps) == 3:
                raise BrokenPipeError
        with mock.patch.object(E, "census", lambda *a, **k: next(seq)), \
                mock.patch.object(E.time, "sleep", sleep), \
                mock.patch.object(E, "_emit", outs.append):
            self.assertEqual(E.main(["--follow", "r"]), 0)
        self.assertEqual(outs, [{"eggs": []}, {"eggs": [1]}])
        self.assertEqual(sleeps[0], E.EVERY)

    def test_follow_ends_when_its_parent_is_gone(self):
        pids = iter([10, 1])
        with mock.patch.object(E, "census", side_effect=[{"eggs": []}, AssertionError("looked again")]), \
                mock.patch.object(E.time, "sleep", lambda n: None), \
                mock.patch.object(E.os, "getppid", lambda: next(pids)), \
                mock.patch.object(E, "_emit", lambda d: None):
            self.assertEqual(E.main(["--follow", "r"]), 0)

    def test_main_args(self):
        with mock.patch.object(sys, "stderr", io.StringIO()) as err:
            self.assertEqual(E.main(["--bogus"]), 2)
            self.assertEqual(E.main(["--census", "-x"]), 2)
        self.assertEqual(len(err.getvalue().splitlines()), 2)
        with mock.patch.object(sys, "stdout", io.StringIO()) as out:
            self.assertEqual(E.main(["--census"]), 0)
            self.assertEqual(json.loads(out.getvalue()), {"eggs": [], "failed": []})
            self.assertEqual(E.main(["-h"]), 0)
        self.assertIn("census of open eggs", out.getvalue())


if __name__ == "__main__":
    unittest.main()
