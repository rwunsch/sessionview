"""Remote seats on a named tmux server: polled, placed and attached there.

A remote host may run more than one tmux server: its default one, and one
per store. Its `session list` names each seat's server (`tmux_socket`), and
pane ids repeat across the servers of one host. The poll once asked only
the default server, so a seat on any other server had no session and a
click on it could only refuse; with a default server running too, its pane
id was read on the wrong server. Pinned here:

- the poll asks every server the seats name, and a seat's session is read
  on its own server, by server and pane;
- a click on a seat or a session attaches on that server, and a tab is
  found again by the server and session its own attach names;
- an ended session's tab is judged on its own server only;
- a server name that is not plain is never written into a remote command.

The private servers and the shims are tests/test_remote_tabs.py's.
"""
import os
import unittest

from tests import support
from tests.test_frame_hijack import wait_for
from tests.test_remote_tabs import HOST, RemoteTabs


def seat(name, pane, server=None):
    s = {"name": name, "tmux_pane": pane, "status": "idle"}
    if server is not None:
        s["tmux_socket"] = server
    return s


class NamedServerPoll(RemoteTabs):
    SERVERS = ("store",)

    @support.needs_host
    def test_a_seat_on_a_named_server_gets_its_session(self):
        """The host runs no default server at all: every seat is on `store`."""
        self.remote("work", server="store")
        pane = self.pane("work", "store")
        self.seats(seat("crew", pane, "store"))
        out = self.sidebar("poll", HOST)
        self.assertTrue(out["ok"])
        self.assertEqual(out["seats"], [["crew", "store", pane, "work"]])
        self.assertEqual(out["sessions"], [["store", "work", "1", "0"]])

    @support.needs_host
    def test_a_pane_id_on_two_servers_is_two_panes(self):
        self.remote("alpha")
        self.remote("beta", server="store")
        pa, pb = self.pane("alpha"), self.pane("beta", "store")
        self.assertEqual(pa, pb, "the two servers' first panes should share an id")
        self.seats(seat("one", pa, "default"), seat("two", pb, "store"), seat("old", pa))
        out = self.sidebar("poll", HOST)
        # `old` names no server (an older session list): the default one
        self.assertEqual(out["seats"], [["one", "default", pa, "alpha"], ["two", "store", pb, "beta"],
                                        ["old", "default", pa, "alpha"]])
        self.assertEqual(sorted(out["sessions"]), [["default", "alpha", "1", "0"], ["store", "beta", "1", "0"]])

    @support.needs_host
    def test_a_new_server_is_asked_in_the_same_refresh_then_once_each(self):
        self.remote("alpha")
        self.remote("work", server="store")
        self.seats(seat("crew", self.pane("work", "store"), "store"))
        out = self.sidebar("poll", HOST, "2")
        self.assertEqual(out["seats"][0][3], "work")
        calls = self.ssh_calls()
        # the first call knows no server but the default; it is asked again
        # at once with the server its seats name, and after that once a poll
        self.assertEqual(len(calls), 3, calls)
        self.assertNotIn("-L store", calls[0])
        self.assertIn("tmux -L store list-panes", calls[1])
        self.assertIn("tmux -L store list-sessions", calls[2])

    def test_a_server_name_that_is_not_plain_is_never_sent(self):
        self.remote("alpha")
        mark = os.path.join(self.tmpdir, "RAN")
        for name in (f"x; touch {mark}", f"$(touch {mark})", "-V", "a b"):
            self.seats(seat("crew", "%0", name))
            out = self.sidebar("poll", HOST)
            self.assertEqual(out["seats"], [["crew", name, "%0", ""]])
            self.assertFalse(os.path.exists(mark), f"a server name ran as a command: {name!r}")
        # a value that is not a string names no server: the default one
        for name in (5, True, ["a"]):
            self.seats(seat("crew", "%0", name))
            out = self.sidebar("poll", HOST)
            self.assertTrue(out["ok"], name)
            self.assertEqual(out["seats"][0][:3], ["crew", "default", "%0"], name)
        for call in self.ssh_calls():
            self.assertNotIn("touch", call)
            self.assertNotIn("-L", call)


class NamedServerAttach(RemoteTabs):
    SERVERS = ("store",)

    @support.needs_host
    def test_a_click_attaches_on_the_seats_server(self):
        self.remote("alpha")
        self.remote("work", server="store")
        pane = self.pane("work", "store")
        self.seats(seat("crew", pane, "store"))
        out = self.sidebar("seatclick", HOST, "crew")
        self.assertIsNone(out["prompt"])
        self.assertTrue(wait_for(lambda: self.clients("store") == ["work"]), self.clients("store"))
        self.assertEqual(self.clients(), [], "the click attached on the default server")
        self.assertEqual(self.windows(), [("work", "")])
        attach = self.ssh_calls()[-1]
        self.assertIn(f"tmux -L store select-pane -t {pane}; exec tmux -L store attach -t =work", attach)

    @support.needs_host
    def test_a_second_click_raises_the_tab_it_opened(self):
        self.remote("work", server="store")
        self.seats(seat("crew", self.pane("work", "store"), "store"))
        self.sidebar("seatclick", HOST, "crew")
        self.assertTrue(wait_for(lambda: self.clients("store") == ["work"]), self.clients("store"))
        self.sidebar("seatclick", HOST, "crew")
        self.sidebar("attach", HOST, "work", "store")
        self.assertEqual(self.windows(), [("work", "")])
        self.assertEqual(self.clients("store"), ["work"])

    @support.needs_host
    def test_one_name_on_two_servers_is_two_tabs(self):
        self.remote("main")
        self.remote("main", server="store")
        self.sidebar("attach", HOST, "main")
        self.assertTrue(wait_for(lambda: self.clients() == ["main"]), self.clients())
        self.sidebar("attach", HOST, "main", "store")
        self.assertTrue(wait_for(lambda: self.clients("store") == ["main"]), self.clients("store"))
        self.assertEqual(self.windows(), [("main", ""), ("main", "")])
        self.sidebar("attach", HOST, "main")
        self.sidebar("attach", HOST, "main", "store")
        self.assertEqual(len(self.windows()), 2, self.windows())
        self.assertEqual((self.clients(), self.clients("store")), (["main"], ["main"]))

    def test_the_refusal_names_the_server_with_the_pane(self):
        self.remote("alpha")
        out = self.sidebar("click", HOST, "", "%9", "store")
        self.assertEqual(out["prompt"]["kind"], "note")
        self.assertIn("store:%9", out["prompt"]["label"])
        self.assertEqual(self.ssh_calls(), [])


@support.needs_host
class NamedServerEnded(RemoteTabs):
    SERVERS = ("store",)

    def test_an_ended_session_on_a_named_server_is_flagged(self):
        self.remote("one", "two", server="store")
        self.seats(seat("crew", self.pane("two", "store"), "store"))
        self.sidebar("attach", HOST, "one", "store")
        self.sidebar("attach", HOST, "two", "store")
        self.assertTrue(wait_for(lambda: self.clients("store") == ["one", "two"]), self.clients("store"))
        self.tmux(self.rserver("store"), "kill-session", "-t", "=one")
        self.assertTrue(wait_for(lambda: self.clients("store") == ["two", "two"]), self.clients("store"))
        self.sidebar("poll", HOST)
        self.assertEqual(self.windows(), [("one (ended)", "one"), ("two", "")])

    def test_a_tab_on_a_server_the_poll_did_not_list_is_left_alone(self):
        """No seat names `store` now, so the poll asks only the default
        server: it learns nothing about the tab on `store`, and its session
        being absent from the default server's list is no reason to flag it."""
        self.remote("alpha")
        self.remote("work", server="store")
        self.sidebar("attach", HOST, "alpha")
        self.sidebar("attach", HOST, "work", "store")
        self.assertTrue(wait_for(lambda: self.clients("store") == ["work"]), self.clients("store"))
        out = self.sidebar("poll", HOST)
        self.assertEqual(out["sessions"], [["default", "alpha", "1", "1"]])
        self.assertEqual(self.windows(), [("alpha", ""), ("work", "")])

    def test_a_flagged_tab_is_not_raised_for_a_session_that_came_back(self):
        """The flagged tab shows another session now: a session of the old
        name, started again, gets a tab of its own."""
        self.remote("one", "two", server="store")
        self.seats(seat("crew", self.pane("two", "store"), "store"))
        self.sidebar("attach", HOST, "one", "store")
        self.assertTrue(wait_for(lambda: self.clients("store") == ["one"]), self.clients("store"))
        self.tmux(self.rserver("store"), "kill-session", "-t", "=one")
        self.assertTrue(wait_for(lambda: self.clients("store") == ["two"]), self.clients("store"))
        self.sidebar("poll", HOST)
        self.tmux(self.rserver("store"), "new-session", "-d", "-s", "one", "-x", "80", "-y", "20")
        self.sidebar("attach", HOST, "one", "store")
        self.assertTrue(wait_for(lambda: self.clients("store") == ["one", "two"]), self.clients("store"))
        self.assertEqual(self.windows(), [("one (ended)", "one"), ("one", "")])

    def test_a_live_name_on_another_server_does_not_hide_an_ended_one(self):
        self.remote("main")
        self.remote("main", "other", server="store")
        self.seats(seat("crew", self.pane("other", "store"), "store"))
        self.sidebar("attach", HOST, "main", "store")
        self.assertTrue(wait_for(lambda: self.clients("store") == ["main"]), self.clients("store"))
        self.tmux(self.rserver("store"), "kill-session", "-t", "=main")
        self.assertTrue(wait_for(lambda: self.clients("store") == ["other"]), self.clients("store"))
        self.sidebar("poll", HOST)
        self.assertEqual(self.windows(), [("main (ended)", "main")])


if __name__ == "__main__":
    unittest.main()
