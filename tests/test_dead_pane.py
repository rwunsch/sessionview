"""sessionview panes: a pane whose session is not live holds no ask.

A killed session runs no SessionEnd, so its pane keeps @ask and @ask_title.
`session list` has no row for it, and the feed gives both empty, but not for a
pane on a realm server, nor when the list fails or is empty. The world is
test_panes' records, in process: the tool's own once() and follow() run, and
tmux, `session list` and atom are stood in for, so no server is needed.
"""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from tests import support

TOOL = os.path.join(support.BIN, "sessionview-panes")
ASK, TITLE = "<a@host>", "A title"
# Another pane's row: the list answered, and %1 is not in it.
OTHER = {"name": "bo-1", "project": "bo", "tmux_socket": "d", "tmux_pane": "%9"}


def load():
    loader = importlib.machinery.SourceFileLoader("sessionview_panes_dead", TOOL)
    spec = importlib.util.spec_from_loader("sessionview_panes_dead", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


P = load()
SESSION_ROWS = P.session_rows          # the real one: setUp stands in for it


class Done(Exception):
    """Ends follow(), which otherwise runs for ever."""


def value(realm=""):
    """One pane, working, with @ask and @ask_title set."""
    return P.F.join(("%1", "main", "0", "win", "100", "", "", "", "working", ASK, TITLE,
                     realm)) + P.R


def asks(snap):
    return [(s["ask"], s["ask_title"]) for projs in snap.values() for p in projs
            for s in p["seats"]]


class DeadPane(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.patch(mock.patch.dict(os.environ, {"HOME": tmp.name, "TMPDIR": tmp.name}))
        self.rows, self.out, self.realm = [OTHER], [], ""
        for name, stand_in in (("sockets", lambda only=(): {"d": 1}),
                               ("watched", lambda name, only: True),
                               ("answers", lambda name: True),
                               ("list_panes", lambda name: P.parse(value(self.realm))),
                               ("list_clients", lambda name: []),
                               ("session_rows", lambda: self.rows),
                               ("work_rows", lambda ids: {}),
                               ("emit", self.out.append)):
            self.patch(mock.patch.object(P, name, stand_in))

    def patch(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def once(self):
        P.once(("d",), "")
        return asks(self.out[-1])

    def test_dead_pane_no_ask(self):
        self.assertEqual(self.once(), [("", "")])

    def test_live_pane_keeps_ask(self):
        self.rows = [{"name": "amy-1", "project": "amy", "tmux_socket": "d", "tmux_pane": "%1"}]
        self.assertEqual(self.once(), [(ASK, TITLE)])

    def follow(self, secs, stop_at=None):
        """[(time, (ask, title))] that follow() prints in SECS, or until it
        prints STOP_AT."""
        realm = self.realm

        class Client:
            def __init__(self, name, ino, q):
                self.ino = ino
                q.put(("value", name, ino, value(realm)))

            def stop(self):
                pass

        deadline, seen = time.time() + secs, []

        def sockets(only=()):             # asked each RESCAN: the way out
            if time.time() > deadline:
                raise Done
            return {"d": 1}

        def emit(snap):
            seen.extend((time.time(), a) for a in asks(snap))
            if asks(snap) == [stop_at]:
                raise Done

        # No context beat inside this test: the feed must wake itself.
        for name, stand_in in (("Client", Client), ("sockets", sockets), ("emit", emit),
                               ("RESCAN", 0.05), ("CTX_EVERY", 600.0), ("JOIN_GAP", 0.3)):
            self.patch(mock.patch.object(P, name, stand_in))
        self.patch(mock.patch.object(P.signal, "signal"))
        with self.assertRaises(Done):
            P.follow(("d",), "")
        return seen

    def test_follow_keeps_the_ask_until_a_later_join_says_gone(self):
        seen = self.follow(5, stop_at=("", ""))
        self.assertEqual([a for _, a in seen], [(ASK, TITLE), ("", "")])
        self.assertGreaterEqual(seen[1][0] - seen[0][0], 0.25)

    def test_realm_pane_keeps_ask(self):
        self.realm = "wren"
        self.assertEqual(self.once(), [(ASK, TITLE)])
        self.assertEqual([a for _, a in self.follow(1)], [(ASK, TITLE)])

    def test_failed_list_keeps_asks(self):
        # The real session_rows: a list that exits non-zero, rows or not,
        # one that says nothing, and one that cannot run.
        self.patch(mock.patch.object(P, "session_rows", SESSION_ROWS))
        for result in (subprocess.CompletedProcess([], 1, json.dumps([OTHER]), ""),
                       subprocess.CompletedProcess([], 1, "", ""),
                       subprocess.CompletedProcess([], 0, "[]", ""),
                       OSError("no session")):
            with self.subTest(result=result), \
                    mock.patch.object(P.subprocess, "run", side_effect=[result]):
                self.assertEqual(self.once(), [(ASK, TITLE)])
        self.patch(mock.patch.object(P, "session_rows", lambda: []))
        self.assertEqual([a for _, a in self.follow(1)], [(ASK, TITLE)])


if __name__ == "__main__":
    unittest.main()
