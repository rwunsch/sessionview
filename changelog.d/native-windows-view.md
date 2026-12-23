### Added

- Native Windows (psmux + Git Bash): the sidebar runs. Its keyboard loop goes
  through a small terminal adapter (POSIX: termios, select and SIGWINCH as
  before; Windows: the console in VT input mode, msvcrt, a resize seen as a size
  change), and it starts sessionview's own scripts through Git Bash, which
  Windows needs for a script. `lib/psmux.sh` (Windows only) drops `-L default`
  and `-S PATH`, which psmux cannot use, and proves "this is the pane's process"
  by process ancestry where there is no tty name to compare. The frame itself is
  not there yet on psmux: its pane ids repeat per server.
