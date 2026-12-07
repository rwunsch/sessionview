"""`sessionview terminal` on Linux and WSL (bin/sessionview-terminal).

The resolver once knew three macOS words (iterm, ghostty, terminal) and fell
back to Terminal.app everywhere. On Linux it now answers wt (Windows Terminal,
from WSL), kitty, wezterm, gnome-terminal or x-terminal-emulator: the config's
word first, then the terminal this runs in, then one running, then one
installed. SESSIONVIEW_OS stands in for `uname -s`, so both branches run on
any host. PATH holds only stubs and the few tools the resolver needs, so the
host's own terminals never decide an answer here.
"""
import json
import os
import shutil
import subprocess
import unittest

from tests import support

TERMINAL = os.path.join(support.BIN, "sessionview-terminal")
BASICS = ("sh", "sed", "dirname", "readlink", "uname", "cat", "env", "tr", "head", "mkdir")


class TerminalChoice(unittest.TestCase):
    def setUp(self):
        self.cm = support.scratch_env()
        self.env, self.home = self.cm.__enter__()
        self.addCleanup(self.cm.__exit__, None, None, None)
        self.bin = os.path.join(self.home, "stubbin")
        os.mkdir(self.bin)
        for t in BASICS:
            if shutil.which(t):
                os.symlink(shutil.which(t), os.path.join(self.bin, t))
        self.stub("pgrep", "exit 1")          # nothing is running unless a test says so
        for k in ("WT_SESSION", "KITTY_WINDOW_ID", "TERM_PROGRAM", "WSL_DISTRO_NAME", "TMUX"):
            self.env.pop(k, None)
        self.env["PATH"] = self.bin

    def stub(self, name, body="exit 0"):
        p = os.path.join(self.bin, name)
        with open(p, "w") as f:
            f.write(f"#!/bin/sh\n{body}\n")
        os.chmod(p, 0o755)

    def configure(self, word):
        d = os.path.join(self.home, ".sessionkit", "view", "settings")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "view.json"), "w") as f:
            json.dump({"terminal": word}, f)

    def ask(self, os_name="Linux", **env):
        r = subprocess.run([TERMINAL, "--why"], env={**self.env, "SESSIONVIEW_OS": os_name, **env},
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        word, why = (r.stdout.splitlines() + ["", ""])[:2]
        return word, why.strip()

    def test_nothing_found_falls_back_to_the_debian_name(self):
        word, why = self.ask()
        self.assertEqual(word, "x-terminal-emulator")
        self.assertIn("nothing found", why)

    def test_installed_order(self):
        self.stub("x-terminal-emulator")
        self.assertEqual(self.ask()[0], "x-terminal-emulator")
        self.stub("gnome-terminal")
        self.assertEqual(self.ask()[0], "gnome-terminal")
        self.stub("wezterm")
        self.assertEqual(self.ask()[0], "wezterm")
        self.stub("kitty")
        self.assertEqual(self.ask()[0], "kitty")
        self.stub("wt.exe")
        self.assertEqual(self.ask()[0], "kitty", "wt.exe is WSL's, so it needs WSL_DISTRO_NAME")
        self.assertEqual(self.ask(WSL_DISTRO_NAME="Ubuntu-22.04"), ("wt", "installed: Windows Terminal (WSL, nothing running)"))

    def test_the_terminal_it_runs_in_wins_over_installed(self):
        for t in ("wt.exe", "kitty", "wezterm"):
            self.stub(t)
        self.assertEqual(self.ask(TERM_PROGRAM="WezTerm")[0], "wezterm")
        self.assertEqual(self.ask(KITTY_WINDOW_ID="1", WSL_DISTRO_NAME="U")[0], "kitty")
        self.assertEqual(self.ask(WT_SESSION="abc", KITTY_WINDOW_ID="1")[0], "wt")

    def test_a_running_terminal_wins_over_installed(self):
        self.stub("kitty")
        self.stub("gnome-terminal")
        self.stub("pgrep", '[ "$2" = gnome-terminal-server ]')
        self.assertEqual(self.ask(), ("gnome-terminal", "running: gnome-terminal"))

    def test_config_word_first_and_a_macos_word_is_ignored_on_linux(self):
        self.stub("kitty")
        self.configure("wezterm")
        self.assertEqual(self.ask()[0], "wezterm")
        self.configure("iterm")
        word, why = self.ask()
        self.assertEqual(word, "kitty")
        self.assertIn("terminal=iterm is not a Linux terminal I know, ignored", why)

    def test_macos_is_unchanged(self):
        self.stub("kitty")
        self.configure("kitty")
        word, why = self.ask("Darwin")
        self.assertIn(word, ("iterm", "terminal"))
        self.assertIn("is not a terminal I know, ignored", why)
        self.configure("ghostty")
        self.assertEqual(self.ask("Darwin")[0], "ghostty")


if __name__ == "__main__":
    unittest.main()
