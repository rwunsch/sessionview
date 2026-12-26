"""sessionview agents: what a click runs, with tmux stubbed.

A click moves this frame's own terminal and no other. jump_argv() says the
exact tmux commands; every one that acts on a client names the pinned tty,
because the feed holds a control client on each realm server and an
untargeted switch or detach may act on that one. The classic sidebar's
move_client() is run beside it, in its own process, and must issue the same
command for the same target.
"""
import importlib.machinery
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests import support

TOOL = os.path.join(support.BIN, "sessionview-agents")
CLASSIC = os.path.join(support.BIN, "tmux-sidebar")
TTY = "/dev/ttys042"


def load():
    loader = importlib.machinery.SourceFileLoader("sessionview_agents_live", TOOL)
    spec = importlib.util.spec_from_loader("sessionview_agents_live", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


A = load()

# The classic sidebar is never imported into this process: it reads its
# config and state at import. It runs in a child with a scratch HOME, its
# client and its subprocess.run stubbed, and prints what it would have run.
HARNESS = (
    "import importlib.machinery, importlib.util, json, sys\n"
    "loader = importlib.machinery.SourceFileLoader('sidebar', sys.argv[1])\n"
    "spec = importlib.util.spec_from_loader('sidebar', loader)\n"
    "m = importlib.util.module_from_spec(spec); loader.exec_module(m)\n"
    "ran = []\n"
    "m.client_where = lambda: (sys.argv[2], sys.argv[3])\n"
    "m.subprocess.run = lambda argv, *a, **k: ran.append(list(argv))\n"
    "m.move_client(sys.argv[4], sys.argv[5])\n"
    "print(json.dumps(ran))\n")


def classic_move(here, tty_, server, session):
    with support.scratch_env() as (env, home):
        env.pop("SESSIONVIEW_FRAME", None)
        r = subprocess.run([sys.executable, "-B", "-c", HARNESS, CLASSIC, here, tty_, server, session],
                           env=env, capture_output=True, text=True, timeout=60, cwd=home)
    if r.returncode != 0:
        raise AssertionError(r.stderr[-600:])
    return json.loads(r.stdout.strip().splitlines()[-1])


class JumpArgv(unittest.TestCase):
    def test_same_server_switches_the_pinned_client(self):
        self.assertEqual(A.jump_argv("default", TTY, "default", "main"),
                         [["tmux", "-L", "default", "switch-client", "-c", TTY, "-t", "=main"]])

    def test_another_server_replaces_the_pinned_client(self):
        self.assertEqual(A.jump_argv("default", TTY, "kin", "main", tmux_bin="/opt/bin/tmux"),
                         [["tmux", "-L", "default", "detach-client", "-t", TTY, "-E",
                           "exec /opt/bin/tmux -L kin attach -t =main"]])

    def test_every_client_act_names_the_tty(self):
        for server in ("default", "kin", "/Users/Shared/tmux/kin"):
            for argv in A.jump_argv("default", TTY, server, "main", "%7"):
                verb = argv[3]
                if verb == "switch-client":
                    self.assertEqual(argv[argv.index("-c") + 1], TTY, argv)
                elif verb == "detach-client":
                    self.assertEqual(argv[argv.index("-t") + 1], TTY, argv)
                else:
                    self.assertIn(verb, ("select-window", "select-pane"), argv)

    def test_a_pane_is_selected_on_its_own_server_before_the_move(self):
        cmds = A.jump_argv("default", TTY, "kin", "main", "%7")
        self.assertEqual(cmds[:2], [["tmux", "-L", "kin", "select-window", "-t", "%7"],
                                    ["tmux", "-L", "kin", "select-pane", "-t", "%7"]])
        self.assertEqual(cmds[2][3], "detach-client")
        self.assertEqual(len(cmds), 3)

    def test_a_server_named_by_its_path_is_reached_by_S(self):
        path = "/Users/Shared/tmux/kin"
        cmds = A.jump_argv("default", TTY, path, "my space", "%1")
        self.assertEqual(cmds[0][:3], ["tmux", "-S", path])
        self.assertEqual(cmds[-1][-1], "exec tmux -S /Users/Shared/tmux/kin attach -t ='my space'")
        self.assertEqual(A.jump_argv(path, TTY, path, "main")[0][:4], ["tmux", "-S", path, "switch-client"])

    def test_no_tty_or_no_known_server_moves_nothing(self):
        self.assertEqual(A.jump_argv("default", "", "kin", "main", "%7"), [])
        self.assertEqual(A.jump_argv("", TTY, "kin", "main", "%7"), [])


class ClassicParity(unittest.TestCase):
    """The same target, the same command, from both sidebars."""

    def test_same_server(self):
        self.assertEqual(classic_move("default", TTY, "default", "main"),
                         A.jump_argv("default", TTY, "default", "main"))

    def test_another_server(self):
        tmux_bin = shutil.which("tmux") or "tmux"
        self.assertEqual(classic_move("default", TTY, "tm-store-demo", "my space"),
                         A.jump_argv("default", TTY, "tm-store-demo", "my space", tmux_bin=tmux_bin))


class PageArgv(unittest.TestCase):
    """page_argv(): the one tmux command an ask's page is opened with."""

    def test_a_popup_on_the_named_client_that_stays_up_when_the_page_fails(self):
        with mock.patch.object(A, "ROOT", "/opt/sv"):
            argv = A.page_argv("default", TTY, "<a b@host>")
        self.assertEqual(argv[:7], ["tmux", "-L", "default", "display-popup", "-c", TTY, "-EE"])
        self.assertEqual(argv[argv.index("-w") + 1], "100%")      # the page draws its own box of PAGE_SIZE
        self.assertEqual(argv[argv.index("-h") + 1], "100%")
        self.assertEqual(shlex.split(argv[-1]), ["/opt/sv/bin/sessionview-ask", "<a b@host>"])   # one shell word each

    def test_the_popup_has_no_border_so_a_click_outside_the_box_reaches_the_page(self):
        argv = A.page_argv("default", TTY, "<a@h>")
        self.assertIn("-B", argv)
        self.assertNotIn("-b", argv)

    def test_the_environment_rides_in_by_e_and_a_path_server_by_S(self):
        argv = A.page_argv("/Users/Shared/tmux/kin", TTY, "<a@h>", env={"PATH": "/x:/y", "SESSIONVIEW_ATOM": "/a tom"})
        self.assertEqual(argv[:3], ["tmux", "-S", "/Users/Shared/tmux/kin"])
        flags = [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == "-e"]
        self.assertEqual(flags, ["PATH=/x:/y", "SESSIONVIEW_ASK_CLIENT=" + TTY,
                                 "SESSIONVIEW_ASK_SERVER=/Users/Shared/tmux/kin", "SESSIONVIEW_ATOM=/a tom"])


class Where(unittest.TestCase):
    def test_the_pinned_client_is_found_among_the_feeds_own(self):
        rows = {"default": "\tmain\t%0\n/dev/ttys001\tmain\t%1\n",       # a control client has no tty
                "kin": "/dev/ttys001\tother\t%4\n" + TTY + "\tmain\t%9\n"}
        asked = []

        def run(argv):
            asked.append(argv)
            return rows[argv[2]]
        self.assertEqual(A.where(TTY, ["default", "kin"], run), ("kin", "main", "%9"))
        self.assertEqual(asked[0], ["tmux", "-L", "default", "list-clients", "-F",
                                    "#{client_tty}\t#{session_name}\t#{pane_id}"])

    def test_a_client_on_no_server_is_nowhere(self):
        self.assertEqual(A.where(TTY, ["default"], lambda argv: "/dev/ttys001\tmain\t%1\n"), ("", "", ""))

    def test_no_pin_asks_nothing(self):
        asked = []
        self.assertEqual(A.where("", ["default"], asked.append), ("", "", ""))
        self.assertEqual(asked, [])


class Place(unittest.TestCase):
    CLIENTS = [{"tty": "/dev/ttys001", "server": "default", "session": "main", "pane": "%1"},
               {"tty": TTY, "server": "tm-x", "session": "x", "pane": "%9"}]

    def test_the_feeds_clients_say_where_the_pinned_client_is(self):
        self.assertEqual(A.place({"clients": self.CLIENTS}, TTY), ("tm-x", "x", "%9"))

    def test_a_client_the_feed_does_not_hold_is_none_not_nowhere(self):
        self.assertIsNone(A.place({"clients": self.CLIENTS[:1]}, TTY))
        self.assertIsNone(A.place({"clients": None}, TTY))
        self.assertIsNone(A.place({}, TTY))                      # an older feed has no such key
        self.assertIsNone(A.place({"clients": self.CLIENTS}, ""))


def seat(name, pane, server="default", session="main", ask=""):
    return {"name": name, "state": "working", "pane": pane, "server": server, "session": session,
            "since": 1000, "reason": "", "ask": ask}


class Clicks(unittest.TestCase):
    """Bar.click and Bar.take with a recorded run and a pin file; no terminal, no feed."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.pin = os.path.join(self.tmp.name, "frame.tty")
        with open(self.pin, "w", encoding="utf-8") as f:
            f.write(TTY + "\n")
        patch = mock.patch.dict(os.environ, {"SESSIONVIEW_PIN": self.pin})
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("SESSIONVIEW_FRAME", None)
        self.ran = []
        self.answers = {}

        def run(argv):
            self.ran.append(list(argv))
            return self.answers.get(argv[3] if len(argv) > 3 else "", "")
        self.spawned = []
        self.bar = A.Bar(run=run, spawn=lambda argv: self.spawned.append(list(argv)) or True)
        self.addCleanup(os.close, self.bar.wake_r)
        self.addCleanup(os.close, self.bar.wake_w)
        self.bar.focus = ("default", "main", "%0")
        self.bar.snap = {"servers": [{"name": "default", "label": "kin"}, {"name": "tm-x", "label": "x"}],
                         "sessions": [{"server": "default", "name": "main"}, {"server": "tm-x", "name": "x"}],
                         "realms": {"kin": [{"name": "p", "seats": [seat("amy-b4", "%12", ask="<a1@host>")]}],
                                    "x": [{"name": "q", "seats": [seat("bob-5c", "%3", "tm-x", "x")]}]}}

    def client_acts(self):
        return [a for a in self.ran if a[0] == "tmux" and a[3] in ("switch-client", "detach-client")]

    def test_a_feed_line_moves_the_gold_bar_and_asks_tmux_nothing(self):
        self.bar.ui["realm"] = "kin"                             # a held pick
        self.bar.heard(dict(self.bar.snap, clients=[{"tty": TTY, "server": "tm-x", "session": "x", "pane": "%3"}]))
        self.assertEqual(self.bar.focus, ("tm-x", "x", "%3"))
        self.assertIsNone(self.bar.ui["realm"])                  # another server: its realm shows again
        self.assertFalse(self.bar.seek())
        self.assertEqual(self.ran, [])

    def test_a_feed_line_that_does_not_hold_the_client_leaves_it_where_it_was(self):
        self.bar.heard(dict(self.bar.snap, clients=[]))
        self.assertEqual(self.bar.focus, ("default", "main", "%0"))

    def test_a_client_the_feed_does_not_hold_is_looked_for_on_two_servers_only(self):
        self.bar.focus = ("tm-plain", "p", "%1")                 # a server with no realm label
        self.answers = {"list-clients": TTY + "\tp\t%4\n"}
        self.assertTrue(self.bar.seek())
        self.assertEqual(self.bar.focus, ("tm-plain", "p", "%4"))
        self.assertEqual([a[:4] for a in self.ran], [["tmux", "-L", "tm-plain", "list-clients"]])
        self.ran.clear()
        self.answers = {}
        self.bar.seek()
        self.assertEqual([a[2] for a in self.ran], ["tm-plain", "default"])
        self.assertEqual(self.bar.focus, ("", "", ""))

    def test_no_pin_looks_for_nothing(self):
        os.environ["SESSIONVIEW_PIN"] = os.path.join(self.tmp.name, "absent")
        self.assertFalse(self.bar.seek())
        self.assertEqual(self.ran, [])

    def test_an_agent_click_moves_the_pinned_client_to_its_pane(self):
        self.bar.click(("agent", "default", "main", "%12"))
        tmux = [a for a in self.ran if a[0] == "tmux"]
        self.assertEqual(tmux, [["tmux", "-L", "default", "select-window", "-t", "%12"],
                                ["tmux", "-L", "default", "select-pane", "-t", "%12"],
                                ["tmux", "-L", "default", "switch-client", "-c", TTY, "-t", "=main"]])
        self.assertEqual(self.bar.focus, ("default", "main", "%12"))

    def test_a_space_on_another_server_replaces_the_client(self):
        self.bar.click(("space", "tm-x", "x"))
        acts = self.client_acts()
        self.assertEqual(len(acts), 1)
        self.assertEqual(acts[0][:7], ["tmux", "-L", "default", "detach-client", "-t", TTY, "-E"])
        self.assertTrue(acts[0][7].endswith(" -L tm-x attach -t =x"), acts[0][7])
        self.assertEqual(self.bar.focus[:2], ("tm-x", "x"))

    def test_the_session_gets_the_frames_look_on_its_own_server(self):
        with mock.patch.object(A, "ROOT", support.REPO):  # the suite may run under an installed ROOT
            self.bar.click(("space", "tm-x", "x"))
        looks = [a for a in self.ran if a[0] == "sh"]
        self.assertEqual(len(looks), 1)
        self.assertEqual(looks[0][4:], ["x", os.path.join(support.REPO, "tmux", "frame.conf"), "-L", "tm-x"])

    def test_an_ask_click_opens_its_page_over_the_pinned_terminal_and_moves_nothing(self):
        with mock.patch.object(A, "ROOT", support.REPO):
            self.bar.click(("ask", "<a1@host>"))
        self.assertEqual(self.ran, [])                           # nothing waited for, no client moved
        self.assertEqual(self.bar.focus, ("default", "main", "%0"))
        (argv,) = self.spawned
        self.assertEqual(argv[:6], ["tmux", "-L", "default", "display-popup", "-c", TTY])
        self.assertEqual(argv[-1], shlex.join([os.path.join(support.BIN, "sessionview-ask"), "<a1@host>"]))

    def test_in_a_frame_the_page_opens_over_the_frames_own_client(self):
        os.environ["SESSIONVIEW_FRAME"] = "sv-frame:frame-1"
        self.addCleanup(os.environ.pop, "SESSIONVIEW_FRAME", None)
        self.answers = {"list-clients": "/dev/ttys001\n/dev/ttys009\n"}
        self.bar.click(("ask", "<a1@host>"))
        self.assertEqual(self.ran, [["tmux", "-L", "sv-frame", "list-clients", "-t", "=frame-1",
                                     "-F", "#{client_name}"]])
        self.assertEqual(self.spawned[0][:6], ["tmux", "-L", "sv-frame", "display-popup", "-c", "/dev/ttys001"])

    def test_no_terminal_opens_no_page_and_says_so(self):
        os.environ["SESSIONVIEW_PIN"] = os.path.join(self.tmp.name, "absent")
        self.bar.click(("ask", "<a1@host>"))
        self.assertEqual(self.spawned, [])
        self.assertIn("no terminal", self.bar.ui["note"])

    def test_a_page_that_cannot_start_says_so(self):
        self.bar.spawn = lambda argv: False
        self.bar.click(("ask", "<a1@host>"))
        self.assertIn("no tmux", self.bar.ui["note"])

    def test_no_pin_moves_nothing_and_says_so(self):
        os.environ["SESSIONVIEW_PIN"] = os.path.join(self.tmp.name, "absent")
        self.bar.click(("agent", "default", "main", "%12"))
        self.assertEqual([a for a in self.ran if a[0] == "tmux"], [])
        self.assertIn("no pin", self.bar.ui["note"])
        self.assertEqual(self.bar.focus, ("default", "main", "%0"))

    def test_a_client_on_no_known_server_moves_nothing(self):
        self.bar.focus = ("", "", "")
        self.bar.click(("space", "default", "main"))
        self.assertEqual([a for a in self.ran if a[0] == "tmux"], [])
        self.assertTrue(self.bar.ui["note"])

    def test_the_title_opens_the_realms_and_a_pick_holds(self):
        self.bar.click(("title",))
        self.assertTrue(self.bar.ui["menu"])
        self.bar.click(("realm", "x"))
        self.assertEqual((self.bar.ui["realm"], self.bar.ui["menu"]), ("x", False))
        self.assertEqual(self.ran, [])

    def test_a_dead_right_pane_is_made_again_and_pinned(self):
        os.environ["SESSIONVIEW_FRAME"] = "sessionview-frame:frame-1"
        self.addCleanup(os.environ.pop, "SESSIONVIEW_FRAME", None)
        self.answers = {"list-panes": "/dev/ttys001\n", "show-options": "%5\n", "split-window": "%8\n",
                        "display-message": "/dev/ttys077\n"}
        self.bar.click(("agent", "tm-x", "x", "%3"))
        self.assertEqual(self.client_acts(), [])
        split = [a for a in self.ran if a[0] == "tmux" and a[3] == "split-window"]
        self.assertEqual(len(split), 1)
        self.assertEqual(split[0][:3], ["tmux", "-L", "sessionview-frame"])
        self.assertEqual(split[0][split[0].index("-t") + 1], "%5")
        self.assertTrue(split[0][-1].endswith(" -L tm-x attach -t =x"), split[0][-1])
        with open(self.pin, encoding="utf-8") as f:
            self.assertEqual(f.read(), "/dev/ttys077")
        self.assertEqual(self.bar.focus, ("tm-x", "x", "%3"))

    def test_a_live_right_pane_is_moved_not_made(self):
        os.environ["SESSIONVIEW_FRAME"] = "sessionview-frame:frame-1"
        self.addCleanup(os.environ.pop, "SESSIONVIEW_FRAME", None)
        self.answers = {"list-panes": "/dev/ttys001\n" + TTY + "\n"}
        self.bar.click(("space", "default", "main"))
        self.assertEqual(len(self.client_acts()), 1)
        self.assertEqual([a for a in self.ran if a[0] == "tmux" and a[3] == "split-window"], [])

    def test_a_press_on_a_row_clicks_what_the_row_holds(self):
        self.bar.hits = {4: ("space", "default", "main")}
        self.bar.take("\x1b[<0;10;5M\x1b[<0;10;5m")             # press and release, row 5 of the screen
        self.assertEqual(len(self.client_acts()), 1)

    def test_a_report_cut_by_the_end_of_a_read_still_clicks(self):
        self.bar.hits = {4: ("space", "default", "main")}
        for head, tail in (("\x1b[<0;10", ";5M"), ("\x1b[", "<0;10;5M"), ("\x1b[<", "0;10;5M")):
            self.ran.clear()
            self.bar.take(head)
            self.assertEqual(self.ran, [], head)
            self.bar.take(tail)
            self.assertEqual(len(self.client_acts()), 1, head)

    def test_a_lone_escape_is_a_key_and_is_not_held(self):
        self.bar.ui["menu"] = True
        self.bar.take("\x1b")
        self.assertFalse(self.bar.ui["menu"])
        self.assertEqual(self.bar.held, "")

    def test_a_session_gets_the_look_once(self):
        with mock.patch.object(A, "ROOT", support.REPO):
            self.bar.click(("space", "default", "main"))
            self.bar.click(("agent", "default", "main", "%12"))
            self.bar.click(("space", "tm-x", "x"))
        self.assertEqual([a[4] for a in self.ran if a[0] == "sh"], ["main", "x"])

    def test_moving_the_pointer_hovers_and_clicks_nothing(self):
        self.bar.hits = {4: ("space", "default", "main")}
        self.bar.take("\x1b[<35;10;5M")
        self.assertEqual(self.bar.ui["hover"], ("space", "default", "main"))
        self.bar.take("\x1b[<64;10;5M\x1b[<2;10;5M")            # the wheel, the right button
        self.assertEqual(self.ran, [])

    def test_q_reloads_and_Q_quits(self):
        with self.assertRaises(A.Reload):
            self.bar.take("q")
        with self.assertRaises(A.Quit):
            self.bar.take("\x1b[<35;10;5MQ")

    def test_a_frame_is_drawn_from_the_snapshot_with_context_from_the_feed(self):
        self.bar.snap["realms"]["kin"][0]["seats"][0].update(ctx=42, ask_title="Port the sidebar")
        lines = self.bar.draw((40, 20))
        text = "\n".join(A.plain(row) for row in lines)
        self.assertEqual((len(lines), len(A.plain(lines[0]))), (20, 40))
        self.assertIn("amy", text)
        self.assertIn("Port the sidebar", text)
        self.assertIn(("agent", "default", "main", "%12"), self.bar.hits.values())


class ThroughTheScript(unittest.TestCase):
    def run_tool(self, *args):
        with support.scratch_env() as (env, home):
            return subprocess.run([TOOL, *args], env=env, capture_output=True, text=True, timeout=60,
                                  cwd=home, stdin=subprocess.DEVNULL)

    def test_the_sidebar_refuses_without_a_terminal(self):
        r = self.run_tool()
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("needs a terminal", r.stderr)
        self.assertEqual(r.stdout, "")

    def test_a_frame_flag_without_a_snapshot_refuses(self):
        r = self.run_tool("--cols", "30")
        self.assertEqual(r.returncode, 2)
        self.assertIn("go with --snapshot", r.stderr)


if __name__ == "__main__":
    unittest.main()
