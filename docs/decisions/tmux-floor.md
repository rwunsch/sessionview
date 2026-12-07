# Decision: which tmux sessionview needs

Status: decided, and built in the same change. `sessionview install --check`
says PASS from tmux 3.4, WARN on 3.2 and 3.3 (naming what is lost), and
MISSING below 3.2. A change to the floor changes this note in the same
commit.

The floor was 3.7, and nothing in the code needed it: 3.7 was the tmux the
tool was built and measured on. On Linux that floor refused every long-term
release that ships a native package, so the floor was measured, feature by
feature, on tmux 3.2a and 3.8.

## 1. The floor: 3.4, with 3.2 and 3.3 degraded

- **3.4 or newer:** everything. PASS.
- **3.2 and 3.3:** sessionview runs; a few things do less (section 2). WARN,
  never a refusal, with the hint for a newer tmux.
- **Below 3.2:** MISSING. 3.2 is the first tmux with `display-popup` (the
  sidebar popup, the new-tab picker) and `%hidden` (the agent menu's
  variables), and neither has a fallback.

## 2. What each feature needs, measured

Measured on 2026-12-07 on private servers (`tmux -L sv-test-*`, started with
`-f /dev/null`): 3.2a is a distro package, 3.8 is conda-forge's. The 3.2a
and 3.8 columns are measured. "First version" is recalled from tmux's
release notes and NOT measured (only 3.2a and 3.8 were at hand): a 3.3
install is the one to check it on.

| feature | used by | 3.2a | 3.8 | first version | on 3.2 and 3.3 now |
|---|---|---|---|---|---|
| `display-popup`, `%hidden`, `new-session -e`, `-l 20%` sizes, `#{m/r:}`, `#{s///:}`, `#{&&:}`, `#{\|\|:}`, `set-hook -p`/`-w window-pane-changed` | the frame, the popups, the agent menu, the git console | works | works | 3.2 or older | works |
| `display-message -l` (literal) | `bin/tmux-send-agent` | refused: `unknown option -- l` | works | 3.4 | not used: every `#` is doubled instead, literal on every version |
| `#{!:X}` (not) | `tmux/agent-menu.conf` | expands to nothing, so the menu never opened | works | 3.3 | not used: spelled `#{?X,0,1}`, as tmux's own stock binding does |
| `list-keys` prints `{ }` blocks as braces | `lib/pane-menu.sh` reads its own wrapper back | prints them as quoted strings | braces | 3.4 | both spellings are read, so a second frame no longer wraps the binding again |
| `window-resized` hook | `bin/sessionview-session`, the git console's size | `invalid option` | works | 3.3 | the session's `client-resized` and `after-resize-window` hooks run the same check |
| `allow-passthrough` | `bin/sessionview-frame` | `invalid option` | works | 3.3 | not set (quietly): no terminal passthrough, so no images |
| `mouse_status_range`, `#[range=user\|...]` | the tab bar's sidebar (◧) and close (×) buttons | not in the binary | works | 3.4 | the two buttons do nothing; a click on a tab still selects it |
| `#{hook_client}` | the frame's `client-detached` cleanup | expands to nothing | the client's tty | 3.3 | the hook never matches; the frame's own exit trap still removes its session, the hook was the second guard |
| `pane_floating_flag` | the stock menu items copied into the agent menu | unknown, so empty | `0` | after 3.2, at or before 3.8 | harmless: an unknown variable is empty, and `#{?X,0,1}` of empty is 1, so the Split and Swap items show |

Also seen on 3.2a and not fixed, both tmux's own behaviour:

- After a right-click menu closes, the first left click does not reach the
  program in the pane.
- A command inside a `{ }` block of a menu item is not checked when the file
  is sourced, so a broken menu fails at the click, not at load.

## 3. Where a newer tmux comes from

Native tmux packages, as surveyed on Repology on 2026-12-07:

| 3.4 or newer, native | older, native |
|---|---|
| Ubuntu 24.04 and newer | Ubuntu 22.04: 3.2a |
| Debian 12 backports, Debian 13 | RHEL 9, AlmaLinux 9: 3.2a |
| Fedora 41 and newer | CentOS Stream 10: 3.3a |
| Arch | openSUSE Leap 15.6: 3.3a |
| openSUSE Tumbleweed | |
| Alpine 3.20 and newer | |

On the older releases the hint is `pixi global install tmux`: conda-forge's
tmux (3.8 when surveyed), installed per user, with no root and nothing
changed in the system's packages. macOS keeps `brew upgrade tmux`.

One cost, measured: pixi puts a launcher (a "trampoline") on PATH, not tmux
itself, and the launcher puts its environment's `bin` first on PATH for
tmux and so for every pane tmux starts. That `bin` holds ncurses' and
OpenSSL's tools besides tmux (`clear`, `tput`, `reset`, `tabs`, `tic`,
`openssl`), so inside sessionview those names run conda-forge's copies, not
the system's. It is a far smaller set than a Homebrew prefix (section 4),
and it is why this repo's suite fails its remote-tab tests when run with
pixi's launcher first on PATH: the launcher puts the real tmux ahead of the
suite's own tmux stand-in inside the panes. With the env's tmux itself
first on PATH (`~/.pixi/envs/tmux/bin/tmux`), those tests pass.

## 4. Why not the alternatives

- **Keep 3.7:** it refused every native package above except the newest, for
  no feature sessionview uses.
- **Refuse below 3.4:** 3.2 and 3.3 lose two buttons, image passthrough and
  one of two cleanup guards. That is a WARN, not a reason to stop.
- **Homebrew as the requirement on Linux:** heavy (its own prefix and its
  own glibc), and a Homebrew prefix early on PATH changes which shared
  libraries other tools load: on a Linux development machine it broke
  PortAudio loading for an unrelated audio tool. pixi installs one tool
  without putting a second userland in front of the system's.
- **Build tmux from source:** works, but needs a compiler and libevent and
  ncurses headers, which is more to ask than one `pixi` command.

## 5. The tests that hold it

- `tests/test_send_agent_title.py`: a title or error with `#{...}` is shown
  literally (on 3.2a and 3.8).
- `tests/test_agent_menu.py`: the condition matrix, evaluated by tmux, and
  the right-click opening the menu.
- `tests/test_pane_menu.py`: a second call changes nothing, in either
  `list-keys` spelling.
- `tests/test_git_console.py`: the console keeps its row through a resize,
  with the window hook or the session fallback, whichever this tmux has.
