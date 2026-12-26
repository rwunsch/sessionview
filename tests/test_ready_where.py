"""bin/tmux-sidebar: `ready_where` counts a repo's open eggs (the ready tags
not merged into its default branch) by asking `git egg tags --local --open`,
and never spells a tag prefix itself. Real temp git repos and the real
`git egg` on PATH; the function is loaded into a child process the way
test_pinned_agents does. Without `git egg` on PATH the counting tests are a
loud skip; NoGitEgg builds its own PATH (git, and a stand-in git-egg where
a case needs one) and always runs: missing, failing, none and some."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

from tests import support

SIDEBAR = os.path.join(support.BIN, "tmux-sidebar")
# argv: sidebar path, then one or more repo paths. Prints [[field, n], ...]
# for each path, then the log_err lines it wrote, as one JSON object.
HARNESS = textwrap.dedent('''
    import importlib.machinery, importlib.util, json, sys
    loader = importlib.machinery.SourceFileLoader("sidebar", sys.argv[1])
    spec = importlib.util.spec_from_loader("sidebar", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    errs = []
    m.log_err = lambda where, text: errs.append([where, text])
    vals = [m.ready_where(p, "master") for p in sys.argv[2:]]
    print(json.dumps({"vals": vals, "errs": errs}))
''')

# ready_soon on the render loop: nothing first, the count once its thread lands.
SOON = textwrap.dedent('''
    import importlib.machinery, importlib.util, json, sys, time
    loader = importlib.machinery.SourceFileLoader("sidebar", sys.argv[1])
    spec = importlib.util.spec_from_loader("sidebar", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    d = sys.argv[2]
    out = {"first": m.ready_soon(d, "master")}
    end = time.time() + 20
    while m._READY_ASK and time.time() < end:
        time.sleep(0.02)
    out["then"] = m.ready_soon(d, "master")
    m._READY[(d, "master")] = (0, m._READY[(d, "master")][1])   # expire it
    out["stale"] = m.ready_soon(d, "master")                    # shown while it recounts
    while m._READY_ASK and time.time() < end:
        time.sleep(0.02)
    m.ONESHOT = True
    out["oneshot"] = m.ready_soon(sys.argv[3], "master")        # counted inline
    out["no_default"] = m.ready_soon(d, "")
    print(json.dumps(out))
''')


# The pool: with every slot taken, a badge count waits; freed, it lands.
POOL = textwrap.dedent('''
    import importlib.machinery, importlib.util, json, sys, time
    loader = importlib.machinery.SourceFileLoader("sidebar", sys.argv[1])
    spec = importlib.util.spec_from_loader("sidebar", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    d = sys.argv[2]
    held = 0
    while m._EGGS_POOL.acquire(blocking=False):
        held += 1
    out = {"held": held, "first": m.ready_soon(d, "master")}
    time.sleep(1.5)
    out["while_full"] = m.ready_soon(d, "master")
    out["asked"] = bool(m._READY_ASK)
    for _ in range(held):
        m._EGGS_POOL.release()
    end = time.time() + 20
    while m._READY_ASK and time.time() < end:
        time.sleep(0.02)
    out["then"] = m.ready_soon(d, "master")
    print(json.dumps(out))
''')

# A tick past the 30s: does the count re-run git egg? argv: sidebar, repo.
# Each "tick" expires the cached count (keeping its fingerprint) and asks
# again; the caller reads the shim's call log between ticks.
TICK = textwrap.dedent('''
    import importlib.machinery, importlib.util, json, sys
    loader = importlib.machinery.SourceFileLoader("sidebar", sys.argv[1])
    spec = importlib.util.spec_from_loader("sidebar", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    d, k = sys.argv[2], (sys.argv[2], "master")
    for line in sys.stdin:
        if k in m._READY:
            m._READY[k] = (0,) + m._READY[k][1:]                # 30s on
        print(json.dumps(m.ready_where(d, "master")), flush=True)
''')

class Base(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="sv-rw-")
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.realpath(self._tmp.name)
        self.env = {k: os.environ[k] for k in support.KEEP if k in os.environ}
        self.env.update(HOME=self.root, GIT_CONFIG_NOSYSTEM="1",
                        GIT_CEILING_DIRECTORIES=self.root,
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")

    def git(self, cwd, *args):
        r = subprocess.run(["git", "-C", cwd, *args], env=self.env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def repo(self, name="work", branch="master"):
        d = os.path.join(self.root, name)
        os.makedirs(d)
        self.git(d, "init", "-q", "-b", branch)
        self.git(d, "commit", "-q", "--allow-empty", "-m", "base")
        return d

    def commit_branch(self, d, branch, tags=(), base="master"):
        """Commit on BRANCH off BASE, tag it, return to BASE."""
        self.git(d, "checkout", "-q", "-b", branch, base)
        self.git(d, "commit", "-q", "--allow-empty", "-m", branch)
        for t in tags:
            self.git(d, "tag", t)
        self.git(d, "checkout", "-q", base)

    def run_harness(self, *paths, env=None):
        r = subprocess.run([sys.executable, "-B", "-c", HARNESS, SIDEBAR, *paths],
                           env=env or self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def count(self, d):
        return self.run_harness(d)["vals"][0][1]


class ReadyWhere(Base):

    def setUp(self):
        support.require_git_egg()
        super().setUp()

    def egg_tag(self, d, branch):
        """The name a lay writes for BRANCH, as git egg spells it."""
        return self.git(d, "egg", "tag", branch)

    def test_an_egg_laid_by_name_counts(self):
        d = self.repo()
        self.commit_branch(d, "x", [self.egg_tag(d, "x")])
        self.assertEqual(self.count(d), 1)

    def test_field_is_the_count_and_the_glyph(self):
        d = self.repo()
        self.commit_branch(d, "x", [self.egg_tag(d, "x")])
        field, n = self.run_harness(d)["vals"][0]
        self.assertEqual((field, n), ("1\U0001F95A", 1))

    def test_only_ready(self):
        d = self.repo()
        self.commit_branch(d, "x", ["ready/x"])
        self.assertEqual(self.count(d), 1)

    def test_only_egg(self):
        d = self.repo()
        self.commit_branch(d, "x", ["egg/x"])
        self.assertEqual(self.count(d), 1)

    def test_both_prefixes_count_once(self):
        d = self.repo()
        self.commit_branch(d, "x", ["ready/x", "egg/x"])
        self.assertEqual(self.count(d), 1)

    def test_different_names_count_separately(self):
        d = self.repo()
        self.commit_branch(d, "x", ["ready/x"])
        self.commit_branch(d, "y", ["egg/y"])
        self.assertEqual(self.count(d), 2)

    def test_nested_branch_name_counts(self):
        d = self.repo()
        self.commit_branch(d, "fix/a-b", ["ready/fix/a-b", "egg/fix/a-b"])
        self.assertEqual(self.count(d), 1)

    def test_approved_and_other_tags_do_not_count(self):
        d = self.repo()
        self.commit_branch(d, "x", ["approved/x", "v1.0", "readyish"])
        self.assertEqual(self.run_harness(d)["vals"][0], ["", 0])

    def test_merged_egg_does_not_count(self):
        d = self.repo()
        self.commit_branch(d, "x", ["ready/x"])
        self.commit_branch(d, "y", ["ready/y"])
        self.git(d, "merge", "-q", "--ff-only", "x")
        self.assertEqual(self.count(d), 1)

    def test_local_master_behind_origin_counts_against_origin(self):
        up = self.repo("up")
        clone = os.path.join(self.root, "clone")
        self.git(self.root, "clone", "-q", up, clone)
        # origin merges the tagged branch; the clone's local master stays behind
        self.commit_branch(up, "x", ["ready/x"])
        self.git(up, "merge", "-q", "--ff-only", "x")
        self.git(clone, "fetch", "-q", "--tags", "origin")
        self.assertNotEqual(self.git(clone, "rev-parse", "master"),
                            self.git(clone, "rev-parse", "origin/master"))
        self.assertEqual(self.count(clone), 0)

    def test_no_remote_tracking_ref_uses_local_default(self):
        d = self.repo()
        self.commit_branch(d, "x", ["ready/x"])
        self.assertEqual(self.count(d), 1)
        self.git(d, "merge", "-q", "--ff-only", "x")
        # fresh path: the 30s cache is per process, so a new child re-counts
        self.assertEqual(self.count(d), 0)

    def test_no_default_branch_to_measure_against_is_could_not_tell(self):
        """No origin/HEAD, no master, no main: an egg cannot be placed. "?",
        as before, never a silent "" that reads as nothing ready."""
        d = self.repo(branch="trunk")
        self.commit_branch(d, "x", ["ready/x"], base="trunk")
        out = self.run_harness(d)
        self.assertEqual(out["vals"][0], ["?\U0001F95A", None])
        self.assertEqual(out["errs"], [])

    def test_not_a_repo_is_nothing(self):
        d = os.path.join(self.root, "plain")
        os.makedirs(d)
        out = self.run_harness(d)
        self.assertEqual(out["vals"][0], ["", 0])
        self.assertEqual(out["errs"], [])

    def test_render_loop_never_waits_for_the_count(self):
        d = self.repo()
        self.commit_branch(d, "x", ["ready/x"])
        e = self.repo("other")
        self.commit_branch(e, "y", ["egg/y"])
        r = subprocess.run([sys.executable, "-B", "-c", SOON, SIDEBAR, d, e],
                           env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["first"], ["", 0])          # nothing counted yet
        self.assertEqual(out["then"][1], 1)
        self.assertEqual(out["stale"][1], 1)             # the old count, while it recounts
        self.assertEqual(out["oneshot"][1], 1)           # --once counts inline
        self.assertEqual(out["no_default"], ["", 0])


    def test_badge_counts_share_the_bounded_pool(self):
        """A badge count takes a slot of the pool the picker's counts use, so
        a sidebar of many projects never runs a git egg per project at once."""
        d = self.repo()
        self.commit_branch(d, "x", ["ready/x"])
        r = subprocess.run([sys.executable, "-B", "-c", POOL, SIDEBAR, d],
                           env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["held"], 4)
        self.assertEqual(out["first"], ["", 0])
        self.assertEqual(out["while_full"], ["", 0])     # waiting for a slot
        self.assertTrue(out["asked"])                    # and not asked twice
        self.assertEqual(out["then"][1], 1)

class Fingerprint(Base):
    """After 30s the badge re-runs git egg only when what git egg reads has
    moved: a tag, or the commit it measures against. A shim `git-egg` first
    on PATH logs each call and hands it to the real one."""

    def setUp(self):
        support.require_git_egg()
        super().setUp()
        real = shutil.which("git-egg", path=self.env.get("PATH"))
        if not real:
            self.skipTest("SKIPPED: git egg is a git builtin here, not a git-egg on PATH")
        shim = os.path.join(self.root, "shim")
        os.makedirs(shim)
        self.calls = os.path.join(self.root, "calls")
        with open(os.path.join(shim, "git-egg"), "w") as fh:
            fh.write(f'#!/bin/sh\necho "$*" >> "{self.calls}"\nexec "{real}" "$@"\n')
        os.chmod(os.path.join(shim, "git-egg"), 0o755)
        self.env["PATH"] = shim + os.pathsep + self.env.get("PATH", "")

    def n_calls(self):
        if not os.path.exists(self.calls):
            return 0
        with open(self.calls) as fh:
            return len(fh.read().splitlines())

    def ticker(self, d):
        p = subprocess.Popen([sys.executable, "-B", "-c", TICK, SIDEBAR, d],
                             env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        self.addCleanup(p.communicate, timeout=10)    # closes stdin: it exits; reaps the pipes
        def tick():
            p.stdin.write("\n")
            p.stdin.flush()
            line = p.stdout.readline()
            self.assertTrue(line, p.stderr.read() if p.poll() is not None else "no answer")
            return json.loads(line)[1]
        return tick

    def test_unchanged_repo_does_not_rerun_git_egg(self):
        d = self.repo()
        self.commit_branch(d, "x", ["ready/x"])
        tick = self.ticker(d)
        self.assertEqual(tick(), 1)
        self.assertEqual(self.n_calls(), 1)
        self.assertEqual([tick(), tick()], [1, 1])
        self.assertEqual(self.n_calls(), 1)            # same fingerprint: kept

    def test_a_new_tag_reruns_git_egg(self):
        d = self.repo()
        self.commit_branch(d, "x", ["ready/x"])
        tick = self.ticker(d)
        self.assertEqual(tick(), 1)
        self.commit_branch(d, "y", ["egg/y"])
        self.assertEqual(tick(), 2)
        self.assertEqual(self.n_calls(), 2)

    def test_a_moved_default_tip_reruns_git_egg(self):
        d = self.repo()
        self.commit_branch(d, "x", ["ready/x"])
        tick = self.ticker(d)
        self.assertEqual(tick(), 1)
        self.git(d, "merge", "-q", "--ff-only", "x")
        self.assertEqual(tick(), 0)                    # merged: spent
        self.assertEqual(self.n_calls(), 2)

    def test_a_moved_origin_head_reruns_and_local_master_does_not(self):
        up = self.repo("up")
        self.commit_branch(up, "x", ["ready/x"])
        clone = os.path.join(self.root, "clone")
        self.git(self.root, "clone", "-q", up, clone)
        tick = self.ticker(clone)
        self.assertEqual(tick(), 1)
        # local master moves; origin/HEAD is what git egg reads: kept
        self.git(clone, "commit", "-q", "--allow-empty", "-m", "local")
        self.assertEqual(tick(), 1)
        self.assertEqual(self.n_calls(), 1)
        # origin merges x and the clone fetches: origin/HEAD moved
        self.git(up, "merge", "-q", "--ff-only", "x")
        self.git(clone, "fetch", "-q", "origin")
        self.assertEqual(tick(), 0)
        self.assertEqual(self.n_calls(), 2)

    def test_a_dangling_origin_head_that_resolves_reruns_git_egg(self):
        """origin/HEAD names a ref that is gone (a renamed default, pruned):
        git egg measures against nothing, while the fingerprint falls back
        to local master. When origin/HEAD resolves again to the very commit
        local master holds, the fingerprint does not move, but git egg's
        answer does. It is safe only because an egg git egg cannot measure
        is "unknown", shown as "?", and a "?" is always re-run. Count
        "unknown" as open and this goes stale."""
        d = self.repo()
        self.commit_branch(d, "x", ["ready/x"])
        self.git(d, "merge", "-q", "--ff-only", "x")
        self.git(d, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/master")
        tick = self.ticker(d)
        self.assertIsNone(tick())                      # nothing to measure: ?
        self.git(d, "update-ref", "refs/remotes/origin/master", "master")
        self.assertEqual(tick(), 0)                    # measured now: spent
        self.assertEqual(self.n_calls(), 2)

    def test_could_not_tell_is_always_rerun(self):
        """A "?" re-runs git egg every tick: what would fix it moves no ref."""
        d = self.repo(branch="trunk")
        self.commit_branch(d, "x", ["ready/x"], base="trunk")
        tick = self.ticker(d)
        self.assertEqual([tick(), tick()], [None, None])
        self.assertEqual(self.n_calls(), 2)


class NoGitEgg(Base):
    """Missing and failing are told apart. A git with no `git egg` at all
    shows no badge ("" and 0, as for nothing ready): a stranger without the
    extension sees no noise. An installed git egg that fails shows "?",
    never a silent "". Either is logged once, not per repo or per refresh.
    Each test builds its own PATH: git, plus a stand-in git-egg where the
    case needs one, so they all run with or without a real git egg."""

    def bare_path(self, egg=None):
        """A PATH dir holding git and, when EGG (a shell body) is given, a
        git-egg running it. Returns the dir."""
        git = shutil.which("git", path=self.env.get("PATH"))
        if not git:
            self.skipTest("SKIPPED: needs git on PATH")
        bare = os.path.join(self.root, "bin")
        os.makedirs(bare)
        os.symlink(git, os.path.join(bare, "git"))
        if egg is not None:
            self.install_egg(bare, egg)
        return bare

    def install_egg(self, bare, body):
        f = os.path.join(bare, "git-egg")
        with open(f, "w") as fh:
            fh.write("#!/bin/sh\n" + body + "\n")
        os.chmod(f, 0o755)

    def three(self, env):
        """ready_where on two repos, one asked twice: (vals, errs)."""
        a = self.repo("a")
        self.commit_branch(a, "x", ["ready/x"])
        b = self.repo("b")
        out = self.run_harness(a, b, a + "/", env=env)
        return out["vals"], out["errs"]

    def test_missing_git_egg_is_no_badge_and_logs_once(self):
        vals, errs = self.three(dict(self.env, PATH=self.bare_path()))
        self.assertEqual(vals, [["", 0]] * 3)
        self.assertEqual(len(errs), 1, errs)
        where, text = errs[0]
        self.assertEqual(where, "ready_where")
        self.assertIn("git egg is not installed", text)

    def test_missing_under_a_translated_git_is_still_no_badge(self):
        """git's "is not a git command" is translated: missing is told by
        git's own command list, not by reading that sentence."""
        bare = self.bare_path()
        real = os.path.realpath(os.path.join(bare, "git"))
        os.unlink(os.path.join(bare, "git"))
        with open(os.path.join(bare, "git"), "w") as fh:
            fh.write('#!/bin/sh\nfor a in "$@"; do [ "$a" = egg ] && '
                     '{ echo "git: \'egg\' ist kein Git-Befehl." >&2; exit 1; }; done\n'
                     f'exec "{real}" "$@"\n')
        os.chmod(os.path.join(bare, "git"), 0o755)
        vals, errs = self.three(dict(self.env, PATH=bare))
        self.assertEqual(vals, [["", 0]] * 3)
        self.assertEqual(len(errs), 1, errs)

    def test_failing_git_egg_is_could_not_tell_and_logs_once(self):
        bare = self.bare_path('echo "boom: cannot read tags" >&2; exit 3')
        vals, errs = self.three(dict(self.env, PATH=bare))
        self.assertEqual([v[1] for v in vals], [None, None, None])
        self.assertTrue(all(v[0].startswith("?") for v in vals), vals)
        self.assertEqual(len(errs), 1, errs)
        where, text = errs[0]
        self.assertEqual(where, "ready_where")
        self.assertIn("boom: cannot read tags", text)

    def test_a_failing_alias_egg_is_installed_not_missing(self):
        """git finds an egg by alias too: one that fails is "?", not hidden."""
        with open(os.path.join(self.root, ".gitconfig"), "w") as fh:
            fh.write("[alias]\n\tegg = !false\n")
        vals, _ = self.three(dict(self.env, PATH=self.bare_path()))
        self.assertEqual([v[1] for v in vals], [None, None, None])

    def test_present_with_no_eggs_is_no_badge(self):
        bare = self.bare_path("echo '[]'")
        vals, errs = self.three(dict(self.env, PATH=bare))
        self.assertEqual(vals, [["", 0]] * 3)
        self.assertEqual(errs, [])

    def test_present_with_eggs_is_the_count(self):
        rows = [{"branch": "x", "state": "open"}, {"branch": "x", "state": "open"},
                {"branch": "y", "state": "open"}]
        bare = self.bare_path(f"echo '{json.dumps(rows)}'")
        vals, errs = self.three(dict(self.env, PATH=bare))
        self.assertEqual(vals, [["2\U0001F95A", 2]] * 3)   # x counted once
        self.assertEqual(errs, [])

    def test_missing_is_rerun_so_installing_git_egg_shows(self):
        """Missing is never kept on a fingerprint: installing git egg moves
        no ref, so a kept "nothing" would never be counted again."""
        bare = self.bare_path()
        env = dict(self.env, PATH=bare)
        d = self.repo()
        self.commit_branch(d, "x", ["ready/x"])
        p = subprocess.Popen([sys.executable, "-B", "-c", TICK, SIDEBAR, d],
                             env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        self.addCleanup(p.communicate, timeout=10)
        def tick():
            p.stdin.write("\n")
            p.stdin.flush()
            line = p.stdout.readline()
            self.assertTrue(line, p.stderr.read() if p.poll() is not None else "no answer")
            return json.loads(line)
        self.assertEqual(tick(), ["", 0])
        self.assertEqual(tick(), ["", 0])
        self.install_egg(bare, """echo '[{"branch": "x", "state": "open"}]'""")
        self.assertEqual(tick(), ["1\U0001F95A", 1])

    def test_the_sidebar_never_spells_a_tag_prefix(self):
        with open(SIDEBAR, encoding="utf-8") as fh:
            src = fh.read()
        for p in ("ready/", "egg/", "refs/tags"):
            self.assertNotIn(p, src)


if __name__ == "__main__":
    unittest.main()
