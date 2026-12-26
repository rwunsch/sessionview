"""sessionview panes: every agent pane's state, pushed by tmux.

The parts are pure and tested in process: parse() reads a value, Control
joins a value split over lines, state_of() picks the word, Since keeps when
it changed, join() finds each seat's pane, snapshot() builds the feed.

The follow mode is tested against a private tmux server with TWO sessions:
a `%*` subscription sees only the session the control client is attached
to (measured on next-3.9), so a change in the other session is the case
that proves the whole server is heard. It must print on that change, never
on a clock tick, and leave no control client behind when it is killed.
"""
import importlib.machinery
import importlib.util
import json
import os
import pty
import queue
import select
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import unittest

from tests import support

TOOL = os.path.join(support.BIN, "sessionview-panes")


def load():
    loader = importlib.machinery.SourceFileLoader("sessionview_panes", TOOL)
    spec = importlib.util.spec_from_loader("sessionview_panes", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


P = load()
F, R = P.F, P.R


def rec(pane, session="s", pid="100", program="", pstate="", message="", agent_state="", ask="",
        realm="", window="win", ask_title=""):
    return F.join((pane, session, "0", window, pid, program, pstate, message, agent_state, ask,
                   ask_title, realm)) + R


class Parse(unittest.TestCase):

    def test_records_split_into_named_fields(self):
        got = P.parse(rec("%1", pstate="working", message="Bash") + rec("%2", agent_state="done"))
        self.assertEqual([r["pane"] for r in got], ["%1", "%2"])
        self.assertEqual(got[0]["pstate"], "working")
        self.assertEqual(got[0]["message"], "Bash")
        self.assertEqual(got[1]["agent_state"], "done")
        self.assertEqual(set(got[0]), set(P.FIELDS))

    def test_list_panes_output_has_a_newline_after_each_record(self):
        got = P.parse(rec("%1") + "\n" + rec("%2") + "\n")
        self.assertEqual([r["pane"] for r in got], ["%1", "%2"])

    def test_a_newline_inside_a_value_becomes_a_space(self):
        got = P.parse(rec("%1", message="line1\nline2"))
        self.assertEqual(got[0]["message"], "line1 line2")

    def test_a_linked_window_counts_once(self):
        got = P.parse(rec("%1", session="a") + rec("%1", session="b"))
        self.assertEqual([(r["pane"], r["session"]) for r in got], [("%1", "a")])

    def test_a_record_with_the_wrong_field_count_is_dropped(self):
        got = P.parse("%9" + F + "short" + R + rec("%1"))
        self.assertEqual([r["pane"] for r in got], ["%1"])


class ControlLines(unittest.TestCase):

    def line(self, value, name=P.SUBNAME):
        return "%subscription-changed " + name + " $0 - - - : " + value

    def test_a_one_line_value(self):
        c = P.Control()
        self.assertEqual(c.feed(self.line(rec("%1"))), rec("%1"))

    def test_a_value_over_two_lines_is_joined(self):
        c = P.Control()
        whole = rec("%1", message="a\nb")
        first, second = whole.split("\n")
        self.assertIsNone(c.feed(self.line(first)))
        self.assertEqual(c.feed(second), whole)

    def test_other_lines_and_other_subscriptions_are_ignored(self):
        c = P.Control()
        self.assertIsNone(c.feed("%window-renamed @0 bash"))
        self.assertIsNone(c.feed(self.line(rec("%1"), name="someone-else")))
        self.assertIsNone(c.feed("%begin 1 2 0"))

    def test_an_empty_value(self):
        self.assertEqual(P.Control().feed(self.line("")), "")


class StateWord(unittest.TestCase):

    def test_the_osc_state_wins(self):
        self.assertEqual(P.state_of({"pstate": "blocked", "agent_state": "idle"}), "blocked")

    def test_a_3_8_server_falls_back_to_agent_state(self):
        self.assertEqual(P.state_of({"pstate": "", "agent_state": "Working"}), "working")

    def test_nothing_set_is_idle(self):
        self.assertEqual(P.state_of({"pstate": "", "agent_state": ""}), "idle")


class SinceStamp(unittest.TestCase):

    def test_kept_while_the_state_holds_and_moved_when_it_changes(self):
        s = P.Since()
        self.assertEqual(s.stamp(("d", "%1"), "working", 100), 100)
        self.assertEqual(s.stamp(("d", "%1"), "working", 160), 100)
        self.assertEqual(s.stamp(("d", "%1"), "done", 200), 200)

    def test_a_pane_gone_is_forgotten(self):
        s = P.Since()
        s.stamp(("d", "%1"), "working", 100)
        s.keep(set())
        self.assertEqual(s.stamp(("d", "%1"), "working", 300), 300)

    def test_age_words(self):
        self.assertEqual([P.age(n) for n in (5, 420, 7300, 90000)], ["now", "7m", "2h", "1d"])


class Join(unittest.TestCase):

    def test_by_socket_and_pane(self):
        rows = [{"name": "amy-1", "tmux_socket": "default", "tmux_pane": "%1"},
                {"name": "w-2", "tmux_socket": "store", "tmux_pane": "%1"}]
        got = P.join({}, rows, parents={})
        self.assertEqual(got[("default", "%1")]["name"], "amy-1")
        self.assertEqual(got[("store", "%1")]["name"], "w-2")

    def test_a_seat_with_no_pane_is_found_by_its_pid(self):
        panes = {"store": P.parse(rec("%4", pid="500"))}
        rows = [{"name": "pip-3", "tmux_pane": None, "pid": 900}]
        got = P.join(panes, rows, parents={"900": "700", "700": "500", "500": "1"})
        self.assertEqual(got[("store", "%4")]["name"], "pip-3")

    def test_a_remote_seat_has_no_pane_here(self):
        rows = [{"name": "far", "host": "remote-host", "tmux_socket": "default", "tmux_pane": "%1"}]
        self.assertEqual(P.join({}, rows, parents={}), {})


class Snapshot(unittest.TestCase):

    def setUp(self):
        self.panes = {"default": P.parse(rec("%1", session="main", pstate="blocked", message="Needs: Bash")
                                         + rec("%2", session="main", agent_state="working", ask="<a@b>")
                                         + rec("%3", session="main"))}
        self.seats = {("default", "%1"): {"name": "doctor-6", "project": "doctor"},
                      ("default", "%2"): {"name": "amy-8", "project": ".amy", "host": ""}}

    def test_grouped_realm_project_seat(self):
        snap = P.snapshot(self.panes, self.seats, P.Since(), 1000)
        self.assertEqual(list(snap), ["default"])           # no @realm: the socket name
        self.assertEqual([p["name"] for p in snap["default"]], [".amy", "doctor"])
        doc = snap["default"][1]["seats"][0]
        self.assertEqual(set(doc), {"name", "state", "age", "since", "focus", "reason", "host",
                                    "parent", "pane", "server", "session", "ask",
                                    "ask_title", "ask_root", "ask_root_title", "ask_stage",
                                    "ask_stage_whose", "kit", "ctx"})
        self.assertIs(doc["kit"], True)
        self.assertEqual((doc["name"], doc["state"], doc["reason"], doc["pane"], doc["server"],
                          doc["session"]),
                         ("doctor-6", "blocked", "Needs: Bash", "%1", "default", "main"))
        self.assertEqual(snap["default"][0]["seats"][0]["ask"], "<a@b>")
        self.assertEqual(snap["default"][0]["asks"], 0)

    def test_the_servers_realm_label_names_the_realm(self):
        panes = {"default": P.parse(rec("%1", session="main", realm="kin"))}
        snap = P.snapshot(panes, {("default", "%1"): {"name": "pip-1", "project": ".pip"}},
                          P.Since(), 1000)
        self.assertEqual(list(snap), ["kin"])

    def test_a_pane_with_no_seat_is_left_out_unless_flat(self):
        grouped = P.snapshot(self.panes, self.seats, P.Since(), 1000)
        names = [s["pane"] for p in grouped["default"] for s in p["seats"]]
        self.assertNotIn("%3", names)
        flat = P.snapshot(self.panes, self.seats, P.Since(), 1000, flat=True)
        self.assertEqual([r["pane"] for r in flat], ["%1", "%2", "%3"])
        self.assertEqual(flat[2]["seat"], "")

    def test_a_pane_that_reports_a_state_with_no_row_is_a_seat_named_by_its_window(self):
        """Another user's seat has no row in this user's `session list`: its
        pane still says idle or working."""
        panes = {"kin": P.parse(rec("%1", session="home", pstate="idle", window="doctor",
                                    ask="<x@y>")
                                + rec("%2", session="home", agent_state="working",
                                      window="probe")
                                + rec("%3", session="home", program="vim", window="edit"))}
        snap = P.snapshot(panes, {}, P.Since(), 1000)
        seats = {s["pane"]: s for p in snap["kin"] for s in p["seats"]}
        self.assertEqual(sorted(seats), ["%1", "%2"])          # vim reports no state
        self.assertEqual((seats["%1"]["name"], seats["%1"]["kit"], seats["%1"]["state"],
                          seats["%1"]["ask"], seats["%1"]["parent"]),
                         ("doctor", False, "idle", "<x@y>", ""))
        self.assertEqual(seats["%2"]["name"], "probe")
        self.assertEqual([p["name"] for p in snap["kin"]], [""])

    def test_age_alone_never_counts_as_a_change(self):
        since = P.Since()
        a = P.snapshot(self.panes, self.seats, since, 1000)
        b = P.snapshot(self.panes, self.seats, since, 1000 + 600)
        self.assertNotEqual(json.dumps(a), json.dumps(b))       # the age words differ
        self.assertEqual(P.sans_age(a), P.sans_age(b))
        self.panes["default"][0]["pstate"] = "done"
        c = P.snapshot(self.panes, self.seats, since, 1000 + 601)
        self.assertNotEqual(P.sans_age(b), P.sans_age(c))


class AskTitle(unittest.TestCase):
    """The claimed ask's title (@ask_title) beside ask."""

    def setUp(self):
        self.panes = {"d": P.parse(rec("%1", ask="<a@b>", ask_title="A title")
                                   + rec("%2", agent_state="idle"))}
        self.seats = {("d", "%1"): {"name": "amy-1", "project": "amy"}}

    def test_a_seat_carries_ask_and_title_and_none_gives_empty(self):
        snap = P.snapshot(self.panes, self.seats, P.Since(), 1000)
        got = {s["pane"]: (s["ask"], s["ask_title"])
               for p in snap["d"] for s in p["seats"]}
        self.assertEqual(got, {"%1": ("<a@b>", "A title"), "%2": ("", "")})

    def test_the_flat_record_carries_it(self):
        flat = P.snapshot(self.panes, self.seats, P.Since(), 1000, flat=True)
        self.assertEqual([(r["ask"], r["ask_title"]) for r in flat],
                         [("<a@b>", "A title"), ("", "")])


class Ctx(unittest.TestCase):
    """Each seat's context use, from session list's context_pct."""

    def test_a_row_gives_its_percent_and_no_row_or_no_reading_gives_none(self):
        self.assertEqual(P.ctx_of({"context_pct": 42}), 42)
        for row in (None, {}, {"context_pct": None}, {"context_pct": "42"},
                    {"context_pct": True}):
            self.assertIsNone(P.ctx_of(row), row)

    @support.needs_host
    def test_follow_asks_again_and_prints_a_new_percent(self):
        support.require_tmux()
        with support.private_tmux("ctx") as pt, support.scratch_env() as (env, home):
            r = pt.tmux("new-session", "-d", "-s", "home", "-x", "80", "-y", "24")
            self.assertEqual(r.returncode, 0, r.stderr)
            pane = pt.tmux("display", "-p", "-t", "home:", "#{pane_id}").stdout.strip()
            pt.tmux("set", "-p", "-t", pane, "@agent_state", "working")
            flag = os.path.join(home, "twenty")
            stub = os.path.join(home, "bin")
            os.makedirs(stub)
            row = {"name": "amy-1", "project": "amy", "host": None, "tmux_socket": pt.sock,
                   "tmux_pane": pane}
            # 10% until the test makes FLAG, 20% after: the change comes only
            # once the first line is read, however often the feed asks.
            with open(os.path.join(stub, "session"), "w") as f:
                f.write("#!/bin/sh\nif [ -e %s ]; then p=20; else p=10; fi\n"
                        "printf '%%s\\n' '%s' | sed \"s/PCT/$p/\"\n"
                        % (flag, json.dumps([dict(row, context_pct="PCT")])
                           .replace('"PCT"', "PCT")))
            os.chmod(os.path.join(stub, "session"), 0o755)
            env = pt.env(env)
            env["PATH"] = stub + os.pathsep + env["PATH"]
            env["SESSIONVIEW_PANES_CTX_EVERY"] = "1"
            proc = subprocess.Popen([TOOL, "--follow", "-L", pt.sock], env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    start_new_session=True, text=True)
            def ctx_line(timeout):
                deadline = time.time() + timeout
                while time.time() < deadline:
                    r, _, _ = select.select([proc.stdout], [], [], 1)
                    if r:
                        snap = json.loads(proc.stdout.readline())
                        return [s["ctx"] for projs in snap.values() for p in projs
                                for s in p["seats"]]
                return None

            try:
                first = ctx_line(15)
                open(flag, "w").close()
                second = ctx_line(15)
            finally:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=5)
            self.assertEqual(first, [10])
            self.assertEqual(second, [20], "no new line when the context changed")


class Rejoin(unittest.TestCase):
    """`session list` is asked again for a pane with no seat: each JOIN_GAP
    while it is young (a seat about to register), each ROWLESS_GAP after."""

    def test_young_then_old_then_seated(self):
        rowless, k = {}, ("kin", "%1")
        self.assertFalse(P.rejoin(rowless, set(), 1000, 999))
        self.assertTrue(P.rejoin(rowless, {k}, 1000, P.JOIN_GAP))
        self.assertFalse(P.rejoin(rowless, {k}, 1001, P.JOIN_GAP - 0.5))
        old = 1000 + P.ROWLESS_YOUNG
        self.assertFalse(P.rejoin(rowless, {k}, old, P.JOIN_GAP))
        self.assertTrue(P.rejoin(rowless, {k}, old, P.ROWLESS_GAP))
        self.assertFalse(P.rejoin(rowless, set(), old + 1, P.ROWLESS_GAP))
        self.assertEqual(rowless, {})                          # seated: forgotten


class Full(unittest.TestCase):
    """--full: the snapshot under "realms", with servers and sessions."""

    def test_servers_sessions_and_a_seatless_session(self):
        panes = {"default": P.parse(rec("%1", session="main", realm="kin")
                                    + rec("%2", session="main", realm="kin")),
                 "partner": P.parse(rec("%7", session="job-bob"))}
        seats = {("default", "%1"): {"name": "pip-1", "project": ".pip"}}
        env, key = P.build(panes, seats, P.Since(), 1000, "full")
        self.assertEqual(list(env["realms"]), ["kin"])
        self.assertEqual(env["servers"], [{"name": "default", "label": "kin"},
                                          {"name": "partner", "label": ""}])
        self.assertEqual(env["sessions"], [
            {"server": "default", "name": "main", "realm": "kin", "seats": 1, "panes": 2},
            {"server": "partner", "name": "job-bob", "realm": "partner", "seats": 0, "panes": 1}])

    def test_age_alone_never_changes_the_key(self):
        panes = {"default": P.parse(rec("%1", session="main"))}
        seats = {("default", "%1"): {"name": "pip-1", "project": ".pip"}}
        since = P.Since()
        _, a = P.build(panes, seats, since, 1000, "full")
        _, b = P.build(panes, seats, since, 1000 + 600, "full")
        self.assertEqual(a, b)
        panes["default"].append(P.parse(rec("%2", session="other"))[0])
        _, c = P.build(panes, seats, since, 1000 + 601, "full")
        self.assertNotEqual(b, c)                 # a new session is news

    def test_flat_and_full_together_refuse_before_python(self):
        r = subprocess.run([TOOL, "--full", "--flat"], capture_output=True, text=True,
                           timeout=30, env={"PATH": os.environ["PATH"]})
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, "")
        self.assertIn("--flat and --full", r.stderr.splitlines()[0])


@support.needs_host
class Follow(unittest.TestCase):
    """The real thing on a private server: two sessions, a seat in each, the
    control client attached to one. A stub `session` names the seats."""

    def setUp(self):
        support.require_tmux()
        self._scratch = support.scratch_env()
        env, home = self._scratch.__enter__()
        self.addCleanup(self._scratch.__exit__, None, None, None)
        self._pt = support.private_tmux("panes")
        self.pt = self._pt.__enter__()
        self.addCleanup(self._pt.__exit__, None, None, None)
        self.pane = {}
        for name in ("alpha", "beta"):
            r = self.pt.tmux("new-session", "-d", "-s", name, "-x", "80", "-y", "24")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.pane[name] = self.pt.tmux("display", "-p", "-t", name + ":",
                                           "#{pane_id}").stdout.strip()
        rows = [{"name": "seat-" + n, "project": n, "host": None, "tmux_socket": self.pt.sock,
                 "tmux_pane": p} for n, p in self.pane.items()]
        stub = os.path.join(home, "bin")
        os.makedirs(stub)
        with open(os.path.join(stub, "session"), "w") as f:
            f.write("#!/bin/sh\nprintf '%s\\n' '" + json.dumps(rows) + "'\n")
        os.chmod(os.path.join(stub, "session"), 0o755)
        env = self.pt.env(env)
        env["PATH"] = stub + os.pathsep + env["PATH"]
        env["SESSIONVIEW_PYTHON"] = sys.executable
        self.proc = subprocess.Popen([TOOL, "--follow", "-L", self.pt.sock], env=env,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     start_new_session=True)
        self.buf = b""
        self.addCleanup(self.stop)

    def stop(self):
        if self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGKILL)
            self.proc.wait(timeout=5)
        self.proc.stdout.close()

    def next_line(self, timeout):
        """The next whole line as JSON, or None after TIMEOUT. Read from the
        raw fd with a buffer of its own: a line Python had buffered would
        hide from select() and pass the "nothing printed" check falsely."""
        deadline = time.time() + timeout
        while b"\n" not in self.buf:
            left = deadline - time.time()
            if left <= 0:
                return None
            r, _, _ = select.select([self.proc.stdout], [], [], left)
            if not r:
                return None
            chunk = os.read(self.proc.stdout.fileno(), 65536)
            if not chunk:
                return None
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line)

    def state(self, snap, pane):
        return {s["pane"]: s["state"] for projs in snap.values() for p in projs
                for s in p["seats"]}.get(pane)

    def controls(self):
        """[session] of each control client on the server."""
        r = self.pt.tmux("list-clients", "-F", "#{client_flags}\t#{client_session}")
        return [l.split("\t")[1] for l in r.stdout.splitlines() if "control-mode" in l]

    def test_hears_the_other_session_prints_on_state_only_leaves_no_client(self):
        first = self.next_line(10)
        self.assertIsNotNone(first, "no first snapshot in 10 s")
        self.assertEqual(self.state(first, self.pane["beta"]), "idle")
        attached = self.controls()
        self.assertEqual(len(attached), 1, attached)
        other = "alpha" if attached[0] == "beta" else "beta"
        while self.next_line(2.5) is not None:     # the shells rename their windows
            pass
        # A change the feed does not carry (a window's name) prints nothing.
        self.pt.tmux("rename-window", "-t", other + ":", "renamed")
        self.assertIsNone(self.next_line(2.5), "printed with no state changed")
        # A state change in the session the client is NOT attached to: a
        # `%*` subscription would never hear it.
        self.pt.tmux("set", "-p", "-t", self.pane[other], "@agent_state", "blocked")
        snap = self.next_line(5)
        self.assertIsNotNone(snap, "no line after a change in the session it is not attached to")
        self.assertEqual(self.state(snap, self.pane[other]), "blocked")
        os.killpg(self.proc.pid, signal.SIGKILL)
        self.proc.wait(timeout=5)
        deadline = time.time() + 5
        while self.controls() and time.time() < deadline:
            time.sleep(0.1)
        self.assertEqual(self.controls(), [], "a control client outlived the feed")


class DeadSocket(unittest.TestCase):
    """A socket file whose server is gone is never handed to tmux: a tmux
    client sent to one STARTS a server there (measured, next-3.9), and the
    new inode read as a new server reset the backoff (found in review)."""

    def test_no_tmux_call_and_the_socket_is_left_as_it_was(self):
        support.require_tmux()
        with support.private_tmux("dead") as pt, support.scratch_env() as (env, home):
            sockdir = os.path.join(pt.tmpdir, "tmux-%d" % os.getuid())
            os.makedirs(sockdir, mode=0o700, exist_ok=True)
            dead = os.path.join(sockdir, "sv-test-dead-0")
            s = socket.socket(socket.AF_UNIX)
            s.bind(dead)                        # bound, never listened on, closed
            s.close()
            inode = os.stat(dead).st_ino
            log = os.path.join(home, "tmux.log")
            shim = os.path.join(home, "bin")
            os.makedirs(shim)
            with open(os.path.join(shim, "tmux"), "w") as f:
                f.write('#!/bin/sh\necho "$*" >> %s\nexec %s "$@"\n'
                        % (log, shutil.which("tmux")))
            os.chmod(os.path.join(shim, "tmux"), 0o755)
            env = pt.env(env)
            env["PATH"] = shim + os.pathsep + env["PATH"]
            env["SESSIONVIEW_PANES_RESCAN"] = "0.5"
            out = subprocess.run([TOOL, "--once", "-L", "sv-test-dead-0"], env=env,
                                 capture_output=True, text=True, timeout=30)
            self.assertEqual((out.returncode, out.stdout), (0, "{}\n"), out.stderr)
            proc = subprocess.Popen([TOOL, "--follow", "-L", "sv-test-dead-0"], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    start_new_session=True)
            time.sleep(3)
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=5)
            self.assertFalse(os.path.exists(log) and open(log).read(),
                             "tmux was run on a dead socket")
            self.assertEqual(os.stat(dead).st_ino, inode, "a server was started on it")


@support.needs_host
class Labelled(unittest.TestCase):
    """With no -L, the feed watches only servers that carry a realm label
    (`tmux set -s @realm NAME`): helper, probe and scratch servers get no
    control client. Two servers in one private tmux directory: the private
    one labelled, a plain one not."""

    def setUp(self):
        support.require_tmux()
        self._scratch = support.scratch_env()
        env, home = self._scratch.__enter__()
        self.addCleanup(self._scratch.__exit__, None, None, None)
        self._pt = support.private_tmux("realm")
        self.pt = self._pt.__enter__()
        self.addCleanup(self._pt.__exit__, None, None, None)
        self.plain = self.pt.sock.replace("sv-test-realm", "sv-test-plain")
        for sock in (self.pt.sock, self.plain):
            # -f /dev/null: a user config that sets @realm would label the plain one too
            r = self.tmux(sock, "-f", "/dev/null", "new-session", "-d", "-s", "s", "-x", "80", "-y", "24")
            self.assertEqual(r.returncode, 0, r.stderr)
        self.addCleanup(self.tmux, self.plain, "kill-server")
        r = self.tmux(self.pt.sock, "set", "-s", "@realm", "kin")
        self.assertEqual(r.returncode, 0, r.stderr)
        stub = os.path.join(home, "bin")
        os.makedirs(stub)
        with open(os.path.join(stub, "session"), "w") as f:
            f.write("#!/bin/sh\necho '[]'\n")
        os.chmod(os.path.join(stub, "session"), 0o755)
        self.env = self.pt.env(env)
        self.env["PATH"] = stub + os.pathsep + self.env["PATH"]
        self.env["SESSIONVIEW_PYTHON"] = sys.executable

    def tmux(self, sock, *args):
        return subprocess.run(["tmux", "-L", sock, *args], env=self.pt.env(),
                              capture_output=True, text=True, timeout=30)

    def controls(self, sock):
        r = self.tmux(sock, "list-clients", "-F", "#{client_flags}")
        return [line for line in r.stdout.splitlines() if "control-mode" in line]

    def servers(self, *args):
        out = subprocess.run([TOOL, "--once", "--full", *args], env=self.env,
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return [s["name"] for s in json.loads(out.stdout)["servers"]]

    def test_once_reads_only_the_labelled_server_unless_one_is_named(self):
        self.assertEqual(self.servers(), [self.pt.sock])
        self.assertEqual(self.servers("-L", self.plain), [self.plain])

    def test_the_frame_server_is_not_read_even_when_labelled(self):
        """The frame's own server loads the same tmux config as the user's,
        so it can carry the realm label too. Its client pane shows the
        state of the pane it is attached to, and read as a seat it was
        named by the frame's window. With no -L it is left alone; -L still
        names it."""
        frame = self.pt.sock.replace("sv-test-realm", "sv-test-frame")
        r = self.tmux(frame, "-f", "/dev/null", "new-session", "-d", "-s", "f", "-x", "80", "-y", "24")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.addCleanup(self.tmux, frame, "kill-server")
        r = self.tmux(frame, "set", "-s", "@realm", "kin")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.env["SESSIONVIEW_FRAME_SOCK"] = frame
        self.assertEqual(self.servers(), [self.pt.sock])
        self.assertEqual(self.servers("-L", frame), [frame])

    def test_follow_leaves_the_plain_server_alone_until_it_is_labelled(self):
        self.env["SESSIONVIEW_PANES_RESCAN"] = "0.3"
        self.env["SESSIONVIEW_PANES_UNLABELLED_RECHECK"] = "0.6"
        proc = subprocess.Popen([TOOL, "--follow", "--full"], env=self.env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)

        def stop():
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=5)
        self.addCleanup(stop)

        def within(seconds, test):
            deadline = time.time() + seconds
            while time.time() < deadline:
                if test():
                    return True
                time.sleep(0.1)
            return test()

        self.assertTrue(within(10, lambda: len(self.controls(self.pt.sock)) == 1),
                        "no control client on the labelled server")
        time.sleep(2)                           # several rescans and rechecks
        self.assertEqual(self.controls(self.plain), [], "attached to an unlabelled server")
        self.tmux(self.plain, "set", "-s", "@realm", "work")
        self.assertTrue(within(10, lambda: len(self.controls(self.plain)) == 1),
                        "the server, once labelled, was not watched")


@support.needs_host
class RealmFolder(unittest.TestCase):
    """A realm server's socket lives in the realm folder (one a realm, owned
    by the realm's user), outside this user's tmux directory: read by its
    path, named by its path, and once only when a symlink in the tmux
    directory reaches it too."""

    def setUp(self):
        support.require_tmux()
        self._scratch = support.scratch_env()
        env, home = self._scratch.__enter__()
        self.addCleanup(self._scratch.__exit__, None, None, None)
        self._pt = support.private_tmux("rdir")
        self.pt = self._pt.__enter__()
        self.addCleanup(self._pt.__exit__, None, None, None)
        self.rdir = os.path.join(self.pt.tmpdir, "realms")
        os.makedirs(self.rdir)
        self.sock = os.path.join(self.rdir, "work")
        r = subprocess.run(["tmux", "-S", self.sock, "new-session", "-d", "-s", "w"],
                           env=self.pt.env(), capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.addCleanup(subprocess.run, ["tmux", "-S", self.sock, "kill-server"],
                        env=self.pt.env(), capture_output=True, timeout=30)
        subprocess.run(["tmux", "-S", self.sock, "set", "-s", "@realm", "work"],
                       env=self.pt.env(), capture_output=True, timeout=30)
        stub = os.path.join(home, "bin")
        os.makedirs(stub)
        with open(os.path.join(stub, "session"), "w") as f:
            f.write("#!/bin/sh\necho '[]'\n")
        os.chmod(os.path.join(stub, "session"), 0o755)
        self.env = self.pt.env(env)
        self.env["PATH"] = stub + os.pathsep + self.env["PATH"]
        self.env["SESSIONVIEW_PYTHON"] = sys.executable
        self.env["SESSIONVIEW_REALM_DIR"] = self.rdir

    def servers(self, *args):
        out = subprocess.run([TOOL, "--once", "--full", *args], env=self.env,
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return [(s["name"], s["label"]) for s in json.loads(out.stdout)["servers"]]

    def test_the_realm_folder_is_read_by_path(self):
        self.assertEqual(self.servers(), [(self.sock, "work")])

    def test_a_symlink_in_the_tmux_directory_counts_once_by_its_name(self):
        tdir = os.path.join(self.pt.tmpdir, "tmux-%d" % os.getuid())
        os.makedirs(tdir, mode=0o700, exist_ok=True)
        os.symlink(self.sock, os.path.join(tdir, "work"))
        self.assertEqual(self.servers(), [("work", "work")])

    def test_dash_s_names_one_by_its_path(self):
        self.env["SESSIONVIEW_REALM_DIR"] = os.path.join(self.pt.tmpdir, "none")
        self.assertEqual(self.servers(), [])
        self.assertEqual(self.servers("-S", self.sock), [(self.sock, "work")])

    def test_dash_s_wants_an_absolute_path_before_python(self):
        out = subprocess.run([TOOL, "-S", "work"], env=self.env, capture_output=True,
                             text=True, timeout=30)
        self.assertEqual(out.returncode, 2)
        self.assertIn("-S needs a socket's absolute path", out.stderr)


@support.needs_host
class Once(unittest.TestCase):
    """--once joins seats from `session list --json`: a stub answers here."""

    def test_one_seat_under_its_session_and_project(self):
        support.require_tmux()
        with support.private_tmux("once") as pt, support.scratch_env() as (env, home):
            r = pt.tmux("new-session", "-d", "-s", "home", "-x", "80", "-y", "24")
            self.assertEqual(r.returncode, 0, r.stderr)
            pt.tmux("set", "-s", "@realm", "kin")      # a server-scope label reaches every pane
            pane = pt.tmux("display", "-p", "-t", "home:", "#{pane_id}").stdout.strip()
            pt.tmux("set", "-p", "-t", pane, "@agent_state", "done")
            stub = os.path.join(home, "bin")
            os.makedirs(stub)
            row = {"name": "wren-1", "project": "wren", "host": None,
                   "tmux_socket": pt.sock, "tmux_pane": pane}
            with open(os.path.join(stub, "session"), "w") as f:
                f.write("#!/bin/sh\nprintf '%s\\n' " + "'" + json.dumps([row]) + "'\n")
            os.chmod(os.path.join(stub, "session"), 0o755)
            env = pt.env(env)
            env["PATH"] = stub + os.pathsep + env["PATH"]
            out = subprocess.run([TOOL, "--once", "-L", pt.sock], env=env,
                                 capture_output=True, text=True, timeout=30)
            self.assertEqual(out.returncode, 0, out.stderr)
            snap = json.loads(out.stdout)
            self.assertEqual(list(snap), ["kin"])
            self.assertEqual(snap["kin"][0]["name"], "wren")
            seat = snap["kin"][0]["seats"][0]
            self.assertEqual((seat["name"], seat["state"], seat["pane"], seat["server"],
                              seat["session"]),
                             ("wren-1", "done", pane, pt.sock, "home"))


def crec(tty, session, control="0"):
    return F.join((tty, session, control)) + R


def arec(session, pane):
    return F.join((session, pane)) + R


class ParseClients(unittest.TestCase):

    def test_real_clients_get_their_sessions_active_pane(self):
        value = (crec("/dev/b", "beta") + crec("", "alpha", "1") + crec("/dev/a", "alpha")
                 + P.G + arec("alpha", "%1") + arec("beta", "%4"))
        self.assertEqual(P.parse_clients(value, "srv"), [
            {"tty": "/dev/b", "server": "srv", "session": "beta", "pane": "%4"},
            {"tty": "/dev/a", "server": "srv", "session": "alpha", "pane": "%1"}])

    def test_a_control_client_with_a_tty_and_a_client_with_none_are_dropped(self):
        value = crec("/dev/c", "a", "1") + crec("", "a") + P.G + arec("a", "%1")
        self.assertEqual(P.parse_clients(value, "srv"), [])

    def test_no_active_record_or_no_second_part_gives_an_empty_pane(self):
        one = crec("/dev/a", "gone")
        for value in (one + P.G + arec("alpha", "%1"), one):
            self.assertEqual([(c["tty"], c["pane"]) for c in P.parse_clients(value, "s")],
                             [("/dev/a", "")], repr(value))

    def test_garbage_records_are_skipped(self):
        value = ("junk" + R + F.join("abcd") + R + crec("/dev/a", "x") + P.G
                 + "junk" + R + F.join("xyz") + R + arec("x", "%2") + P.G)
        self.assertEqual([(c["tty"], c["pane"]) for c in P.parse_clients(value, "s")],
                         [("/dev/a", "%2")])
        self.assertEqual(P.parse_clients("", "s"), [])


class ControlTwoNames(unittest.TestCase):
    """One control client's lines carry both subscriptions."""

    def test_each_value_comes_out_under_its_own_name(self):
        def line(name, value):
            return "%subscription-changed " + name + " $0 - - - : " + value

        panes = rec("%1", message="a\nb")
        clients = crec("/dev/a", "s") + P.G + arec("s", "%1")
        first, second = panes.split("\n")
        # The second half of the split value reads like a clients line: it is
        # still the panes value's.
        trap = line(P.CSUBNAME, rec("%9"))
        lines = [line(P.CSUBNAME, clients), line(P.SUBNAME, first), second,
                 line(P.SUBNAME, first), trap, line(P.CSUBNAME, clients)]
        client = P.Client.__new__(P.Client)
        client.name, client.ino = "srv", 1
        client.proc = type("Proc", (), {"stdout": [x + "\n" for x in lines]})()
        q = queue.Queue()
        client.read(q)
        got = [q.get_nowait() for _ in range(q.qsize())]
        self.assertEqual([(k, v) for k, _, _, v in got],
                         [("clients", clients), ("value", panes),
                          ("value", first + "\n" + trap), ("clients", clients), ("gone", None)])


class FullClients(unittest.TestCase):

    def ttys(self, pane="%1"):
        c = P.client_rec
        return {"z": [c("/dev/a", "z", "s", "%9")],
                "d": [c("/dev/c", "d", "main", pane), c("/dev/b", "d", "main", pane)]}

    def test_sorted_by_server_then_tty_and_empty_with_none(self):
        panes = {"d": P.parse(rec("%1", session="main"))}
        env = P.full(panes, {}, {}, self.ttys())
        self.assertEqual([(c["server"], c["tty"]) for c in env["clients"]],
                         [("d", "/dev/b"), ("d", "/dev/c"), ("z", "/dev/a")])
        self.assertEqual(P.full(panes, {}, {})["clients"], [])

    def test_a_clients_move_changes_the_key(self):
        panes = {"d": P.parse(rec("%1", session="main"))}
        since = P.Since()
        _, a = P.build(panes, {}, since, 1000, "full", self.ttys("%1"))
        _, same = P.build(panes, {}, since, 1000, "full", self.ttys("%1"))
        _, b = P.build(panes, {}, since, 1000, "full", self.ttys("%2"))
        self.assertEqual(a, same)
        self.assertNotEqual(a, b)


class PtyClient:
    """One real tmux client on a pty, attached to SESSION of PT's server; its
    output is drained so it never blocks."""

    def __init__(self, pt, session):
        argv = [shutil.which("tmux"), "-L", pt.sock, "attach", "-t", "=" + session]
        env = dict(pt.env(), TERM="xterm-256color")
        self.pid, self.master = pty.fork()
        if self.pid == 0:
            try:
                os.execve(argv[0], argv, env)
            finally:
                os._exit(127)
        self.tty = None
        self.thread = threading.Thread(target=self._drain, daemon=True)
        self.thread.start()
        deadline = time.time() + 10
        while time.time() < deadline and not self.tty:
            r = pt.tmux("list-clients", "-F", "#{client_pid} #{client_tty}")
            for line in r.stdout.splitlines():
                pid, _, tty = line.partition(" ")
                if pid == str(self.pid):
                    self.tty = tty
            time.sleep(0.05)

    def _drain(self):
        try:
            while os.read(self.master, 65536):
                pass
        except OSError:
            pass

    def close(self):
        try:
            os.kill(self.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        os.waitpid(self.pid, 0)
        self.thread.join(5)
        os.close(self.master)


def two_sessions(case, tag):
    """A private server with sessions alpha (two panes) and beta, a stub
    `session` with no rows, and one pty client on alpha. Sets case.pt,
    case.env, case.alpha (its panes, the active one first), case.beta and
    case.client."""
    support.require_tmux()
    scratch = support.scratch_env()
    env, home = scratch.__enter__()
    case.addCleanup(scratch.__exit__, None, None, None)
    private = support.private_tmux(tag)
    case.pt = private.__enter__()
    case.addCleanup(private.__exit__, None, None, None)
    for name in ("alpha", "beta"):
        r = case.pt.tmux("new-session", "-d", "-s", name, "-x", "80", "-y", "24")
        case.assertEqual(r.returncode, 0, r.stderr)
    case.pt.tmux("split-window", "-d", "-t", "alpha:")
    r = case.pt.tmux("list-panes", "-t", "alpha:", "-F", "#{pane_active} #{pane_id}")
    case.alpha = [l.split()[1] for l in sorted(r.stdout.splitlines(), reverse=True)]
    case.beta = case.pt.tmux("display", "-p", "-t", "beta:", "#{pane_id}").stdout.strip()
    stub = os.path.join(home, "bin")
    os.makedirs(stub)
    with open(os.path.join(stub, "session"), "w") as f:
        f.write("#!/bin/sh\necho '[]'\n")
    os.chmod(os.path.join(stub, "session"), 0o755)
    case.env = case.pt.env(env)
    case.env["PATH"] = stub + os.pathsep + case.env["PATH"]
    case.env["SESSIONVIEW_PYTHON"] = sys.executable
    case.client = PtyClient(case.pt, "alpha")
    case.addCleanup(case.client.close)
    case.assertTrue(case.client.tty, "the pty client never attached")


@support.needs_host
class FollowClients(unittest.TestCase):
    """A real client's place is pushed as it moves."""

    def setUp(self):
        two_sessions(self, "fclients")
        self.proc = subprocess.Popen([TOOL, "--follow", "--full", "-L", self.pt.sock],
                                     env=self.env, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, start_new_session=True)
        self.buf = b""
        self.addCleanup(self.stop)

    stop, next_line = Follow.stop, Follow.next_line

    def wait_clients(self, want):
        """Read lines until one's clients is WANT."""
        deadline, seen = time.time() + 10, None
        while time.time() < deadline:
            snap = self.next_line(deadline - time.time())
            if snap is None:
                break
            seen = snap["clients"]
            for c in seen:                  # never the feed's own client
                self.assertEqual(c["tty"], self.client.tty, seen)
            if seen == want:
                return
        self.fail("no line with clients %r; the last had %r" % (want, seen))

    def place(self, session, pane):
        return [{"tty": self.client.tty, "server": self.pt.sock, "session": session,
                 "pane": pane}]

    def test_attach_select_switch_and_detach_are_each_printed(self):
        first, second = self.alpha
        self.wait_clients(self.place("alpha", first))
        self.pt.tmux("select-pane", "-t", second)
        self.wait_clients(self.place("alpha", second))
        self.pt.tmux("switch-client", "-c", self.client.tty, "-t", "=beta")
        self.wait_clients(self.place("beta", self.beta))
        self.pt.tmux("detach-client", "-t", self.client.tty)
        self.wait_clients([])


@support.needs_host
class OnceClients(unittest.TestCase):

    def test_an_attached_client_is_listed_with_its_pane(self):
        two_sessions(self, "oclients")
        out = subprocess.run([TOOL, "--once", "--full", "-L", self.pt.sock], env=self.env,
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout)["clients"],
                         [{"tty": self.client.tty, "server": self.pt.sock, "session": "alpha",
                           "pane": self.alpha[0]}])

    def test_a_seats_pane_gives_its_ask_title(self):
        two_sessions(self, "otitle")
        pane = self.alpha[0]
        self.pt.tmux("set", "-p", "-t", pane, "@agent_state", "working")
        self.pt.tmux("set", "-p", "-t", pane, "@ask_title", "A title")
        # A live seat: a pane with no row has its title dropped.
        row = {"name": "amy-1", "project": "amy", "tmux_socket": self.pt.sock, "tmux_pane": pane}
        with open(os.path.join(self.env["HOME"], "bin", "session"), "w") as f:
            f.write("#!/bin/sh\nprintf '%s\\n' '" + json.dumps([row]) + "'\n")
        out = subprocess.run([TOOL, "--once", "--full", "-L", self.pt.sock], env=self.env,
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        titles = {s["pane"]: s["ask_title"] for projs in json.loads(out.stdout)["realms"].values()
                  for p in projs for s in p["seats"]}
        self.assertEqual(titles.get(pane), "A title")


if __name__ == "__main__":
    unittest.main()
