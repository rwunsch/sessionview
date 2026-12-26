"""sessionview agents: a frame at any width draws, never raises.

A sidebar can be dragged, or squeezed by its window, down to a column or
two. The frame is drawn on every tick, so one width it cannot draw is a
sidebar that crashes and crashes again on restart: textwrap raised
"invalid width -5" from an ask wrapped at W - 6 in a sidebar one column
wide. Every section and option here draws at widths 0 to 40.
"""
import unittest

from tests.test_agents_frame import A, seat, snap

TITLE = "Sidebar crashes when narrow: textwrap width in the agent row, and more words"


def every_option():
    """A snapshot, a recipe and a ui that reach every width sum in frame()."""
    data = snap([seat("bob-a2", "blocked", "%1", reason="Needs permission: Bash", ask="<a@x>"),
                 seat("amy-84", "working", "%2", reason="Running the suite", ask="<a@x>",
                      ask_root="<r@x>", ask_root_title="The outcome it serves",
                      ask_stage="review", ask_stage_whose="pat"),
                 seat("cleo-61", "done", "%3", ask="<a@x>"),
                 seat("zed-18", "idle", "%4")])
    row = ["name", "ask", "root", "stage", "space", "ctx"]
    recipe = {"sections": [{"kind": "realm"}]
              + [{"kind": "agents", "title": "Agents", "row": row, "second": second,
                  "meter": "ctx", "roomy": True, "group": group}
                 for second, group in (("ask", "stage"), ("work", "space"), ("doing", "none"))]
              + [{"kind": "spaces", "title": "Spaces"}, {"kind": "census"}, {"kind": "find"},
                 {"kind": "bogus"}]}
    ui = {"titles": {"<a@x>": TITLE}, "note": "a note above the foot", "eggs": (2, 1),
          "eggs_failed": True, "menu": True, "you": "pat",
          "ctx": {("default", "%1"): 91, ("default", "%2"): 64, ("default", "%3"): 12},
          "finder": {"query": "sessionview", "pick": 1,
                     "rows": [{"name": "sessionview", "store": "sessionkit-store"},
                              {"name": "sessionkit", "store": "sessionkit-store"}]}}
    return data, recipe, ui


class AnyWidth(unittest.TestCase):
    def test_every_option_draws_at_every_width_from_0_to_40(self):
        data, recipe, ui = every_option()
        for w in range(0, 41):
            for h in (1, 4, 40):
                with self.subTest(width=w, height=h):
                    lines, _ = A.frame(data, recipe, ui=ui, size=(w, h), now=1125.0,
                                       focus=("default", "main", "%2"))
                    self.assertEqual(len(lines), h)

    def test_the_default_sidebar_one_column_wide_draws_with_an_ask(self):
        # The crash as reported: the default recipe, an ask, a sidebar one column wide.
        data = snap([seat("zed-18", "working", "%5", ask="<ask@x>")])
        for w in range(1, 8):
            with self.subTest(width=w):
                lines, _ = A.frame(data, size=(w, 20), now=1125.0, ui={"titles": {"<ask@x>": TITLE}})
                self.assertEqual(len(lines), 20)

    def test_a_narrow_ask_still_wraps_to_two_rows_that_end_cut(self):
        data = snap([seat("zed-18", "working", "%5", ask="<ask@x>")])
        lines, hits = A.frame(data, size=(9, 30), now=1125.0, ui={"titles": {"<ask@x>": TITLE}})
        text = [A.plain(l) for l in lines]
        asks = [y for y, k in sorted(hits.items()) if k == ("ask", "<ask@x>")]
        self.assertEqual(len(asks), 2, text)
        self.assertTrue(text[asks[1]].rstrip().endswith("…"), text[asks[1]])

    def test_the_ctx_meter_never_runs_past_its_room(self):
        data = snap([seat("zed-18", "working", "%5")])
        recipe = {"sections": [{"kind": "agents", "row": ["name"], "meter": "ctx"}]}
        for pct in (0, 50, 100, 140):
            with self.subTest(pct=pct):
                lines, _ = A.frame(data, recipe, size=(38, 6), now=1125.0,
                                   ui={"ctx": {("default", "%5"): pct}})
                meter = [A.plain(l) for l in lines if "━" in A.plain(l)][0]
                self.assertEqual(A.cols(meter), 38, repr(meter))
                self.assertNotIn("…", meter)                # the bar fits: nothing was cut


if __name__ == "__main__":
    unittest.main()
