"""bin/tmux-sidebar: a seat's hand is drawn apart (seat_word, GLYPH, RANK,
{idle_m}, seat_hidden).

`session list --json` gives each row a `hand`: up, finished, settled,
parked or null. A seat whose word would be idle takes the hand's word; a
prompt (blocked, waiting) and busy win over any hand. Tests feed rows with
that key to the loaded sidebar module (the `pure()` harness), in a scratch HOME.
"""
import itertools
import json
import re
import unittest

from tests import support
from tests.test_idle_sidebar import pure

ANSI = re.compile(r"\x1b\[[0-9;]*m")
MISSING = "<missing>"

#: (status, state, hand, word)
TRUTH = [
    ("shell", "idle", "up", "up"),
    ("shell", "idle", "finished", "finished"),
    ("shell", "idle", "settled", "settled"),
    ("shell", "idle", "parked", "parked"),
    ("idle", None, "parked", "parked"),
    ("busy", "busy", "up", "busy"),
    ("waiting", "idle", "settled", "waiting"),
    ("blocked", "idle", "up", "blocked"),
    ("shell", "idle", "waiting", "idle"),
    ("shell", "idle", 7, "idle"),
    ("shell", "idle", None, "idle"),
    ("shell", "idle", MISSING, "idle"),
]


def seat(status, state, hand, **extra):
    a = dict(extra, status=status)
    if state is not None:
        a["state"] = state
    if hand != MISSING:
        a["hand"] = hand
    return a


class Hand(unittest.TestCase):

    def setUp(self):
        self._scratch = support.scratch_env()
        self.env, _ = self._scratch.__enter__()
        self.addCleanup(self._scratch.__exit__, None, None, None)

    def run_body(self, seats, body, **cfg):
        return pure(self.env, f'''
            m.CFG.update(json.loads({json.dumps(json.dumps(cfg))}))
            seats = json.loads({json.dumps(json.dumps(seats))})
            {body}
        ''')

    def test_truth_table(self):
        seats = [seat(s, st, h) for s, st, h, _ in TRUTH]
        got = self.run_body(seats, 'OUT["w"] = [m.seat_word(a) for a in seats]')
        for (s, st, h, want), word in zip(TRUTH, got["w"]):
            with self.subTest(status=s, state=st, hand=h):
                self.assertEqual(word, want)

    def test_glyphs_and_rows_differ(self):
        words = ["idle", "busy", "waiting", "up", "finished", "settled", "parked"]
        seats = [seat({"idle": "shell", "busy": "busy", "waiting": "waiting"}.get(w, "shell"),
                      "busy" if w == "busy" else "idle", w if w in
                      ("up", "finished", "settled", "parked") else None) for w in words]
        got = self.run_body(seats, '''
            OUT["g"] = [m.GLYPH[w] for w in json.loads(%r)]
            OUT["drawn"] = [m.agent_fields(a)["glyph"] for a in seats]
            OUT["rows"] = [m.clip(m.lay(m.CFG["agent_format"].format_map(
                m.agent_fields(a)), m.WIDTH, keep_right=True), 12) for a in seats]
        ''' % json.dumps(words))
        self.assertEqual(got["g"], got["drawn"])
        for key in ("g", "rows"):
            for (i, x), (j, y) in itertools.combinations(enumerate(got[key]), 2):
                with self.subTest(key=key, a=words[i], b=words[j]):
                    # waiting is red square; every word must draw its own
                    self.assertNotEqual(x, y)
        want = {"up": "▲", "finished": "✓", "settled": "◆", "parked": "◇"}
        for w, ch in want.items():
            self.assertEqual(ANSI.sub("", got["g"][words.index(w)]), ch)

    def test_rank(self):
        r = self.run_body([], 'OUT["r"] = m.RANK')["r"]
        self.assertLess(r["up"], r["busy"])
        self.assertLess(r["busy"], r["idle"])
        self.assertLess(r["busy"], r["parked"])
        self.assertEqual(r["parked"], r["idle"])
        self.assertLess(r["idle"], r["finished"])
        self.assertEqual(r["finished"], r["settled"])
        self.assertEqual(r["up"], r["waiting"])

    def test_idle_minutes(self):
        hands = ["idle", "up", "parked", "finished", "settled"]
        seats = [seat("shell", "idle", None if h == "idle" else h, idle_s=7200) for h in hands]
        got = self.run_body(seats, '''
            OUT["c"] = [m.agent_fields(a)["idle_m"] for a in seats]
            OUT["dim"], OUT["orange"], OUT["red"] = m.C_DIM, m.C_IDLE_ORANGE, m.C_IDLE_RED
        ''')
        for h, cell in zip(hands, got["c"]):
            with self.subTest(hand=h):
                self.assertEqual(ANSI.sub("", cell).strip(), "120m")
                if h in ("finished", "settled"):
                    self.assertTrue(cell.startswith(got["dim"]))
                    self.assertNotIn(got["red"], cell)
                    self.assertNotIn(got["orange"], cell)
                else:
                    self.assertTrue(cell.startswith(got["red"]))

    def test_idle_hides_done_hands_never_up(self):
        hands = ["up", "finished", "settled", "parked", None]
        seats = [seat("shell", "idle", h) for h in hands]
        got = self.run_body(seats, '''
            OUT["h"] = [m.seat_hidden(a, {"idle"}) for a in seats]
            OUT["n"] = [m.seat_hidden(a, set()) for a in seats]
        ''')
        self.assertEqual(got["h"], [False, True, True, True, True])
        self.assertEqual(got["n"], [False] * 5)


    def test_a_window_whose_seat_has_a_hand_writes_its_tab_glyph(self):
        # TAB_CH once named only busy, idle, blocked and waiting, so a
        # hand cleared the window's tab glyph
        hands = ["up", "finished", "settled", "parked"]
        seats = [seat("shell", "idle", h) for h in hands]
        got = self.run_body(seats, '''
            OUT["w"] = []
            for a in seats:
                calls = []
                m.subprocess.run = lambda argv, *k, **kw: calls.append(list(argv))
                m.sh = lambda *k, **kw: ""
                m.WRITE_TABS = True
                m.CFG["tab_glyphs"] = True
                m._TABS.clear()
                st = m.rollup([m.seat_word(a)])
                m.tab_glyphs({"proj:1": [st]}, [("", "proj", "", "", "", "", "1")])
                OUT["w"].append([st, [c[-1] for c in calls],
                                 m.TAB_CH.get(st), m.TAB_FG.get(st),
                                 m.GLYPH.get(st) == m.fg(m.TAB_FG.get(st, "#000000")) + str(m.TAB_CH.get(st)) + m.NOFG])
        ''')
        for h, (st, values, ch, fg, same) in zip(hands, got["w"]):
            with self.subTest(hand=h):
                self.assertEqual(st, h)
                self.assertIsNotNone(ch)
                self.assertIn(ch, values)
                self.assertIn(fg, values)
                self.assertTrue(same)             # the tab draws the row's glyph, in its colour


if __name__ == "__main__":
    unittest.main()
