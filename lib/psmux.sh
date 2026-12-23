# shellcheck shell=sh
# lib/psmux.sh - sourced right after SESSIONVIEW_ROOT is set.
# On native Windows tmux is psmux, which keeps one server per session and
# lists every pane on a plain call, while `-L default` names an empty
# namespace of its own. There this tmux() drops `-L default`, so the default
# server is the plain call; any other -L, and every POSIX host, is unchanged.
case "$(uname -s 2>/dev/null)" in
  MINGW*|MSYS*|CYGWIN*)
    tmux() {
      if [ "${1:-}" = -L ] && [ "${2:-}" = default ]; then shift 2; fi
      # $TMUX's socket path is only a name there: -S reaches no server, the plain call does
      if [ "${1:-}" = -S ]; then shift 2; fi
      command tmux "$@"
    }
    # sv_pane_holds PANE_PID: is the pane's process an ancestor of this shell? The
    # proof client.sh asks of a tty on POSIX (a ConPTY pane has no tty name to match).
    sv_pane_holds() {
      _svp_me="$(cat "/proc/$$/winpid" 2>/dev/null)" || return 1
      "${SESSIONVIEW_PYTHON:-python3}" -c '
import ctypes, sys
from ctypes import wintypes
class E(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("pid", wintypes.DWORD),
                ("heap", ctypes.c_size_t), ("mod", wintypes.DWORD), ("threads", wintypes.DWORD),
                ("ppid", wintypes.DWORD), ("prio", ctypes.c_long), ("flags", wintypes.DWORD),
                ("exe", ctypes.c_wchar * 260)]
k = ctypes.WinDLL("kernel32", use_last_error=True)
k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
h = k.CreateToolhelp32Snapshot(2, 0)
e = E(); e.dwSize = ctypes.sizeof(E); parent = {}
ok = k.Process32FirstW(h, ctypes.byref(e))
while ok:
    parent[e.pid] = e.ppid; ok = k.Process32NextW(h, ctypes.byref(e))
k.CloseHandle(h)
want, pid, seen = int(sys.argv[1]), int(sys.argv[2]), set()
while pid and pid not in seen:
    if pid == want: sys.exit(0)
    seen.add(pid); pid = parent.get(pid, 0)
sys.exit(1)' "$1" "$_svp_me"
    } ;;
esac
