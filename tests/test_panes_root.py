"""sessionview panes: each seat's ask root, its stage and its step.

The step is the ask the pane holds (@ask). The root (the top ask it
serves) and that root's stage are atomnote's to say: the feed asks one
`atom asks --root` over every ask the panes hold and copies the answer
onto each seat. These checks stand a runner in for atom, so they say what
the feed does with an answer, with none, and with an atom that fails.
"""
import importlib.machinery
import importlib.util
import json
import os
import queue
import signal
import subprocess
import threading
import time
import unittest

from tests import support

TOOL = os.path.join(support.BIN, "sessionview-panes")


def load():
    loader = importlib.machinery.SourceFileLoader("sessionview_panes_root", TOOL)
    spec = importlib.util.spec_from_loader("sessionview_panes_root", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


P = load()
ROOT, STEP = "<root.1@host>", "<step.2@host>"
KEYS = ("ask_root", "ask_root_title", "ask_stage", "ask_stage_whose")


def pane(pane_id, ask="", ask_title=""):
    return dict(zip(P.FIELDS, (pane_id, "main", "0", "win", "100", "", "working", "", "", ask,
                               ask_title, "")))


def row(ident, root="", root_title="", stage="", whose="", title=""):
    return {"id": ident, "title": title, "root": root, "root_title": root_title, "stage": stage,
            "whose": whose}


class Atom:
    """A stand-in for subprocess.run: answers `atom asks --root` from ROWS."""

    def __init__(self, rows=None, code=0, out=None, error=None):
        self.rows, self.code, self.out, self.error, self.calls = rows or {}, code, out, error, []

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        if self.error:
            raise self.error
        ids = [P.bare(cmd[i + 1]) for i, a in enumerate(cmd) if a == "--root"]
        out = self.out if self.out is not None else json.dumps([self.rows.get(i, row(i)) for i in ids])
        return subprocess.CompletedProcess(cmd, self.code, out, "")


def seats_of(panes, work):
    seats = {("default", r["pane"]): {"name": "amy-" + r["pane"][1:], "project": "p"}
             for r in panes["default"]}
    snap = P.snapshot(panes, seats, P.Since(), 1000, work=work)
    return {s["pane"]: s for s in snap["default"][0]["seats"]}


class Asking(unittest.TestCase):

    def test_one_atom_process_asks_every_ask_the_panes_hold_once(self):
        panes = {"default": [pane("%1", ROOT), pane("%2", STEP), pane("%3", STEP), pane("%4")],
                 "other": [pane("%1", ROOT)]}
        ids = P.ask_ids(panes)
        self.assertEqual(ids, ("root.1@host", "step.2@host"))
        atom = Atom()
        P.work_rows(ids, run=atom)
        self.assertEqual(len(atom.calls), 1)
        cmd, kw = atom.calls[0]
        self.assertEqual(cmd[1:], ["asks", "--root", ROOT, "--root", STEP, "-f", "json"])
        self.assertEqual(kw.get("timeout"), P.WORK_TIMEOUT)

    def test_no_ask_on_any_pane_asks_nothing(self):
        atom = Atom()
        self.assertEqual(P.work_rows(P.ask_ids({"default": [pane("%1")]}), run=atom), {})
        self.assertEqual(atom.calls, [])

    def test_an_atom_that_is_missing_fails_is_slow_or_unreadable_gives_none(self):
        for name, atom in (("missing", Atom(error=FileNotFoundError("atom"))),
                           ("fails", Atom(code=2)),
                           ("slow", Atom(error=subprocess.TimeoutExpired("atom", 10))),
                           ("not json", Atom(out="asks: no")),
                           ("not a list", Atom(out="{}"))):
            with self.subTest(atom=name):
                self.assertIsNone(P.work_rows(("root.1@host",), run=atom))


class Seat(unittest.TestCase):

    def test_a_step_under_a_root_gets_the_root_its_title_and_its_stage(self):
        work = P.work_rows(("step.2@host",), run=Atom({"step.2@host": row(
            "step.2@host", "root.1@host", "Seats start at home", "design", "zed")}))
        seat = seats_of({"default": [pane("%1", STEP, "S5: drafts")]}, work)["%1"]
        self.assertEqual([seat[k] for k in KEYS], [ROOT, "Seats start at home", "design", "zed"])
        self.assertEqual((seat["ask"], seat["ask_title"]), (STEP, "S5: drafts"))

    def test_root_itself_the_root_is_the_ask_as_the_pane_wrote_it(self):
        for held in (ROOT, "root.1@host"):      # a hand-set @ask may have no brackets
            with self.subTest(ask=held):
                work = P.work_rows((P.bare(held),), run=Atom({"root.1@host": row(
                    "root.1@host", "root.1@host", "Seats start at home", "do")}))
                seat = seats_of({"default": [pane("%1", held)]}, work)["%1"]
                self.assertEqual(seat["ask_root"], seat["ask"])
                self.assertEqual(seat["ask_stage"], "do")

    def test_no_ask_gives_empty_root_title_and_stage(self):
        work = {"root.1@host": row("root.1@host", "root.1@host", "A title", "do")}
        seat = seats_of({"default": [pane("%1")]}, work)["%1"]
        self.assertEqual([seat[k] for k in KEYS], ["", "", "", ""])

    def test_an_ask_atom_finds_no_root_for_gives_empty_and_never_a_guess(self):
        work = P.work_rows(("step.2@host",), run=Atom({"step.2@host": row(
            "step.2@host", "", "left over", "do", "bob")}))
        seat = seats_of({"default": [pane("%1", STEP)]}, work)["%1"]
        self.assertEqual([seat[k] for k in KEYS], ["", "", "", ""])

    def test_no_answer_at_all_gives_empty(self):
        for work in (None, {}):
            with self.subTest(work=work):
                seat = seats_of({"default": [pane("%1", STEP)]}, work)["%1"]
                self.assertEqual([seat[k] for k in KEYS], ["", "", "", ""])

    def test_the_flat_record_carries_them_too(self):
        work = {"step.2@host": row("step.2@host", "root.1@host", "A title", "review", "bob")}
        flat = P.snapshot({"default": [pane("%1", STEP)]}, {}, P.Since(), 1000, flat=True, work=work)
        self.assertEqual([flat[0][k] for k in KEYS], [ROOT, "A title", "review", "bob"])


@support.needs_host
class Follow(unittest.TestCase):
    """The real feed on a private server, with a stub atom: the answer is
    printed when it lands, and again when the stage moves, though no pane
    changed."""

    def test_follow_prints_the_stage_and_prints_again_when_it_moves(self):
        support.require_tmux()
        with support.private_tmux("root") as pt, support.scratch_env() as (env, home):
            r = pt.tmux("new-session", "-d", "-s", "home", "-x", "80", "-y", "24")
            self.assertEqual(r.returncode, 0, r.stderr)
            pane_id = pt.tmux("display", "-p", "-t", "home:", "#{pane_id}").stdout.strip()
            pt.tmux("set", "-p", "-t", pane_id, "@agent_state", "working")
            pt.tmux("set", "-p", "-t", pane_id, "@ask", STEP)
            flag, stub = os.path.join(home, "moved"), os.path.join(home, "bin")
            os.makedirs(stub)
            seat = {"name": "amy-1", "project": "amy", "host": None, "tmux_socket": pt.sock,
                    "tmux_pane": pane_id}
            with open(os.path.join(stub, "session"), "w") as f:
                f.write("#!/bin/sh\nprintf '%s\\n' '" + json.dumps([seat]) + "'\n")
            # define until the test makes FLAG, design after.
            with open(os.path.join(stub, "atom"), "w") as f:
                f.write("#!/bin/sh\nif [ -e %s ]; then s=design; else s=define; fi\n"
                        "printf '%%s\\n' '%s' | sed \"s/STAGE/$s/\"\n"
                        % (flag, json.dumps([row("step.2@host", "root.1@host", "A title", "STAGE",
                                                 "zed")])))
            for name in ("session", "atom"):
                os.chmod(os.path.join(stub, name), 0o755)
            env = pt.env(env)
            env["PATH"] = stub + os.pathsep + env["PATH"]
            env["SESSIONVIEW_ATOM"] = os.path.join(stub, "atom")
            env["SESSIONVIEW_PANES_WORK_EVERY"] = "1"
            proc = subprocess.Popen([TOOL, "--follow", "-L", pt.sock], env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    start_new_session=True, text=True)

            # A thread reads the lines: two that land in one read would leave the
            # second in Python's buffer, where select() on the pipe never sees it.
            got_lines = queue.Queue()
            threading.Thread(target=lambda: [got_lines.put(line) for line in proc.stdout],
                             daemon=True).start()

            def until(stage, timeout):
                deadline, seen = time.time() + timeout, []
                while time.time() < deadline:
                    try:
                        snap = json.loads(got_lines.get(timeout=1))
                    except queue.Empty:
                        continue
                    got = [(s["ask_root"], s["ask_stage"]) for projs in snap.values() for p in projs
                           for s in p["seats"]]
                    seen.append(got)
                    if got == [(ROOT, stage)]:
                        return True, seen
                return False, seen

            try:
                first = until("define", 15)
                open(flag, "w").close()
                second = until("design", 15)
            finally:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=5)
            self.assertTrue(first[0], "no line with the root and its stage: %r" % (first[1],))
            self.assertTrue(second[0], "no new line when the stage moved: %r" % (second[1],))


if __name__ == "__main__":
    unittest.main()
