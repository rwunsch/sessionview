"""bin/sessionview-session: the git tab's CONSOLE (SV-90).

What it is: a console at the bottom of the git tab, a
pane under lazygit, CWD the repo root, minimised by default; focus grows it
to console_height (20 lines by default) and never shrinks it, unfocus
minimises it to one line. Config, not code: a `console: true`
on a `windows` entry (the shipped `git` entry carries it) splits a shell pane
under the tab's own and sizes it with hooks on THAT window only.

Every tmux call is on a private socket (support.private_tmux: `-L sv-test-*`
under a scratch TMUX_TMPDIR); nothing here names or touches a real server.
lazygit is a shim that records its cwd and sleeps, typed BY ITS ABSOLUTE PATH
(the git entry's command, in the scratch home layer): a pane's login shell
re-orders PATH (macOS path_helper), so a bare `lazygit` found the real one.
The test never runs a real lazygit and still sees the command go into pane 0.
"""
import json
import os
import shutil
import subprocess
import time
import unittest

from tests import support

SHELLS = {"bash", "zsh", "sh", "dash", "fish", "ksh"}

LAZYGIT_SHIM = """#!/bin/sh
pwd -P > "$HOME/lazygit-ran"
exec sleep 600
"""


class ConsoleBase(unittest.TestCase):
    TAG = "gitc"
    SHIM_CONFIG = True      # the home layer's git entry types the shim, not `lazygit`

    def setUp(self):
        self._scratch = support.scratch_env()
        env, self.home = self._scratch.__enter__()
        self._pt = support.private_tmux(self.TAG)
        self.pt = self._pt.__enter__()
        self.fx = support.StoreFixtures(os.path.join(self.home, "fx"), self.pt)
        self.env = self.fx.env(env)
        self.shim = os.path.join(self.fx.bin, "lazygit")
        with open(self.shim, "w") as f:
            f.write(LAZYGIT_SHIM)
        os.chmod(self.shim, 0o755)
        self.repo = os.path.realpath(os.path.join(self.home, "code", "alpha"))
        os.makedirs(self.repo)
        subprocess.run(["git", "init", "-q", self.repo], check=True, capture_output=True)
        self.store = self.fx.path("fx-bare")
        if self.SHIM_CONFIG:
            self.home_config(windows=self.template_windows())

    def tearDown(self):
        self._pt.__exit__(None, None, None)
        self._scratch.__exit__(None, None, None)

    # -- config -------------------------------------------------------------
    def home_config(self, **keys):
        """Write the HOME layer (SESSIONVIEW_CONFIG) with KEYS; the template stays under it."""
        with open(self.env["SESSIONVIEW_CONFIG"], "w") as f:
            json.dump(keys, f)

    def template_windows(self):
        """The shipped `windows` list, its git command the shim's absolute path."""
        with open(os.path.join(support.CONFIG, "config.json")) as f:
            rows = json.load(f)["windows"]
        for w in rows:
            if w["name"] == "git":
                self.assertEqual(w["command"], "lazygit")
                w["command"] = self.shim
        return rows

    # -- runs ---------------------------------------------------------------
    def build(self, *extra, name="alpha"):
        r = support.run("sessionview-session", name, "--socket", self.pt.sock, "--store", self.store,
                        "--repo", self.repo, *extra, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    # -- reads --------------------------------------------------------------
    def tm(self, *args):
        r = self.pt.tmux(*args)
        self.assertEqual(r.returncode, 0, (args, r.stderr))
        return r.stdout

    def panes(self, target="=alpha:git"):
        """[{index, id, height, active, path, cmd}] of TARGET's panes, in index order."""
        out = []
        for line in self.tm("list-panes", "-t", target, "-F",
                            "#{pane_index}\t#{pane_id}\t#{pane_height}\t#{pane_active}"
                            "\t#{pane_current_path}\t#{pane_current_command}").splitlines():
            i, pid, h, a, path, cmd = line.split("\t")
            out.append(dict(index=int(i), id=pid, height=int(h), active=a == "1",
                            path=os.path.realpath(path), cmd=cmd))
        return out

    def window_height(self, target="=alpha:git"):
        return int(self.tm("display-message", "-p", "-t", target, "#{window_height}").strip())

    def hooks(self, *args):
        """show-hooks ARGS, as a sorted list of the lines that carry a command."""
        r = self.pt.tmux("show-hooks", *args)
        return sorted(line for line in r.stdout.splitlines() if line.strip())

    def settle(self, check, timeout=3.0):
        """Wait for CHECK() to be true: a hook runs on tmux's own loop, after the command returns."""
        end = time.time() + timeout
        while time.time() < end:
            if check():
                return True
            time.sleep(0.05)
        return check()

    def console_height(self, target="=alpha:git"):
        return self.panes(target)[1]["height"]

    def assert_rows(self, want, target="=alpha:git"):
        ok = self.settle(lambda: self.console_height(target) == want)
        self.assertTrue(ok, f"console {self.console_height(target)} rows, want {want}")

    def assert_one_row(self, target="=alpha:git"):
        ok = self.settle(lambda: self.console_height(target) == 1)
        self.assertTrue(ok, f"console {self.console_height(target)} rows, want 1")


class Build(ConsoleBase):
    """Success criterion 1: two panes, lazygit on top and active, the console a 1-row shell in the repo."""

    @support.needs_host
    def test_two_panes_lazygit_on_top_console_in_repo(self):
        self.build()
        p = self.panes()
        self.assertEqual(len(p), 2, p)
        top, con = p
        self.assertEqual((top["index"], con["index"]), (0, 1))
        self.assertTrue(top["active"], "lazygit lost focus to the console")
        self.assertFalse(con["active"])
        self.assertEqual(con["height"], 1, con)
        self.assertEqual(con["path"], self.repo)
        self.assertIn(con["cmd"], SHELLS, "the console is a plain shell, nothing typed")
        # the tab's command went into pane 0, in the repo
        marker = os.path.join(self.home, "lazygit-ran")
        self.assertTrue(self.settle(lambda: os.path.exists(marker), timeout=5), "lazygit never ran")
        with open(marker) as f:
            self.assertEqual(f.read().strip(), self.repo)
        self.assertTrue(self.settle(lambda: self.panes()[0]["cmd"] == "sleep", timeout=5),
                        f"pane 0 runs {self.panes()[0]['cmd']}, not the lazygit shim")
        self.assertIn(self.panes()[1]["cmd"], SHELLS, "lazygit was typed into the console")

    def test_other_windows_are_one_pane(self):
        self.build()
        for _, n, _ in self.pt.windows("alpha"):
            if n != "git":
                self.assertEqual(len(self.panes(f"=alpha:{n}")), 1, n)


@support.needs_host
class Sizing(ConsoleBase):
    """20 lines on select (console_height's default), 1 row on select back, and a
    select never makes the console smaller; a resize sets an active one to the target."""

    def setUp(self):
        super().setUp()
        self.build()
        self.tm("resize-window", "-t", "=alpha:git", "-x", "100", "-y", "50")
        self.assert_one_row()                   # window-resized with lazygit active: still 1
        self.con = self.panes()[1]["id"]

    def test_select_console_then_back(self):
        self.tm("select-pane", "-t", self.con)
        self.assert_rows(20)
        self.assertTrue(self.panes()[1]["active"])
        self.tm("select-pane", "-t", "=alpha:git.0")
        self.assert_one_row()
        self.tm("select-pane", "-t", self.con)  # and again: the hook is not one-shot
        self.assert_rows(20)

    def test_resize_with_console_active_keeps_the_target(self):
        self.tm("select-pane", "-t", self.con)
        self.assert_rows(20)
        for rows in ("30", "60"):
            self.tm("resize-window", "-t", "=alpha:git", "-y", rows)
            self.assertTrue(self.settle(lambda: abs(self.window_height() - int(rows)) <= 1),
                            f"window is {self.window_height()} rows, asked {rows}")
            self.assert_rows(20)

    def test_a_click_never_shrinks_a_dragged_console(self):
        # dragged taller while lazygit has focus, then clicked into: it keeps its height
        self.tm("resize-pane", "-t", self.con, "-y", "30")
        self.assert_rows(30)
        self.tm("select-pane", "-t", self.con)
        time.sleep(0.3)
        self.assert_rows(30)

    def test_a_resize_sets_an_active_console_to_the_target(self):
        # a resize SETS it (grow-only would ratchet: tmux hands a growing window's rows to the panes)
        self.tm("select-pane", "-t", self.con)
        self.assert_rows(20)
        self.tm("resize-pane", "-t", self.con, "-y", "30")
        self.tm("resize-window", "-t", "=alpha:git", "-x", "90")   # a sidebar toggle, say
        self.assert_rows(20)

    def test_resize_with_lazygit_active_keeps_one_row(self):
        self.tm("resize-window", "-t", "=alpha:git", "-y", "60")
        self.assert_one_row()

    def test_closed_console_is_quiet(self):
        self.tm("kill-pane", "-t", self.con)
        self.assertEqual(len(self.panes()), 1)
        self.tm("select-pane", "-t", "=alpha:git.0")
        self.tm("resize-window", "-t", "=alpha:git", "-y", "40")
        self.tm("split-window", "-v", "-d", "-t", "=alpha:git")      # a pane of the user's own
        self.tm("select-pane", "-t", "=alpha:git.1")
        time.sleep(0.3)
        msgs = self.tm("show-messages")
        self.assertNotIn("can't find", msgs)
        self.assertNotIn("no such", msgs.lower())
        # The guard held: no resize was aimed at the dead console. The message
        # log records each command a hook runs, newest first, so the lines
        # above the kill-pane are the ones after it.
        after = msgs.split(f'kill-pane -t "{self.con}"')[0]
        self.assertNotIn(f'command: resize-pane -t "{self.con}"', after)
        # And no error was queued. With no client attached, a failed hook
        # command becomes a config error that tmux shows on the NEXT attach
        # (a view-mode panel over the pane). A control-mode attach prints it
        # as `%config-error`. Measured on tmux 3.7c, review of do-001:
        # without the guard this prints "can't find pane: %N".
        att = subprocess.Popen(["tmux", "-L", self.pt.sock, "-C", "attach", "-t", "=alpha"],
                               env=self.pt.env(), stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        time.sleep(0.5)
        out, _ = att.communicate("detach\n", timeout=10)
        self.assertNotIn("%config-error", out)
        self.assertNotIn("can't find", out)
        self.assertTrue(self.pt.alive())


@support.needs_host
class Scope(ConsoleBase):
    """Success criterion 3: window hooks on the git window only; nothing global."""

    def test_only_the_git_window_has_hooks(self):
        # a server to measure "before" on: the build would otherwise start it
        self.tm("new-session", "-d", "-s", "seed")
        g, wg = self.hooks("-g"), self.hooks("-wg")
        fe = self.tm("show-options", "-gv", "focus-events")
        self.build()
        self.assertEqual(self.hooks("-g"), g, "a global session hook changed")
        self.assertEqual(self.hooks("-wg"), wg, "a global window hook changed")
        self.assertEqual(self.tm("show-options", "-gv", "focus-events"), fe)
        mine = self.hooks("-w", "-t", "=alpha:git")
        self.assertEqual([h.split("[")[0] for h in mine], ["window-pane-changed", "window-resized"], mine)
        for _, n, _ in self.pt.windows("alpha"):
            if n != "git":
                self.assertEqual(self.hooks("-w", "-t", f"=alpha:{n}"), [], n)
        self.assertEqual(self.hooks("-w", "-t", "=seed:0"), [], "another session's window")
        self.assertEqual(self.hooks("-t", "=alpha"), [], "a session hook")


@support.needs_host
class WindowFlag(ConsoleBase):
    """Success criterion 4: `--window git` into an existing session gives the same tab."""

    def test_window_git_same_shape(self):
        self.tm("new-session", "-d", "-s", "alpha", "-n", "first", "-c", self.repo)
        self.build("--window", "git")
        p = self.panes()
        self.assertEqual(len(p), 2, p)
        self.assertTrue(p[0]["active"])
        self.assertEqual(p[1]["height"], 1)
        self.assertEqual(p[1]["path"], self.repo)
        self.assertEqual(len(self.hooks("-w", "-t", "=alpha:git")), 2)
        self.assertEqual(self.hooks("-w", "-t", "=alpha:first"), [])
        self.tm("resize-window", "-t", "=alpha:git", "-y", "50")
        self.tm("select-pane", "-t", p[1]["id"])
        self.assert_rows(20)

    def test_window_without_console_is_one_pane(self):
        self.tm("new-session", "-d", "-s", "alpha", "-n", "first", "-c", self.repo)
        self.build("--window", "repo")
        self.assertEqual(len(self.panes("=alpha:repo")), 1)
        self.assertEqual(self.hooks("-w", "-t", "=alpha:repo"), [])


class NoConsole(ConsoleBase):
    """Success criterion 5: an entry without `console` builds exactly as before."""

    @support.needs_host
    def test_git_without_console_is_one_pane_no_hooks(self):
        rows = self.template_windows()
        for w in rows:
            w.pop("console", None)
        self.home_config(windows=rows)
        self.build()
        self.assertEqual(len(self.panes()), 1)
        self.assertEqual(self.hooks("-w", "-t", "=alpha:git"), [])

    @support.needs_host
    def test_console_on_another_entry(self):
        """Config, not code: the name `git` is not special; `console` on `repo` gives repo one."""
        rows = self.template_windows()
        for w in rows:
            w["console"] = w["name"] == "repo"
        self.home_config(windows=rows)
        self.build()
        self.assertEqual(len(self.panes("=alpha:git")), 1)
        self.assertEqual(len(self.panes("=alpha:repo")), 2)
        self.assertEqual(self.panes("=alpha:repo")[1]["path"], self.repo)

    def test_print_plan_names_the_console_lines_for_git_only(self):
        plan = self.build("--print").stderr
        splits = [line for line in plan.splitlines() if "split-window" in line]
        self.assertEqual(len(splits), 1, plan)
        self.assertIn("split-window -v -d -l 1 -t =alpha:git -c " + self.repo, splits[0])
        hooks = [line for line in plan.splitlines() if "set-hook" in line]
        self.assertEqual(len(hooks), 2, plan)
        for h in hooks:
            self.assertIn("set-hook -w -t =alpha:git ", h)
            self.assertNotIn(" -g", h)
        self.assertEqual(self.pt.sessions(), [], "--print touched the server")
        rows = self.template_windows()
        for w in rows:
            w.pop("console", None)
        self.home_config(windows=rows)
        plan = self.build("--print").stderr
        self.assertNotIn("split-window", plan)
        self.assertNotIn("set-hook", plan)


class ConfigColumn(ConsoleBase):
    """`sessionview-config windows`: console is a TRAILING column; the seven before it do not move."""
    SHIM_CONFIG = False     # the shipped list, as it is

    def rows(self):
        r = support.run("sessionview-config", "windows", env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return [line.split("\t") for line in r.stdout.splitlines()]

    def test_shipped_git_carries_console(self):
        rows = self.rows()
        self.assertTrue(all(len(r) == 8 for r in rows), rows)
        self.assertEqual({r[1]: r[7] for r in rows}["git"], "true")
        self.assertEqual({r[7] for r in rows if r[1] != "git"}, {"false"})
        git = next(r for r in rows if r[1] == "git")
        self.assertEqual(git[:7], ["50", "git", "has_repo", "repo", "lazygit", "false", "-"])

    def test_only_a_true_bool_turns_it_on(self):
        self.home_config(windows=[
            {"position": 1, "name": "a", "console": True},
            {"position": 2, "name": "b", "console": "yes"},
            {"position": 3, "name": "c", "console": 1},
            {"position": 4, "name": "d"},
        ])
        self.assertEqual([(r[1], r[7]) for r in self.rows()],
                         [("a", "true"), ("b", "false"), ("c", "false"), ("d", "false")])

    def test_store_windows_key_has_the_column(self):
        r = support.run("sessionview-config", "windows", "--key", "store_windows", env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(all(line.split("\t")[7] == "false" for line in r.stdout.splitlines()))


@support.needs_host
class StoreAdd(ConsoleBase):
    """The store view's add path builds configured windows too: a `console` entry gets its pane there."""

    def test_store_add_path_honours_console(self):
        self.tm("new-session", "-d", "-s", "fx-legacy")
        with open(os.path.join(support.CONFIG, "config.json")) as f:
            rows = json.load(f)["store_windows"]
        for w in rows:
            w["console"] = w["name"] == "scripts"
        self.home_config(store_windows=rows)
        r = support.run("sessionview-session", "fx-legacy", "--store-view", "fx-legacy",
                        "--socket", self.pt.sock, "--store", self.fx.path("fx-legacy"), env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        p = self.panes("=fx-legacy:scripts")
        self.assertEqual(len(p), 2, p)
        self.assertEqual(p[1]["height"], 1)
        self.assertEqual(p[1]["path"], os.path.join(self.fx.path("fx-legacy"), "scripts"))
        self.assertEqual(len(self.panes("=fx-legacy:slipbox")), 1)
        self.assertEqual(len(self.hooks("-w", "-t", "=fx-legacy:scripts")), 2)


if __name__ == "__main__":
    unittest.main()


@support.needs_host
class Height(ConsoleBase):
    """console_height: N lines or N% of the window; a bad value says so and uses 20."""

    def built(self, value):
        self.home_config(windows=self.template_windows(), console_height=value)
        r = self.build()
        self.tm("resize-window", "-t", "=alpha:git", "-x", "100", "-y", "50")
        self.assert_one_row()
        self.tm("select-pane", "-t", self.panes()[1]["id"])
        return r

    def test_lines(self):
        self.built("12")
        self.assert_rows(12)

    def test_percent_of_the_window(self):
        self.built("67%")
        self.assert_rows(33)                    # 67% of 50, as tmux's own -y 67% rounds

    def test_a_bad_value_is_named_and_twenty_is_used(self):
        for bad in ("huge", "1", "500", "95%", "5%", "12.5"):
            with self.subTest(bad=bad):
                self.tm("kill-server") if self.pt.sessions() else None
                r = self.built(bad)
                self.assertIn(f"console_height {bad}", r.stderr)
                self.assertIn(self.env["SESSIONVIEW_CONFIG"], r.stderr)    # names the file
                self.assert_rows(20)


@support.needs_host
class Rehook(ConsoleBase):
    """`sessionview console rehook`: open consoles take the current rule; --dry-run changes nothing."""
    OLD = ("if-shell -F '#{{P:#{{?#{{==:#{{pane_id}},{p}}},1,}}}}' {{ if-shell -F '#{{==:#{{pane_id}},{p}}}' "
           "{{ resize-pane -t {p} -y 20% }} {{ resize-pane -t {p} -y 1 }} }}")

    def setUp(self):
        super().setUp()
        self.build()
        self.tm("resize-window", "-t", "=alpha:git", "-x", "100", "-y", "50")
        self.con = self.panes()[1]["id"]
        for hook in ("window-pane-changed", "window-resized"):     # a session built before this change
            self.tm("set-hook", "-w", "-t", "=alpha:git", hook, self.OLD.format(p=self.con))

    def rehook(self, *extra):
        r = support.run("sessionview-console", "rehook", "--socket", self.pt.sock, *extra, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_dry_run_lists_and_changes_nothing(self):
        before = self.hooks("-w", "-t", "=alpha:git")
        out = self.rehook("--dry-run")
        self.assertIn(f"would rehook alpha:", out)
        self.assertIn(f"(console {self.con})", out)
        self.assertEqual(out.count("would rehook"), 1, out)          # the git tab only
        self.assertEqual(self.hooks("-w", "-t", "=alpha:git"), before)

    def test_rehook_sets_the_current_rule(self):
        out = self.rehook()
        self.assertIn(f"rehooked alpha:", out)
        hooks = self.hooks("-w", "-t", "=alpha:git")
        self.assertEqual(len(hooks), 2, hooks)
        for h in hooks:
            self.assertNotIn("20%", h)
        focus = [h for h in hooks if h.startswith("window-pane-changed")]
        self.assertIn("#{e|<:#{pane_height},#{?#{@sv_fit},#{@sv_fit},20}}", focus[0])   # grows only
        self.tm("resize-pane", "-t", self.con, "-y", "30")            # and it behaves: a click keeps 30
        self.tm("select-pane", "-t", self.con)
        time.sleep(0.3)
        self.assert_rows(30)

    def test_a_closed_console_is_left_alone(self):
        self.tm("kill-pane", "-t", self.con)
        out = self.rehook()
        self.assertIn("no console", out)
        self.assertEqual(sum("20%" in h for h in self.hooks("-w", "-t", "=alpha:git")), 2)

    def test_no_server_is_not_an_error(self):
        self.tm("kill-server")
        self.assertIn("no tmux server", self.rehook())


BASH = shutil.which("bash", path="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin")


def bash_44(path):
    if not path:
        return False
    r = subprocess.run([path, "-c", "echo $(( BASH_VERSINFO[0] * 100 + BASH_VERSINFO[1] ))"],
                       capture_output=True, text=True)
    return r.returncode == 0 and r.stdout.strip().isdigit() and int(r.stdout) >= 404


@support.needs_host
@unittest.skipUnless(bash_44(BASH), "SKIPPED: the fit needs bash 4.4+ (PS0); none found (brew install bash)")
class Fit(ConsoleBase):
    """The per-command fit: after each command the console
    sizes to that command, growing or shrinking, capped at two-thirds of the window
    (or console_height when taller); refocus snaps back to the last fit."""
    PROFILE = "PS1='$ '\nexport PATH=/sv-login-marker:$PATH\nalias svx='echo login'\n"

    def setUp(self):
        super().setUp()
        self.env["SHELL"] = BASH                 # the server's default-shell: bash 4.4+
        with open(os.path.join(self.home, ".bash_profile"), "w") as f:
            f.write(self.PROFILE)

    def start(self, **config):
        if config:
            self.home_config(windows=self.template_windows(), **config)
        self.build()
        self.tm("resize-window", "-t", "=alpha:git", "-x", "100", "-y", "50")
        self.con = self.panes()[1]["id"]
        self.tm("select-pane", "-t", self.con)
        self.assertTrue(self.settle(lambda: "$" in self.tm("capture-pane", "-p", "-t", self.con), timeout=5),
                        "the console's prompt never came")

    def run_in_console(self, cmd):
        self.tm("send-keys", "-t", self.con, cmd, "Enter")

    def test_the_console_starts_on_the_fit(self):
        self.start()
        start = self.tm("display-message", "-p", "-t", self.con, "#{pane_start_command}")
        self.assertIn("console.bash", start)

    def test_a_command_grows_it_to_fit(self):
        self.start()
        self.assert_rows(20)
        self.run_in_console("seq 30")
        self.assert_rows(32)                     # its command line, 30 lines, the new prompt
        top = self.tm("capture-pane", "-p", "-t", self.con).splitlines()[0]
        self.assertEqual(top, "$ seq 30")

    def test_a_small_command_shrinks_it(self):
        self.start()
        self.run_in_console("seq 30")
        self.assert_rows(32)
        self.run_in_console("true")
        self.assert_rows(2)                      # just that command: its line and the prompt

    def test_capped_at_two_thirds(self):
        self.start()
        self.run_in_console("seq 100")
        self.assert_rows(33)                     # 2/3 of 50

    def test_console_height_above_the_cap_is_the_cap(self):
        self.start(console_height="80%")
        self.run_in_console("true")              # off the focus height first, so 40 is the fit's
        self.assert_rows(2)
        self.run_in_console("seq 100")
        self.assert_rows(40)                     # 80% of 50, not pulled down to 33

    def test_refocus_snaps_back_to_the_last_fit(self):
        self.start()
        self.run_in_console("seq 5")
        self.assert_rows(7)
        self.tm("select-pane", "-t", "=alpha:git.0")
        self.assert_one_row()
        self.tm("select-pane", "-t", self.con)
        self.assert_rows(7)

    def test_a_two_line_prompt_counts_both_its_rows(self):
        with open(os.path.join(self.home, ".bash_profile"), "w") as f:
            f.write("PS1='top\\n$ '\n")              # the \n escape, as a profile writes it
        self.start()
        self.run_in_console("seq 5")
        self.assert_rows(9)                      # the old prompt's 2 rows, 5 lines, the new prompt's 2
        top = self.tm("capture-pane", "-p", "-t", self.con).splitlines()[:2]
        self.assertEqual(top, ["top", "$ seq 5"])   # the command line is not cut off

    def test_a_prompt_command_after_the_fit_still_reads_the_status(self):
        self.start()
        rc = os.path.join(self.home, "rc.txt")
        # the fit is prepended, so this runs after it, as a prompt that colours by $? does;
        # += appends to a string PROMPT_COMMAND and to an array's first entry alike
        self.run_in_console("PROMPT_COMMAND+=';echo \"rc=$?\" >> ~/rc.txt'")
        self.run_in_console("false")

        def lines():
            if not os.path.exists(rc):
                return []
            with open(rc) as f:
                return f.read().splitlines()
        self.assertTrue(self.settle(lambda: len(lines()) >= 2, timeout=5), "the prompt command never wrote twice")
        self.assertEqual(lines(), ["rc=0", "rc=1"])

    def test_same_startup_as_a_login_pane(self):
        self.start()
        probe = 'printf "%s|%s|%s\\n" "$PATH" "$(alias svx)" "$PS1" > ~/{}.txt'
        self.run_in_console(probe.format("console"))
        # the repo tab: a plain login shell, made by the same run (so the same environment)
        self.assertTrue(self.settle(lambda: "$" in self.tm("capture-pane", "-p", "-t", "=alpha:repo"), timeout=5))
        self.tm("send-keys", "-t", "=alpha:repo", probe.format("login"), "Enter")
        files = [os.path.join(self.home, f"{n}.txt") for n in ("console", "login")]
        self.assertTrue(self.settle(lambda: all(os.path.exists(f) and os.path.getsize(f) for f in files), timeout=5))
        con, login = (open(f).read() for f in files)
        self.assertIn("/sv-login-marker", con)
        self.assertEqual(con, login)
