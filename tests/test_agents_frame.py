"""sessionview agents: the frame, drawn from fixtures.

frame() is pure, so each rule of the view is one snapshot in and rows out:
where a seat sits (Needs you, Working, Waiting, Free), what is cut when a
row is too long, what a click on a row means, that one realm is drawn when
the feed holds two, and that a recipe can say what is shown but an unknown
key only earns a note.
"""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest

from tests import support

TOOL = os.path.join(support.BIN, "sessionview-agents")


def load():
    loader = importlib.machinery.SourceFileLoader("sessionview_agents", TOOL)
    spec = importlib.util.spec_from_loader("sessionview_agents", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


A = load()


def seat(name, state, pane, session="main", server="default", **more):
    return dict({"name": name, "state": state, "pane": pane, "session": session, "server": server,
                 "since": 1000, "reason": "", "ask": ""}, **more)


def snap(seats, servers=(("default", "kin"),), sessions=None):
    """A --full feed line holding SEATS; every seat's session exists on its server."""
    sessions = sessions or sorted({(s["server"], s["session"]) for s in seats})
    return {
        "realms": {"any": [{"name": "p", "asks": 0, "seats": list(seats)}]},
        "servers": [{"name": n, "label": lab} for n, lab in servers],
        "sessions": [{"server": sv, "name": nm, "realm": "", "seats": 0} for sv, nm in sessions],
    }


def draw(data, **kw):
    kw.setdefault("size", (38, 30))
    kw.setdefault("now", 1000 + 125)
    lines, hits = A.frame(data, **kw)
    return [A.plain(l) for l in lines], hits


def row_of(text, needle):
    return next(i for i, l in enumerate(text) if needle in l)


class Stages(unittest.TestCase):
    def test_a_blocked_seat_sits_under_needs_you_with_its_reason(self):
        text, _ = draw(snap([seat("bob-a2", "blocked", "%1", reason="Needs permission: Bash"),
                             seat("amy-84", "working", "%2")]))
        needs, working = row_of(text, "Needs you"), row_of(text, "Working")
        self.assertLess(needs, working)
        self.assertIn("bob", text[needs + 1])
        self.assertIn("Needs permission: Bash", text[needs + 2])

    def test_a_stopped_seat_waits_with_an_ask_and_is_free_without(self):
        data = snap([seat("cleo-61", "done", "%1", ask="<a@x>"), seat("amy-84", "done", "%2"),
                     seat("bob-a2", "idle", "%3", ask="<b@x>"), seat("zed-18", "idle", "%4")])
        text, _ = draw(data)
        waiting, free = row_of(text, "Waiting"), row_of(text, "Free")
        between = "\n".join(text[waiting:free])
        after = "\n".join(text[free:row_of(text, "Spaces")])
        self.assertIn("cleo", between)
        self.assertIn("bob", between)
        self.assertNotIn("amy", between)
        self.assertIn("amy", after)
        self.assertIn("zed", after)
        self.assertFalse(any(l.strip() in ("Done", "Idle") for l in text))

    def test_stage_is_the_state_then_the_ask(self):
        self.assertEqual(A.stage({"state": "blocked", "ask": "<a@x>"}), "needs")
        self.assertEqual(A.stage({"state": "working"}), "working")
        self.assertEqual(A.stage({"state": "done", "ask": "<a@x>"}), "waiting")
        self.assertEqual(A.stage({"state": "done", "ask": ""}), "free")
        self.assertEqual(A.stage({"state": "idle"}), "free")


class Rows(unittest.TestCase):
    def test_every_row_is_the_frames_width_and_there_are_size_rows(self):
        data = snap([seat("a-very-long-seat-name-that-cannot-fit-the-row", "working", "%1")])
        for cols, rows in ((38, 30), (24, 12), (60, 50)):
            text, _ = draw(data, size=(cols, rows))
            self.assertEqual(len(text), rows)
            self.assertEqual({len(l) for l in text}, {cols})

    def test_a_long_name_is_cut_and_the_age_on_the_right_stays(self):
        text, _ = draw(snap([seat("a-very-long-seat-name-that-cannot-fit-the-row", "working", "%1")]),
                       size=(24, 12))
        row = text[row_of(text, "a-very")]
        self.assertIn("…", row)
        self.assertTrue(row.rstrip().endswith("2m"), row)

    def test_a_click_on_a_cut_row_still_means_that_seat(self):
        data = snap([seat("a-very-long-seat-name-that-cannot-fit-the-row", "working", "%7"),
                     seat("amy-84", "working", "%2")])
        text, hits = draw(data, size=(24, 14))
        self.assertEqual(hits[row_of(text, "a-very")], ("agent", "default", "main", "%7"))
        self.assertEqual(hits[row_of(text, "amy")], ("agent", "default", "main", "%2"))

    def test_the_suffix_goes_while_the_name_is_the_only_one(self):
        text, _ = draw(snap([seat("zed-18", "working", "%1"), seat("bob-a2", "working", "%2"),
                             seat("bob-b4", "working", "%3")]))
        joined = "\n".join(text)
        self.assertIn(" zed ", joined)
        self.assertNotIn("zed-18", joined)
        self.assertIn("bob-a2", joined)
        self.assertIn("bob-b4", joined)

    def test_the_ask_sits_under_the_name_and_is_its_own_click(self):
        title = "Sidebar v3 on live states: needs input raises its hand and drops back when answered"
        data = snap([seat("zed-18", "working", "%5", ask="<ask@x>")])
        text, hits = draw(data, ui={"titles": {"<ask@x>": title}})
        name = row_of(text, "zed")
        self.assertEqual(hits[name], ("agent", "default", "main", "%5"))
        self.assertIn("Sidebar v3 on live states", text[name + 1])
        self.assertEqual(hits[name + 1], ("ask", "<ask@x>"))
        self.assertEqual(hits[name + 2], ("ask", "<ask@x>"))
        self.assertTrue(text[name + 2].rstrip().endswith("…"), text[name + 2])
        self.assertNotEqual(hits.get(name + 3), ("ask", "<ask@x>"))

    def test_the_bar_marks_the_frame_clients_pane_and_space(self):
        data = snap([seat("amy-84", "working", "%2"), seat("bob-a2", "working", "%3")])
        text, _ = draw(data, focus=("default", "main", "%3"))
        self.assertTrue(text[row_of(text, "bob")].startswith("▎"))
        self.assertFalse(text[row_of(text, "amy")].startswith("▎"))
        self.assertTrue(text[row_of(text, " M ")].startswith("▎"))


class Realms(unittest.TestCase):
    def two(self):
        return snap([seat("amy-84", "working", "%2"),
                     seat("bob-11", "blocked", "%9", session="job", server="tm-store-partner", reason="Needs you")],
                    servers=(("default", "kin"), ("tm-store-partner", "partner"), ("scratch", "")),
                    sessions=[("default", "main"), ("tm-store-partner", "job"), ("scratch", "junk")])

    def test_one_realm_is_drawn_when_the_feed_holds_two(self):
        text, hits = draw(self.two(), focus=("default", "main", "%2"))
        joined = "\n".join(text)
        self.assertIn("kin", text[row_of(text, "▾")])
        self.assertIn("amy", joined)
        self.assertNotIn("bob", joined)
        self.assertNotIn("partner", joined)
        self.assertNotIn("junk", joined)
        self.assertIn("▲1 elsewhere", joined)
        self.assertNotIn(("realm", "partner"), hits.values())

    def test_the_open_menu_lists_the_other_realm_with_its_counts(self):
        text, hits = draw(self.two(), focus=("default", "main", "%2"), ui={"menu": True})
        row = row_of(text, "partner")
        self.assertEqual(hits[row], ("realm", "partner"))
        self.assertIn("▲1", text[row])

    def test_the_realm_follows_the_client_unless_a_pick_is_held(self):
        realms = A.realms_of(self.two())
        self.assertEqual(sorted(realms), ["kin", "partner"])
        self.assertEqual(A.pick_realm(realms, ("tm-store-partner", "job", "%9")), "partner")
        self.assertEqual(A.pick_realm(realms, ("tm-store-partner", "job", "%9"), held="kin"), "kin")
        self.assertEqual(A.pick_realm(realms, ("elsewhere", "", ""), last="partner"), "partner")
        self.assertEqual(A.pick_realm(realms, ("elsewhere", "", "")), "kin")
        self.assertIsNone(A.pick_realm({}))

    def test_two_servers_with_one_label_are_one_realm(self):
        data = snap([seat("amy-84", "working", "%2"), seat("cleo", "idle", "%1", session="home", server="kin")],
                    servers=(("default", "kin"), ("kin", "kin")))
        text, hits = draw(data, focus=("kin", "home", "%1"))
        joined = "\n".join(text)
        self.assertIn("amy", joined)
        self.assertIn("cleo", joined)
        self.assertIn(("space", "kin", "home"), hits.values())
        self.assertIn(("space", "default", "main"), hits.values())


class Recipes(unittest.TestCase):
    def test_a_recipe_says_what_is_shown(self):
        data = snap([seat("amy-84", "working", "%2")])
        text, hits = draw(data, recipe={"sections": [{"kind": "realm"},
                                                      {"kind": "agents", "group": "none", "row": ["name", "space"]}]})
        joined = "\n".join(text)
        self.assertNotIn("Working", joined)
        self.assertNotIn("Spaces", joined)
        self.assertIn("main", text[row_of(text, "amy")])
        self.assertFalse(any(k[0] == "space" for k in hits.values()))

    def test_an_unknown_key_earns_a_note_and_changes_nothing_else(self):
        data = snap([seat("amy-84", "working", "%2")])
        odd = {"sections": [{"kind": "realm"}, {"kind": "agents", "colour": "pink", "row": ["name", "mood"]},
                            {"kind": "banner"}]}
        self.assertEqual(A.check(odd), ["recipe: agents has no key 'colour'", "recipe: no row field 'mood'",
                                        "recipe: no section kind 'banner'"])
        text, _ = draw(data, recipe=odd)
        joined = "\n".join(text)
        self.assertIn("recipe: agents has no key 'colour'", joined)
        self.assertIn("recipe: no section kind 'banner'", joined)
        self.assertIn("amy", joined)
        self.assertEqual(A.check(A.RECIPE), [])

    def test_the_census_counts_the_shown_realms_agents(self):
        text, _ = draw(snap([seat("amy-84", "working", "%2"), seat("bob-a2", "blocked", "%3"),
                             seat("zed-18", "done", "%4")]))
        self.assertIn("3 agents", text[-4])               # above the finder's row
        self.assertIn("▲1", text[-4])
        self.assertIn("●1", text[-4])


class WideText(unittest.TestCase):
    """A wide character takes two columns: rows are measured in columns, not characters."""

    def rows(self, title, row=("name", "ask"), second=""):
        data = snap([seat("amy-84", "working", "%2", ask="<a@x>")])
        recipe = {"sections": [{"kind": "agents", "row": list(row), "second": second}]}
        lines, _ = A.frame(data, recipe, size=(38, 12), now=1000.0, ui={"titles": {"<a@x>": title}})
        return [A.plain(r) for r in lines]

    def test_cols_counts_wide_and_combining_characters(self):
        self.assertEqual(A.cols("abc"), 3)
        self.assertEqual(A.cols("日本語"), 6)
        self.assertEqual(A.cols("e\u0301"), 1)
        self.assertEqual(A.cut("日本語", 5), "日本")
        self.assertEqual(A.cut("abc", 2), "ab")

    def test_a_wide_title_is_cut_in_columns_and_the_age_holds_its_place(self):
        text = self.rows("日本語のタイトルです" * 4)
        row = [t for t in text if "amy" in t][0]
        self.assertEqual(A.cols(row), 38)
        self.assertTrue(row.endswith(" now "), repr(row))
        self.assertIn("…", row)
        self.assertEqual({A.cols(t) for t in text}, {38})

    def test_a_wide_title_on_its_own_line_never_runs_past_the_edge(self):
        text = self.rows("日本語のタイトルです" * 4, row=("name",), second="ask")
        self.assertEqual({A.cols(t) for t in text}, {38})
        self.assertTrue(any("日本語" in t for t in text))


class Command(unittest.TestCase):
    def run_tool(self, *args):
        with support.scratch_env() as (env, _home):
            return subprocess.run([TOOL, *args], capture_output=True, text=True, env=env)

    def test_snapshot_draws_one_frame_and_exits(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(snap([seat("amy-84", "working", "%2")]), f)
        try:
            r = self.run_tool("--snapshot", f.name, "--cols", "30", "--rows", "9", "--plain")
        finally:
            os.unlink(f.name)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(r.stdout.split("\n")) - 1, 9)
        self.assertIn("amy", r.stdout)
        self.assertNotIn("\x1b", r.stdout)

    def test_a_bad_argument_is_exit_2_with_the_usage(self):
        for args in (("--bogus",), ("--cols", "wide", "--snapshot", "x")):
            r = self.run_tool(*args)
            self.assertEqual(r.returncode, 2, args)
            self.assertIn("usage: sessionview agents", r.stderr)

    def test_a_file_that_is_not_a_snapshot_is_exit_1(self):
        r = self.run_tool("--snapshot", "/nonexistent/snap.json")
        self.assertEqual(r.returncode, 1)
        self.assertIn("cannot read", r.stderr)


if __name__ == "__main__":
    unittest.main()
