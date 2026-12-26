"""sessionview agents: the finder, a project opened by name.

`/` or a click on the foot's row opens it. Its list is every store's
projects, as `tm` reports them; a pick goes to the project's session, made
first by `sessionview-session` when it has none. tm, tmux and
sessionview-session are stubbed: these checks read what would run.
"""
import importlib.machinery
import importlib.util
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from tests import support

TOOL = os.path.join(support.BIN, "sessionview-agents")
TTY = "/dev/ttys042"


def load():
    loader = importlib.machinery.SourceFileLoader("sessionview_agents_finder", TOOL)
    spec = importlib.util.spec_from_loader("sessionview_agents_finder", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


A = load()


def rec(name, store="one", server="default", path="/stores/one"):
    return {"name": name, "store": store, "server": server, "path": path}


PROJECTS = [rec("webapp"), rec("api"), rec("docs"), rec("web-old"),
            rec("apiary", "two", "tm-store-two", "/stores/two"), rec("deploy", "two", "tm-store-two", "/stores/two")]
SNAP = {"servers": [{"name": "default", "label": "one"}],
        "sessions": [{"server": "default", "name": "main"}, {"server": "default", "name": "api"}],
        "realms": {"one": [{"name": "p", "seats": [
            {"name": "amy-84", "state": "working", "pane": "%2", "session": "main", "server": "default",
             "since": 1000, "reason": "", "ask": ""}]}]}}


class Catalog(unittest.TestCase):
    def test_every_stores_projects_with_what_opens_them(self):
        asked = []

        def run(argv):
            asked.append(argv)
            if argv[:3] == ["tm", "store", "list"]:
                return json.dumps([{"name": "default", "store": "one", "socket": "default", "path": "/stores/one"},
                                   {"name": "two", "path": "/stores/two", "socket": "tm-store-two"},
                                   {"name": "nopath"}])
            return json.dumps([{"name": "api"}, {"name": ""}, "junk"] if argv[-1] == "/stores/one"
                              else [{"name": "deploy"}])
        self.assertEqual(A.catalog(run), [
            {"store": "one", "name": "api", "server": "default", "path": "/stores/one"},
            {"store": "two", "name": "deploy", "server": "tm-store-two", "path": "/stores/two"}])
        self.assertEqual(asked[1], ["tm", "project", "list", "-f", "json", "--store", "/stores/one"])
        self.assertEqual(len(asked), 3)                         # a store with no path is not asked

    def test_no_tm_or_an_answer_that_is_not_json_is_an_empty_list(self):
        self.assertEqual(A.catalog(lambda argv: ""), [])
        self.assertEqual(A.catalog(lambda argv: "No such command 'store'"), [])
        self.assertEqual(A.catalog(lambda argv: '{"not": "a list"}'), [])


class Matches(unittest.TestCase):
    def names(self, query, servers=("default",)):
        return [r["name"] for r in A.matches(PROJECTS, query, servers)]

    def test_no_query_lists_the_shown_realms_projects_first(self):
        self.assertEqual(self.names(""), ["api", "docs", "webapp", "web-old", "apiary", "deploy"])

    def test_a_name_that_holds_the_query_early_comes_first(self):
        self.assertEqual(self.names("api"), ["api", "apiary"])
        self.assertEqual(self.names("web"), ["webapp", "web-old"])

    def test_letters_in_order_match_only_when_no_name_holds_the_text(self):
        self.assertEqual(self.names("do"), ["docs"])              # deploy has d..o, and is left out
        self.assertEqual(self.names("ai"), ["api", "apiary"])
        self.assertEqual(self.names("wo"), ["web-old"])
        self.assertEqual(self.names("dp"), ["deploy"])
        self.assertEqual(self.names("pa"), ["apiary"])
        self.assertEqual(self.names("ap"), ["api", "apiary", "webapp"])
        self.assertEqual(self.names("zz"), [])

    def test_the_shown_realm_breaks_a_tie(self):
        self.assertEqual(self.names("d", servers=("tm-store-two",))[:2], ["deploy", "docs"])
        self.assertEqual(self.names("d")[:2], ["docs", "deploy"])

    def test_at_most_ten_rows(self):
        many = [rec("p%02d" % n) for n in range(30)]
        self.assertEqual(len(A.matches(many, "p")), 10)


class Box(unittest.TestCase):
    def draw(self, finder, size=(40, 24)):
        lines, hits = A.frame(SNAP, focus=("default", "main", "%2"), size=size, now=1000.0, ui={"finder": finder})
        return [A.plain(row) for row in lines], hits

    def test_the_foot_has_the_finders_row(self):
        text, hits = self.draw(None)
        row = [i for i, t in enumerate(text) if "Find a project" in t]
        self.assertEqual(len(row), 1)
        self.assertEqual(hits[row[0]], ("find",))

    def test_a_view_without_a_find_section_has_no_row(self):
        lines, hits = A.frame(SNAP, {"sections": [{"kind": "realm"}, {"kind": "agents"}]}, size=(40, 24))
        self.assertNotIn("Find a project", "\n".join(A.plain(r) for r in lines))
        self.assertNotIn(("find",), hits.values())

    def test_the_open_box_lists_matches_and_each_row_is_a_click(self):
        rows = A.matches(PROJECTS, "api", ("default",))
        text, hits = self.draw({"query": "api", "pick": 1, "rows": rows})
        self.assertEqual({len(t) for t in text}, {40})
        at = sorted(i for i, k in hits.items() if k[0] == "project")
        self.assertEqual([hits[i] for i in at], [("project", 0), ("project", 1)])
        self.assertEqual(at[1], at[0] + 1)
        self.assertIn("api ", text[at[0]])
        self.assertIn("apiary", text[at[1]])
        self.assertTrue(text[at[1]].rstrip().endswith("two"))   # the store, at the right
        self.assertTrue(any("⌕ api" in t for t in text))

    def test_rows_under_the_box_take_no_click(self):
        many = {"servers": SNAP["servers"], "sessions": SNAP["sessions"], "realms": {"one": [{"name": "p", "seats": [
            dict(SNAP["realms"]["one"][0]["seats"][0], name="s%02d-aa" % n, pane="%%%d" % n) for n in range(12)]}]}}
        ui = {"finder": {"query": "", "pick": 0, "rows": A.matches(PROJECTS, "")}}
        _, bare = A.frame(many, size=(40, 20), now=1000.0)
        lines, hits = A.frame(many, size=(40, 20), now=1000.0, ui=ui)
        text = [A.plain(row) for row in lines]
        top = [i for i, t in enumerate(text) if "▄" in t][0]
        bottom = [i for i, t in enumerate(text) if "▀" in t][0]
        self.assertGreater(len([y for y in range(top, bottom + 1) if bare.get(y, ("",))[0] == "agent"]), 3)
        self.assertEqual({hits[y][0] for y in range(top, bottom + 1) if y in hits}, {"project"})
        self.assertEqual(hits[top - 1][0], "agent")             # the rows above it still click

    def test_no_match_says_so_and_a_list_still_loading_says_that(self):
        text, hits = self.draw({"query": "zz", "pick": 0, "rows": []})
        self.assertIn("no project by that name", "\n".join(text))
        self.assertNotIn("project", {k[0] for k in hits.values()})
        text, _ = self.draw({"query": "", "pick": 0, "rows": [], "empty": "  reading the projects..."})
        self.assertIn("reading the projects", "\n".join(text))


class Keys(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        pin = os.path.join(self.tmp.name, "frame.tty")
        with open(pin, "w", encoding="utf-8") as f:
            f.write(TTY)
        patch = mock.patch.dict(os.environ, {"SESSIONVIEW_PIN": pin})
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("SESSIONVIEW_FRAME", None)
        self.ran, self.sessions = [], "main\napi\n"

        self.made_rc, self.timeouts = 0, []

        def run(argv):
            self.ran.append(list(argv))
            return self.sessions if "list-sessions" in argv else ""

        def call(argv, timeout=None):                            # sessionview-session, stubbed
            self.ran.append(list(argv))
            self.timeouts.append(timeout)
            self.sessions += argv[1] + "\n"
            return self.made_rc
        self.bar = A.Bar(run=run, call=call)
        self.addCleanup(os.close, self.bar.wake_r)
        self.addCleanup(os.close, self.bar.wake_w)
        self.bar.snap, self.bar.focus = SNAP, ("default", "main", "%2")
        self.bar.projects, self.bar.projects_at = PROJECTS, time.time()
        self.bar.draw((40, 24))                                  # the realm shown is known after a draw

    def moves(self, n=1):
        end = time.time() + 5
        while time.time() < end and len([a for a in self.ran if "switch-client" in a or "detach-client" in a]) < n:
            time.sleep(0.01)
        return [a for a in self.ran if "switch-client" in a or "detach-client" in a]

    def test_slash_opens_it_and_typing_filters_not_reloads(self):
        self.bar.take("/")
        self.assertEqual(self.bar.finder, {"query": "", "pick": 0})
        self.bar.take("qvd")                                     # keys that mean something outside it
        self.assertEqual(self.bar.finder["query"], "qvd")
        self.bar.take("\x7f\x7f\x7f")
        self.assertEqual(self.bar.finder["query"], "")

    def test_a_click_on_the_foots_row_opens_it(self):
        self.bar.click(("find",))
        self.assertIsNotNone(self.bar.finder)

    def test_escape_closes_it_and_a_click_outside_closes_it_and_does_no_more(self):
        self.bar.take("/")
        self.bar.take("\x1b")
        self.assertIsNone(self.bar.finder)
        self.bar.take("/")
        self.bar.click(("space", "default", "main"))
        self.assertIsNone(self.bar.finder)
        self.assertEqual(self.moves(0), [])

    def test_arrows_move_the_pick_and_stay_inside_the_list(self):
        self.bar.take("/api")
        self.bar.take("\x1b[B\x1b[B\x1b[B")
        self.assertEqual(self.bar.finder["pick"], 1)
        self.bar.take("\x1b[A\x1b[A")
        self.assertEqual(self.bar.finder["pick"], 0)
        self.assertEqual(self.bar.finder["query"], "api")        # no letter of an arrow was typed

    def test_enter_on_a_project_with_a_session_goes_to_it_and_makes_nothing(self):
        self.bar.take("/api\r")
        self.assertIsNone(self.bar.finder)
        self.assertEqual(self.moves(), [["tmux", "-L", "default", "switch-client", "-c", TTY, "-t", "=api"]])
        self.assertFalse(any(a[0].endswith("sessionview-session") for a in self.ran))

    def test_a_project_with_no_session_is_made_then_shown(self):
        self.bar.take("/docs\r")
        self.assertEqual(self.moves(), [["tmux", "-L", "default", "switch-client", "-c", TTY, "-t", "=docs"]])
        made = [a for a in self.ran if a[0].endswith("sessionview-session")]
        self.assertEqual([a[1:] for a in made], [["docs", "--socket", "default", "--store", "/stores/one"]])
        self.assertLess(self.ran.index(made[0]), self.ran.index(self.moves()[0]))
        self.assertEqual(self.timeouts, [30])                    # its own time, not a tmux call's 5 s

    def test_an_open_that_failed_moves_nothing_though_a_session_is_there(self):
        self.made_rc = 1                                         # cut short: a half-built session is listed
        self.bar.take("/docs\r")
        end = time.time() + 5
        while time.time() < end and "could not open" not in self.bar.ui["note"]:
            time.sleep(0.01)
        self.assertIn("could not open docs", self.bar.ui["note"])
        self.assertEqual(self.moves(0), [])

    def test_a_session_that_was_not_made_moves_nothing_and_says_so(self):
        self.bar.call = lambda argv, timeout=None: 0
        self.bar.take("/docs\r")
        end = time.time() + 5
        while time.time() < end and "could not open" not in self.bar.ui["note"]:
            time.sleep(0.01)
        self.assertIn("could not open docs", self.bar.ui["note"])
        self.assertEqual(self.moves(0), [])

    def test_a_click_on_a_row_opens_that_row(self):
        self.bar.take("/api")
        self.bar.click(("project", 1))                           # apiary, on the other store's server
        moved = self.moves()
        self.assertEqual(moved[0][3], "detach-client")
        self.assertTrue(moved[0][-1].endswith(" -L tm-store-two attach -t =apiary"), moved[0][-1])

    def test_the_list_is_asked_for_once_when_first_opened(self):
        self.bar.projects = None
        asked = []
        self.bar.run = lambda argv: asked.append(argv) or "[]"
        self.bar.take("/")
        end = time.time() + 5
        while time.time() < end and self.bar.projects is None:
            time.sleep(0.01)
        self.assertEqual(self.bar.projects, [])
        self.assertEqual(asked, [["tm", "store", "list", "-f", "json"]])
        self.bar.take("\x1b/")
        time.sleep(0.05)
        self.assertEqual(len(asked), 1)


if __name__ == "__main__":
    unittest.main()
