"""`sessionview clip`: one clipboard on macOS, Linux and WSL (bin/sessionview-clip).

The sidebar's Copy name and the agent menu's Read Clipboard prompt once named
pbcopy and pbpaste, which exist only on a Mac. The helper picks the first tool
that works: pbcopy, wl-copy (Wayland), xclip / xsel (X11), clip.exe (WSL),
then the tmux paste buffer. Every tool here is a stub on a PATH that holds
nothing else, so no real clipboard is read or written; the tmux fallback runs
on a private sv-test- server.
"""
import os
import shutil
import subprocess
import tempfile
import unittest

from tests import support

CLIP = os.path.join(support.BIN, "sessionview-clip")


class Stubs:
    """A PATH of stub tools that log their argv and stdin, plus sh's basics."""

    def __init__(self, d):
        self.dir = os.path.join(d, "bin")
        self.log = os.path.join(d, "log")
        os.mkdir(self.dir)
        for tool in ("sh", "sed", "cat", "tr"):
            os.symlink(shutil.which(tool), os.path.join(self.dir, tool))

    def add(self, *names):
        for n in names:
            p = os.path.join(self.dir, n)
            with open(p, "w") as f:
                f.write(f'#!/bin/sh\nprintf "%s %s|" "{n}" "$*" >> "{self.log}"\n'
                        f'cat >> "{self.log}" 2>/dev/null; echo >> "{self.log}"; printf "from-{n}"\n')
            os.chmod(p, 0o755)

    def run(self, *args, stdin="", **env):
        e = {"PATH": self.dir, **env}
        return subprocess.run(["/bin/sh", CLIP, *args], input=stdin, env=e,
                              capture_output=True, text=True, timeout=30)

    def calls(self):
        return open(self.log).read().splitlines() if os.path.exists(self.log) else []


class ClipTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="svclip-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.s = Stubs(self.tmp)

    def which(self, **env):
        r = self.s.run("which", **env)
        return r.stdout.strip() if r.returncode == 0 else None

    def test_no_tool_says_so_and_names_the_apt_packages(self):
        r = self.s.run("copy", stdin="x")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("no clipboard tool found", r.stderr)
        self.assertIn("apt install", r.stderr)

    def test_the_order_is_mac_wayland_x11_wsl(self):
        self.s.add("clip.exe", "powershell.exe")
        self.assertEqual(self.which(), "clip.exe")
        self.s.add("xclip")
        self.assertEqual(self.which(), "clip.exe", "xclip needs DISPLAY")
        self.assertEqual(self.which(DISPLAY=":0"), "xclip")
        self.s.add("wl-copy", "wl-paste")
        self.assertEqual(self.which(DISPLAY=":0"), "xclip", "wl-copy needs WAYLAND_DISPLAY")
        self.assertEqual(self.which(DISPLAY=":0", WAYLAND_DISPLAY="wayland-0"), "wl-copy")
        self.s.add("pbcopy", "pbpaste")
        self.assertEqual(self.which(DISPLAY=":0", WAYLAND_DISPLAY="wayland-0"), "pbcopy")

    def test_xsel_when_there_is_no_xclip(self):
        self.s.add("xsel")
        self.assertEqual(self.which(DISPLAY=":0"), "xsel")

    def test_copy_and_paste_run_each_tool_the_right_way(self):
        self.s.add("pbcopy", "pbpaste", "wl-copy", "wl-paste", "xclip", "xsel", "clip.exe", "powershell.exe")
        want = {
            "pbcopy": ("pbcopy |name", "pbpaste |"),
            "wl-copy": ("wl-copy |name", "wl-paste --no-newline|"),
            "xclip": ("xclip -selection clipboard -in|name", "xclip -selection clipboard -out|"),
            "xsel": ("xsel --clipboard --input|name", "xsel --clipboard --output|"),
            "clip.exe": ("clip.exe |name", "powershell.exe -NoProfile -NonInteractive -Command Get-Clipboard -Raw|"),
        }
        for tool, (copied, pasted) in want.items():
            with self.subTest(tool=tool):
                os.path.exists(self.s.log) and os.unlink(self.s.log)
                self.assertEqual(self.s.run("copy", stdin="name", SESSIONVIEW_CLIP=tool).returncode, 0)
                r = self.s.run("paste", SESSIONVIEW_CLIP=tool)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout, f"from-{pasted.split()[0]}")
                self.assertEqual(self.s.calls(), [copied, pasted])

    def test_asking_never_acts(self):
        self.s.add("pbcopy", "pbpaste")
        for a in ("--help", "-h"):
            r = self.s.run(a)
            self.assertEqual(r.returncode, 0)
            self.assertIn("sessionview clip copy", r.stdout)
        self.assertEqual(self.s.run("bogus").returncode, 2)
        self.assertEqual(self.s.run("copy", "extra").returncode, 2)
        self.assertEqual(self.s.calls(), [])

    def test_the_tmux_paste_buffer_is_the_last_resort(self):
        support.require_tmux()
        with support.private_tmux("clip") as t:
            self.assertEqual(t.tmux("new-session", "-d", "-s", "clip").returncode, 0)
            sock = t.tmux("display-message", "-p", "#{socket_path}").stdout.strip()
            os.symlink(shutil.which("tmux"), os.path.join(self.s.dir, "tmux"))   # tmux, and no desktop tool
            env = {**t.env(), "PATH": self.s.dir, "TMUX": f"{sock},1,0"}
            for k in ("DISPLAY", "WAYLAND_DISPLAY"):
                env.pop(k, None)
            r = subprocess.run(["/bin/sh", CLIP, "copy"], input="buffered", env=env,
                               capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("tmux paste buffer", r.stderr)
            r = subprocess.run(["/bin/sh", CLIP, "paste"], env={**env, "SESSIONVIEW_CLIP": "tmux"},
                               capture_output=True, text=True, timeout=30)
            self.assertEqual(r.stdout, "buffered")


class CallersTest(unittest.TestCase):
    def test_no_shipped_file_runs_pbcopy_or_pbpaste_itself(self):
        for rel in (("bin", "tmux-sidebar"), ("tmux", "agent-menu.conf")):
            text = open(os.path.join(support.REPO, *rel)).read()
            self.assertNotIn('["pbcopy"]', text, rel)
            self.assertNotIn("(pbpaste)", text, rel)

    def test_the_agent_prompt_names_the_helper(self):
        text = open(os.path.join(support.REPO, "tmux", "agent-menu.conf")).read()
        self.assertIn("please read the clipboard (run: sessionview clip paste) and act on it", text)


if __name__ == "__main__":
    unittest.main()
