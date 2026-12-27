"""The sidebar's terminal: cbreak input, a wait with a timeout, resize wakeups.

One interface, two platforms:

    t = Terminal(); ready = t.wait(seconds); text = t.read(); t.close()

wait() returns "input", "resize" or None (timed out).
"""
import os
import sys
import time

WINDOWS = os.name == "nt"

if not WINDOWS:
    import select
    import signal
    import termios
    import tty

    class Terminal:
        def __init__(self):
            self.fd = sys.stdin.fileno()
            self.old = termios.tcgetattr(self.fd)
            tty.setcbreak(self.fd)
            self.rfd = None

        def watch(self):
            """Resize wakes wait(); SIGHUP is a clean reload."""
            # PEP 475 makes select() retry across a signal instead of
            # returning, so the wakeup fd is what actually breaks the wait.
            self.rfd, wfd = os.pipe()
            os.set_blocking(wfd, False)
            os.set_blocking(self.rfd, False)
            signal.set_wakeup_fd(wfd)
            signal.signal(signal.SIGWINCH, lambda *_: None)
            signal.signal(signal.SIGHUP, lambda *_: sys.exit(0))

        def wait(self, timeout):
            fds = [self.fd] if self.rfd is None else [self.fd, self.rfd]
            ready, _, _ = select.select(fds, [], [], timeout)
            if self.rfd is not None and self.rfd in ready:
                try:
                    os.read(self.rfd, 256)
                except BlockingIOError:
                    pass
                return "resize"
            return "input" if ready else None

        def read(self):
            return os.read(self.fd, 64).decode(errors="ignore")

        def close(self):
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self.old)

else:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.GetStdHandle.restype = wintypes.HANDLE
    _k32.GetStdHandle.argtypes = [wintypes.DWORD]
    _k32.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    _k32.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]

    class _Char(ctypes.Union):
        _fields_ = [("UnicodeChar", wintypes.WCHAR), ("AsciiChar", ctypes.c_char)]

    class _Key(ctypes.Structure):
        _fields_ = [("bKeyDown", wintypes.BOOL), ("wRepeatCount", wintypes.WORD),
                    ("wVirtualKeyCode", wintypes.WORD), ("wVirtualScanCode", wintypes.WORD),
                    ("uChar", _Char), ("dwControlKeyState", wintypes.DWORD)]

    class _Event(ctypes.Union):
        _fields_ = [("KeyEvent", _Key), ("_pad", ctypes.c_byte * 16)]

    class _Record(ctypes.Structure):
        _fields_ = [("EventType", wintypes.WORD), ("Event", _Event)]

    _k32.ReadConsoleInputW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Record),
                                       wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    _k32.GetNumberOfConsoleInputEvents.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]

    _STD_INPUT, _STD_OUTPUT = wintypes.DWORD(-10), wintypes.DWORD(-11)
    _PROCESSED_INPUT, _LINE_INPUT, _ECHO_INPUT = 0x1, 0x2, 0x4
    _QUICK_EDIT, _EXTENDED, _VT_INPUT = 0x40, 0x80, 0x200
    _PROCESSED_OUTPUT, _VT_OUTPUT = 0x1, 0x4
    _KEY_EVENT = 1
    _POLL = 0.2          # how often a resize is looked for

    class Terminal:
        def __init__(self):
            self.hin = _k32.GetStdHandle(_STD_INPUT)
            self.hout = _k32.GetStdHandle(_STD_OUTPUT)
            self.old_in, self.old_out = wintypes.DWORD(), wintypes.DWORD()
            if not _k32.GetConsoleMode(self.hin, ctypes.byref(self.old_in)):
                raise ctypes.WinError(ctypes.get_last_error())
            _k32.GetConsoleMode(self.hout, ctypes.byref(self.old_out))
            mode = self.old_in.value & ~(_LINE_INPUT | _ECHO_INPUT | _QUICK_EDIT)
            _k32.SetConsoleMode(self.hin, mode | _PROCESSED_INPUT | _EXTENDED | _VT_INPUT)
            _k32.SetConsoleMode(self.hout, self.old_out.value | _PROCESSED_OUTPUT | _VT_OUTPUT)
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            self.pending = []
            self.size = None

        def watch(self):
            self.size = self._size()

        def _size(self):
            try:
                return os.get_terminal_size()
            except OSError:
                return None

        def _drain(self):
            """Keep the characters of the key-down records, drop the rest.
            The handle is signalled by focus and buffer-size records too, and
            a blocking read on those would hang the redraw."""
            count, got = wintypes.DWORD(), wintypes.DWORD()
            records = (_Record * 64)()
            while _k32.GetNumberOfConsoleInputEvents(self.hin, ctypes.byref(count)) and count.value:
                if not _k32.ReadConsoleInputW(self.hin, records, 64, ctypes.byref(got)):
                    break
                for rec in records[:got.value]:
                    key = rec.Event.KeyEvent
                    if rec.EventType == _KEY_EVENT and key.bKeyDown and key.uChar.UnicodeChar != "\0":
                        self.pending.append(key.uChar.UnicodeChar * max(1, key.wRepeatCount))

        def wait(self, timeout):
            end = time.monotonic() + timeout
            while True:
                self._drain()
                if self.pending:
                    return "input"
                size = self._size()
                if self.size is not None and size != self.size:
                    self.size = size
                    return "resize"
                left = end - time.monotonic()
                if left <= 0:
                    return None
                _k32.WaitForSingleObject(self.hin, int(min(left, _POLL) * 1000) + 1)

        def read(self):
            text, self.pending = "".join(self.pending), []
            return text

        def close(self):
            _k32.SetConsoleMode(self.hin, self.old_in.value)
            _k32.SetConsoleMode(self.hout, self.old_out.value)
