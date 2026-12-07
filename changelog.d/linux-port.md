### Added

- `sessionview clip copy|paste|which`: one clipboard on macOS (pbcopy),
  Wayland (wl-copy), X11 (xclip, xsel), WSL (clip.exe and PowerShell's
  Get-Clipboard), with the tmux paste buffer as the last resort.
- `sessionview terminal` answers on Linux: wt (Windows Terminal, from WSL),
  kitty, wezterm, gnome-terminal or x-terminal-emulator, from the config, the
  terminal it runs in, one running, or one installed.

### Changed

- tmux 3.4 is the floor, not 3.7: `sessionview install --check` passes it,
  warns on 3.2 and 3.3 (naming what does less there) and refuses below 3.2.
  On a Linux release whose tmux is older, it suggests
  `pixi global install tmux`. See `docs/decisions/tmux-floor.md`.

- The sidebar's Copy name and the agent menu's Read Clipboard go through
  `sessionview clip`, not pbcopy and pbpaste, so they work off macOS.
- Install hints name the package manager of the machine they run on (apt,
  dnf or pacman off macOS) instead of always `brew install`.

### Fixed

- On tmux 3.2 and 3.3: the agent menu opens on a right-click (it used
  tmux's `!` operator, which 3.2 lacks); the agent menu's status lines show
  (they used `display-message -l`, which 3.2 refuses); a second frame no
  longer wraps the Option + right-click binding again; and the git console
  keeps its one row through a resize.
