"""Windows cannot execute a shebang script: run the kit's scripts through
Git's bash. Importing this on any other platform changes nothing."""
import os
import shutil
import subprocess


def _git_bash():
    # never the bare name: on Windows `bash` can be WSL's, in System32
    git = shutil.which("git")
    d = os.path.dirname(git) if git else ""
    for _ in range(3):
        cand = os.path.join(d, "bin", "bash.exe")
        if d and os.path.isfile(cand):
            return cand
        d = os.path.dirname(d)
    return r"C:\Program Files\Git\bin\bash.exe"


def _is_script(path):
    try:
        with open(path, "rb") as f:
            return f.read(2) == b"#!"
    except OSError:
        return False


if os.name == "nt":
    BASH = _git_bash()
    _Popen = subprocess.Popen

    def _percent(args):
        """psmux reads `resize-pane -x N` as N percent of the window, not N
        columns. Convert; exact to about 1% of the window."""
        i = args.index("resize-pane")
        x, t = args.index("-x", i) + 1, args.index("-t", i) + 1
        ask = [*args[:i], "display-message", "-p", "-t", args[t], "#{window_width}"]
        with _Popen(ask, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as p:
            width = p.communicate()[0].strip()
        if width.isdigit() and int(width):
            args[x] = str(max(1, round(int(args[x]) * 100 / int(width))))
        return args

    class Popen(_Popen):
        def __init__(self, args, *a, **kw):
            # psmux: `-L default` is a namespace of its own, not the plain server
            if isinstance(args, (list, tuple)) and list(args[:3]) == ["tmux", "-L", "default"]:
                args = ["tmux", *args[3:]]
                # without -L tmux follows $TMUX, the server of the calling pane
                env = dict(kw.get("env") or os.environ)
                for k in ("TMUX", "TMUX_PANE", "PSMUX_SESSION"):
                    env.pop(k, None)
                kw["env"] = env
            if isinstance(args, (list, tuple)) and args and _is_script(args[0]):
                args = [BASH, str(args[0]).replace("\\", "/"), *args[1:]]
            if isinstance(args, (list, tuple)) and args and args[0] == "tmux" \
                    and "resize-pane" in args and "-x" in args:
                args = _percent(list(args))
            if kw.get("text") and not kw.get("encoding"):
                kw["encoding"], kw["errors"] = "utf-8", "replace"
            super().__init__(args, *a, **kw)

    subprocess.Popen = Popen
    os.environ.setdefault("HOME", os.path.expanduser("~"))
    os.environ.setdefault("PYTHONUTF8", "1")


def attach_command(tmux_bin, sock, session):
    """The right pane's shell line (no exec: psmux closes a pane whose shell
    replaces itself this way)."""
    import shlex
    server = "" if sock == "default" else " -L " + shlex.quote(sock)
    return ("unset TMUX PSMUX_SESSION; " + shlex.quote(tmux_bin.replace("\\", "/"))
            + server + " attach -t " + shlex.quote("=" + session) + "; exit $?")


def clients(sock):
    server = [] if sock == "default" else ["-L", sock]
    env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE", "PSMUX_SESSION")}
    r = subprocess.run(["tmux", *server, "list-clients", "-F", "#{client_tty}"],
                       capture_output=True, text=True, env=env)
    return set(r.stdout.split())


def new_client(sock, before, timeout=10.0):
    """psmux names a client by its pid, not by its pane's tty, so the pane's
    client is the one that was not there before the pane was made."""
    import time
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        new = clients(sock) - before
        if new:
            return sorted(new)[0]
        time.sleep(0.25)
    return ""
