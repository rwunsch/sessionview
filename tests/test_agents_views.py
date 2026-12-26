"""sessionview agents: views, looks and the keys that change them.

A view says WHAT is shown and a look HOW; both come from the settings
(agents_views, agents_looks) and the sidebar's keys step through them and
write the choice back. These checks read the shipped template, so a view
the sidebar cannot draw, or a look with a colour it cannot read, goes red
here and not in someone's sidebar.
"""
import importlib.machinery
import importlib.util
import json
import os
import time
import unittest

from tests import support

TOOL = os.path.join(support.BIN, "sessionview-agents")
COLOURS = ("surface", "text", "muted", "line", "blocked", "error", "working", "done", "accent")


def load():
    loader = importlib.machinery.SourceFileLoader("sessionview_agents_views", TOOL)
    spec = importlib.util.spec_from_loader("sessionview_agents_views", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


A = load()
with open(os.path.join(support.CONFIG, "config.json"), encoding="utf-8") as _f:
    TEMPLATE = json.load(_f)


def seat(name, state, pane, session="main", **more):
    return dict({"name": name, "state": state, "pane": pane, "session": session, "server": "default",
                 "since": 1000, "reason": "", "ask": ""}, **more)


SNAP = {"servers": [{"name": "default", "label": "one"}],
        "sessions": [{"server": "default", "name": "main"}, {"server": "default", "name": "side"}],
        "realms": {"one": [{"name": "p", "seats": [seat("amy-84", "working", "%2"),
                                                   seat("bob-a2", "idle", "%3", session="side")]}]}}
FOCUS = ("default", "main", "%2")


def draw(look=None, recipe=None, size=(40, 24)):
    lines, hits = A.frame(SNAP, recipe, look, FOCUS, size, now=1000.0)
    return lines, [A.plain(row) for row in lines], hits


class Template(unittest.TestCase):
    def test_every_shipped_view_draws_without_a_note(self):
        self.assertIn(TEMPLATE["agents_view"], TEMPLATE["agents_views"])
        for name, view in TEMPLATE["agents_views"].items():
            with self.subTest(view=name):
                self.assertEqual(A.check(view), [])
                _, text, _ = draw(recipe=view)
                self.assertIn("amy", "\n".join(text))

    def test_every_shipped_view_says_how_full_a_seat_is(self):
        ui = {"ctx": {("default", "%2"): 37}}
        views = dict(TEMPLATE["agents_views"], built_in=A.RECIPE)
        for name, view in views.items():
            with self.subTest(view=name):
                lines, _ = A.frame(SNAP, view, None, FOCUS, (40, 24), now=1000.0, ui=ui)
                self.assertIn("37%", "\n".join(A.plain(row) for row in lines))

    def test_every_shipped_look_has_nine_colours_the_sidebar_can_read(self):
        self.assertIn(TEMPLATE["agents_look"], TEMPLATE["agents_looks"])
        for name, look in TEMPLATE["agents_looks"].items():
            with self.subTest(look=name):
                self.assertEqual(sorted(look), sorted(COLOURS))
                for key in COLOURS:
                    self.assertRegex(look[key], r"^#[0-9a-fA-F]{6}$")
                    self.assertEqual(A.colours(look)[key], A.hx(look[key]))

    def test_the_shipped_drawing_needs_no_special_font(self):
        self.assertIn(TEMPLATE["agents_corners"], A.CORNERS)
        self.assertNotEqual(TEMPLATE["agents_corners"], "soft")
        self.assertIs(TEMPLATE["agents_pills"], False)
        self.assertIs(TEMPLATE["agents_dense"], False)
        lines, _, _ = draw()
        self.assertNotIn(A.CAP_L, "".join(lines))


class Drawing(unittest.TestCase):
    def body(self, text):
        """The rows from the top down to the last agent or space row."""
        last = max(i for i, row in enumerate(text) if "bob" in row or "side" in row or "amy" in row)
        return text[1:last + 1]

    def test_dense_leaves_out_the_blank_rows(self):
        _, roomy, _ = draw()
        _, dense, _ = draw({"dense": True})
        self.assertTrue(any(not row.strip() for row in self.body(roomy)))
        self.assertFalse(any(not row.strip() for row in self.body(dense)))
        self.assertEqual(len(dense), len(roomy))

    def test_each_corner_marks_the_row_this_frame_is_on(self):
        edge = {"notch": "▎", "outline": "│", "square": " ", "soft": A.CAP_L}
        for corner, want in edge.items():
            with self.subTest(corner=corner):
                lines, text, _ = draw({"corner": corner})
                here = [i for i, row in enumerate(text) if "amy" in row][0]
                away = [i for i, row in enumerate(text) if "bob" in row][0]
                self.assertEqual(text[here][0], want)
                self.assertEqual(text[away][0], " ")
                self.assertEqual({len(row) for row in text}, {40})

    def test_a_band_colours_the_whole_row_and_a_notch_does_not(self):
        accent = A.mix(A.hx(A.LOOK["surface"]), A.hx(A.LOOK["accent"]), 0.16)
        band = "48;2;%d;%d;%d" % tuple(int(round(x)) for x in accent)
        for corner, banded in (("square", True), ("soft", True), ("notch", False), ("outline", False)):
            lines, text, _ = draw({"corner": corner})
            here = [i for i, row in enumerate(text) if "amy" in row][0]
            self.assertEqual(band in lines[here], banded, corner)

    def test_an_unknown_corner_is_the_notch(self):
        self.assertEqual(draw({"corner": "wavy"})[0], draw({"corner": "notch"})[0])

    def test_pills_wrap_a_count_and_never_an_age(self):
        _, text, _ = draw({"pills": True})
        space = [row for row in text if " main" in row][0]
        agent = [row for row in text if "amy" in row][0]
        self.assertIn(A.CAP_L, space)
        self.assertIn(A.CAP_R, space)
        self.assertNotIn(A.CAP_L, agent)
        self.assertEqual({len(row) for row in text}, {40})
        self.assertNotIn(A.CAP_L, "".join(draw({"pills": False})[1]))

    def test_a_colour_that_cannot_be_read_is_the_defaults(self):
        self.assertEqual(draw({"surface": "#zz", "text": 7})[0], draw()[0])
        self.assertNotEqual(draw({"surface": "#000000"})[0], draw()[0])


class Work(unittest.TestCase):
    """second: work draws the root ask a seat serves, that root's stage and
    whose turn, then the step in hand: one row each."""

    VIEW = {"sections": [{"kind": "agents", "group": "none", "row": ["name"], "second": "work"}]}

    def drawn(self, you="", **work):
        snap = {"servers": SNAP["servers"], "sessions": [{"server": "default", "name": "main"}],
                "realms": {"one": [{"name": "p", "seats": [seat("amy-84", "working", "%2", **work)]}]}}
        ui = {"titles": {work["ask"]: work["ask_title"]} if work.get("ask_title") else {}, "you": you}
        lines, hits = A.frame(snap, self.VIEW, None, FOCUS, (40, 12), now=1000.0, ui=ui)
        text = [A.plain(row).rstrip() for row in lines]
        return [t.strip("▎ ") for t in text if t.strip("▎ ")], lines, hits

    def test_the_shipped_work_view_is_there_and_uses_it(self):
        secs = TEMPLATE["agents_views"]["work"]["sections"]
        self.assertIn("work", [s.get("second") for s in secs])

    def test_a_step_under_a_root_draws_root_then_stage_and_turn_then_step(self):
        text, _, hits = self.drawn(ask="<s@h>", ask_title="Cut the feed", ask_root="<r@h>",
                                   ask_root_title="Seats start at home", ask_stage="design",
                                   ask_stage_whose="bob")
        at = text.index("Seats start at home")
        self.assertEqual(text[at:at + 3], ["Seats start at home", "design · bob", "└ Cut the feed"])
        self.assertEqual({hits[i] for i in hits if hits[i] and hits[i][0] == "ask"}, {("ask", "<s@h>")})

    def test_a_seat_holding_the_root_itself_draws_it_once(self):
        text, _, _ = self.drawn(ask="<r@h>", ask_title="Seats start at home", ask_root="<r@h>",
                                ask_root_title="Seats start at home", ask_stage="do", ask_stage_whose="")
        self.assertEqual(sum("Seats start at home" in t for t in text), 1)
        self.assertIn("do", text)

    def test_with_no_root_known_the_step_stands_alone(self):
        text, _, _ = self.drawn(ask="<s@h>", ask_title="Cut the feed", ask_root="", ask_root_title="",
                                ask_stage="", ask_stage_whose="")
        self.assertIn("Cut the feed", text)
        self.assertFalse([t for t in text if "└" in t or "·" in t])

    def test_a_seat_with_no_ask_draws_no_work_rows(self):
        text, _, _ = self.drawn()
        self.assertEqual(len(text), 1)
        self.assertIn("amy", text[0])

    def test_a_long_root_title_is_cut_to_one_row_never_wrapped(self):
        long = "The sidebar shows each seat's root ask, and its step under it"
        text, lines, _ = self.drawn(ask="<r@h>", ask_title=long, ask_root="<r@h>", ask_root_title=long,
                                    ask_stage="review", ask_stage_whose="zed")
        self.assertEqual(len([t for t in text if t.startswith("The sidebar")]), 1)
        self.assertTrue([t for t in text if t.startswith("The sidebar")][0].endswith("…"))
        self.assertEqual({len(A.plain(row)) for row in lines}, {40})

    def test_the_turn_is_lit_when_it_is_yours_and_only_then(self):
        def turn_colour(whose, you):
            _, lines, _ = self.drawn(you=you, ask="<r@h>", ask_title="T", ask_root="<r@h>",
                                     ask_root_title="T", ask_stage="define", ask_stage_whose=whose)
            row = next(r for r in lines if "define" in A.plain(r))
            return row.split(" · " + whose)[0].rsplit("\x1b[", 1)[1]
        self.assertNotEqual(turn_colour("zed", "zed"), turn_colour("bob", "zed"))
        self.assertEqual(turn_colour("zed", ""), turn_colour("bob", ""))   # no name set: nothing lit

    def test_your_name_comes_from_the_agents_you_setting(self):
        self.assertEqual(TEMPLATE["agents_you"], "")
        self.assertEqual(A.Bar(cfg={"agents_you": "zed"}).you, "zed")
        self.assertEqual(A.Bar(cfg={"agents_you": 7}).you, "")

    def test_root_and_stage_are_row_fields(self):
        view = {"sections": [{"kind": "agents", "group": "none", "row": ["name", "stage", "root"]}]}
        self.assertEqual(A.check(view), [])
        snap = {"servers": SNAP["servers"], "sessions": [{"server": "default", "name": "main"}],
                "realms": {"one": [{"name": "p", "seats": [seat(
                    "amy-84", "working", "%2", ask_root_title="Home", ask_stage="do")]}]}}
        lines, _ = A.frame(snap, view, None, FOCUS, (40, 6), now=1000.0)
        self.assertIn("amy  Home  do", "\n".join(A.plain(r) for r in lines))


class Keys(unittest.TestCase):
    def bar(self, cfg=None):
        ran = []
        bar = A.Bar(run=lambda argv: ran.append(list(argv)) or "", cfg=cfg)
        self.addCleanup(os.close, bar.wake_r)
        self.addCleanup(os.close, bar.wake_w)
        bar.snap, bar.focus = SNAP, FOCUS
        return bar, ran

    def kept(self, ran, n=1):
        """The `config set` calls so far; they are written off the draw loop."""
        end = time.time() + 5
        while time.time() < end and len(ran) < n:
            time.sleep(0.01)
        return [argv[1:] for argv in ran if argv[0].endswith("sessionview-config")]

    def template(self):
        return {k: v for k, v in TEMPLATE.items() if k.startswith("agents_")}

    def test_v_steps_through_the_views_round_to_the_first_and_keeps_each(self):
        bar, ran = self.bar(self.template())
        names = list(TEMPLATE["agents_views"])
        seen = []
        for _ in names:
            bar.take("v")
            seen.append(bar.view)
        self.assertEqual(seen, names[1:] + names[:1])
        self.assertEqual(self.kept(ran, len(names)), [["set", "agents_view", n] for n in seen])

    def test_the_view_shown_is_the_view_drawn(self):
        bar, _ = self.bar(self.template())
        self.assertIn("Spaces", "\n".join(A.plain(r) for r in bar.draw((40, 24))))
        bar.view = "dense"
        self.assertNotIn("Spaces", "\n".join(A.plain(r) for r in bar.draw((40, 24))))

    def test_a_digit_picks_a_look_by_its_place_and_one_past_the_end_does_nothing(self):
        bar, ran = self.bar(self.template())
        before = bar.draw((40, 24))
        bar.take("4")
        self.assertEqual(bar.look, list(TEMPLATE["agents_looks"])[3])
        self.assertNotEqual(bar.draw((40, 24)), before)
        bar.take("9")
        bar.take("0")
        self.assertEqual(bar.look, list(TEMPLATE["agents_looks"])[3])
        self.assertEqual(self.kept(ran), [["set", "agents_look", bar.look]])

    def test_d_c_and_r_change_the_drawing_and_keep_it(self):
        bar, ran = self.bar(self.template())
        bar.take("d")
        bar.take("c")
        bar.take("r")
        self.assertEqual((bar.dense, bar.corner, bar.pills), (True, A.CORNERS[1], True))
        self.assertEqual(sorted(self.kept(ran, 3)), sorted([["set", "agents_dense", "true"],
                                                            ["set", "agents_corners", A.CORNERS[1]],
                                                            ["set", "agents_pills", "true"]]))
        for _ in A.CORNERS[1:]:
            bar.take("c")
        self.assertEqual(bar.corner, A.CORNERS[0])

    def test_quick_presses_are_written_one_at_a_time_in_the_order_pressed(self):
        ran, busy, overlap = [], [0], [0]

        def run(argv):
            busy[0] += 1
            overlap[0] = max(overlap[0], busy[0])
            time.sleep(0.002 if len(ran) % 2 else 0.006)         # uneven, so unordered writers would swap
            ran.append(list(argv))
            busy[0] -= 1
            return ""
        bar = A.Bar(run=run, cfg=self.template())
        self.addCleanup(os.close, bar.wake_r)
        self.addCleanup(os.close, bar.wake_w)
        bar.take("d" * 12)
        end = time.time() + 5
        while time.time() < end and len(ran) < 12:
            time.sleep(0.01)
        self.assertEqual([argv[-1] for argv in ran], ["true", "false"] * 6)
        self.assertEqual(overlap[0], 1)

    def test_settings_that_name_nothing_known_fall_back(self):
        bar, _ = self.bar({"agents_view": "gone", "agents_look": "gone", "agents_corners": "wavy",
                           "agents_views": TEMPLATE["agents_views"], "agents_looks": []})
        self.assertEqual((bar.view, bar.look, bar.corner), ("inbox", "ink", "notch"))
        bare, _ = self.bar()
        self.assertEqual((bare.view, bare.look, bare.dense, bare.pills), ("inbox", "ink", False, False))
        self.assertIn("amy", "\n".join(A.plain(r) for r in bare.draw((40, 24))))

    def test_settings_come_from_config_dump_and_only_its_agents_keys(self):
        asked = []

        def run(argv):
            asked.append(argv)
            return json.dumps({"width": 34, "agents_view": "dense", "agents_dense": True})
        self.assertEqual(A.settings(run), {"agents_view": "dense", "agents_dense": True})
        self.assertEqual(asked[0][1:], ["dump"])
        self.assertEqual(A.settings(lambda argv: "not json"), {})
        self.assertEqual(A.settings(lambda argv: ""), {})


if __name__ == "__main__":
    unittest.main()
