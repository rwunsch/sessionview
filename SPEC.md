# sessionview — specification

**sessionview is a controller and view for the `session` tools, drawn
beside tmux.** One sidebar lists the projects (tmux sessions) and the
seats (agents) on this machine and on named remote hosts. A click goes
there; a right-click gives a menu built from what is installed. The tab
bar shows which windows hold an agent. Nothing in sessionview is a
source of truth: every fact comes from `session list`, tmux, git and
`tm`, and every action is a `session`, `tmux`, `tm`, mail or plugin
command.

This spec describes sessionview 0.2.0. Where this spec and the code
disagree, the code is the bug.

sessionview was called Herd before 0.2.0. Its state dir is
`~/.sessionkit/view/state`. On first run, an older state dir
(`~/.local/state/herd`, renamed once to `~/.local/state/sessionview`)
has its state files hard-linked into it and is left in place. Its look
and its plugin contract are borrowed from herdr, a different tool.

## 1. Surfaces

- **The sessionview window** — `sessionview [SESSION]` in any terminal:
  a private outer tmux (the "frame", one session per terminal) holds two
  panes. Left = the sidebar under a supervisor (`q` reloads, `Q` quits,
  a crash holds the error on screen and waits, SIGHUP = clean reload).
  The supervisor reads the `sidebar` setting each time round: `classic`
  (the default, and any other value) runs `tmux-sidebar`, the view in
  section 2; `agents` runs `sessionview agents`, section 2's last part;
  right = a tmux client attached to SESSION on its own
  server (`--sock`). The seam between them is a faint line; dragging it
  sets the sidebar's width, which is kept (`width`, and `fit` back to
  `fixed`). The frame dies with its terminal. A named SESSION must already
  exist on that server (else usage, exit 2; `sessionview session NAME`
  makes one). With no SESSION, outside tmux, the frame lands in a session
  the server already has, by one rule (`lib/landing.sh`): the session
  holding the live default seat's pane (`session agent default`, its row
  in `session list --json` on this server), else the most recently
  attached, else the newest. It makes `main` only when the server has no
  session at all. The frame needs a terminal (stdin and stdout a tty). Run
  inside tmux it takes over the caller's OWN client (`detach-client -E`)
  and no other: the caller's tty must be its pane's, and exactly one client
  must be on a session holding that pane's window (a session group or a
  linked window counts every such session; `lib/client.sh`); otherwise it
  refuses, exit 2, and touches nothing. The popup and
  `sessionview-sidebar-toggle` resolve "this client" by the same rule,
  never by "most recently active".
- **The sidebar** — one process, the view below, refreshed every
  `refresh` seconds (default 2). Also runs as a tmux popup (`prefix H` →
  `display-popup -E ... --popup`): the same view, and a jump closes it.
- **The tab bar** — tmux `status-format[0]` at the top of sessionview
  sessions (`tmux/frame.conf`, session-scoped, applied on attach and on
  every jump), or globally (`tmux/tabs-top.conf`). herdr's Mocha
  palette.
- **Helpers** — `sessionview session NAME` (a project session with its
  configured tabs), `sessionview-newtab` (the tab bar's `+`).

## 2. The view

```text
 sessionview.dev                  <- the brand
 ✉ mail                           <- the user's own mail (user_mail_*)
 default ⋯                        <- the taskmaster STORE; name = its store
                                     view, ⋯ = Switch store
 ◐ webapp  feature/login  2🥚     <- PROJECTS: one tmux session each. glyph =
 ○ docs                              rollup of its seats; branch ONLY when off
 ● api                               the repo's default branch; 🥚 = ready
 build-host                          tags waiting. Then each REMOTE host,
   ● deploy                          dim, with its sessions.
 +                                <- new: open a SESSION (picker)
 agents           all · grouped   <- the seats heading: two toggles
 ◐ webapp-a1    opus4.1       41% <- SEATS: glyph, name; model, idle
 ● api-b2       opus4.1  52m  12%    minutes (idle seats only) and
 ● @build-host worker-3              context at the right; "@host "
                                     in front of a remote seat. A name
                                     too long for the row is cut with
                                     "…"; the right side stays
   +3 more                        <- when they do not fit
```

Every row is a format string in config (`project_format`,
`agent_format`, `store_format`, ...), so the columns above are the
defaults, not fixed. Rules:

- The branch shows only when the repo is **not** on its default branch.
  Default = `origin/HEAD`, else PROJECT.md `contributing:` when it names
  a real ref, else `master` if it exists, else `main`, else `master`.
  Cached 10 min per repo.
- **The ready badge** (`{ready}` in `project_format`): the number of
  open eggs on the project's repo, one per branch, as `git egg tags
  --local --open` lists them (the sidebar never names a tag prefix), then
  `ready_glyph` (an egg by default); `?` when it cannot tell (no
  default branch to measure against, or a `git egg` that fails). A git
  with no `git egg` at all shows no badge, as when nothing is ready:
  missing is told by git's own command list (`git --list-cmds`), so an
  egg git finds as a builtin, in its exec-path, on PATH or as an alias
  counts as installed. The count
  runs off the render loop and appears a refresh later. Every 30 s it is
  re-checked, not re-run: `git egg` runs again only when a tag or the
  commit it measures against has moved (a `?`, and a missing `git egg`,
  are always re-run). A click on it opens the project's `ready_window` tab (default
  `git`, lazygit). The project's repo is the one `sessionview-session
  --print` names on the viewed server and store, remembered per store: a
  store switch never counts another store's same-named repo.
- The selected row is **bold and brighter** (`selected_fg`,
  `selected_bold`); the tell is the text, not a background band.
- **Grouped** (`group_by`) groups seats contiguously, in project-list
  order; grouped by session, remote seats group as `host:session`.
- **all | store | project** (the heading's left toggle; a click cycles
  them, and the word names the scope):
  - all = every seat;
  - store = the seats whose pane is in one of the current store's
    projects, or in the store's own session. Outside a store (no store
    owns the viewed server, or the selected project is not one of its
    projects) it shows every seat for now;
  - project = the seats whose pane is in the selected project.
  A pinned seat (`pinned_agents`) shows under every scope; `hide` still
  applies first, so a hidden seat stays hidden. The sidebar starts in
  all.
- The selected project row carries its menu as `⋯` at the right.
- **Overflow**: the seats block starts at half height only when that
  fits; otherwise it creeps up under the projects; if it still cannot
  fit, the last row is `+N more`, never a silent cut.
- **A seat's word** (`seat_word`), the ONE test the glyph, the sort, the
  rollups and the idle minutes ask: `waiting` / `blocked` from `status`
  first (`state` reads them as idle); else `state` (`busy`; `idle` and
  `idle with children` are idle); else, from a feed with no `state`,
  `status` with `shell` read as idle. Claude Code writes `shell` for a
  seat at its prompt whenever a background shell lives, so most idle
  seats say `shell`. A word with no glyph draws `?` and sorts last.
  The **hand**, the `hand` key of each `session list --json` row (`up`,
  `finished`, `settled`, `parked` or null), replaces `idle` only: a seat
  whose word would be idle takes the hand's word, and any other value
  (null, missing, anything else) leaves it idle. A prompt (blocked,
  waiting) and busy win over any hand. Glyphs: `▲` peach up, `✓` teal
  finished, `◆` blue settled, `◇` peach parked. Up sorts with blocked and
  waiting, parked with idle, finished and settled after idle. `hide: idle`
  also hides finished, settled and parked, never up.
- **Sort** (`sort`, default rank then idle time): blocked, waiting and
  up < busy < idle and parked < finished and settled.
- **Idle minutes** (`{idle_m}`, left of the context): only an idle seat
  shows a time, its whole minutes (`52m`). Idle is the seat's word
  `idle`, `up`, `parked`, `finished` or `settled` (above); the
  orange and red apply to idle, up and parked, while finished and settled
  stay dim at any age. `idle_s`
  is the time in the current state, so a seat busy for an hour shows
  nothing.
  Dim grey; orange and bold from `agent_idle_orange` (45); red and bold
  from `agent_idle_red` (60); blinking from `agent_idle_blink`, off (0) by
  default. The cell is always four columns, blank or not, so the context
  stays right-aligned row under row.
- **Glyphs**: `■` red blocked/waiting, `◐` yellow busy, `●` green idle.
  The same glyph appears in the tab bar for a window that
  holds a seat (rollup), via the window options `@sessionview_glyph` /
  `@sessionview_glyph_fg`, written by the sidebar on change and cleared
  on exit (`tab_glyphs`).
- Width is a wish, put back on the pane every render: `fit: fixed` (the
  default) is `width` columns; `fit: auto` fits the widest row, clamped
  to `width_min` and `width_max`. A drag on the seam becomes the new
  `width`. Only a drag counts: before a client is attached the pane is
  changed by the frame itself (its split, its resize), and that is never
  remembered. A terminal resize, of the height or the width, is never a
  drag either: the sidebar puts the wish back, and it is the only writer
  of its width (the frame sets no resize hook). It reads its width from
  tmux, not from its terminal size, which can lag a resize. The frame's
  window is born at the size of the terminal that opens it, so attaching
  changes no width, and the frame hands the sidebar the widths it set up,
  so a drag made before the sidebar's first redraw is a drag too.
- esc backs out of any view.

**The agents sidebar** (`sidebar: agents`, or `sessionview agents` in any
pane) is a second view of the same machine, drawn from `sessionview panes
--follow --full` alone: it asks tmux nothing to draw, and draws again
only on a feed line, on input and once a second.

```text
 kin ▾                            <- the REALM shown; click for the others
 Needs you                        <- agents by what they need, in this
 ▲ amy                       2m      order: Needs you (blocked), Working,
   Needs permission: Bash            Waiting (stopped, holds an ask), Free
 Working                             (stopped, holds none)
 ● bob                      now   <- name, time in this state
   Port the sidebar               <- the ask it holds (its `ask_title`)
 Spaces                           <- the realm's tmux sessions
▎ M  main                   ●2    <- gold bar = where this frame is
 3 agents ▲1 ●2                   <- a count by state
```

- One realm at a time: the realm of the server this frame's client is on,
  until a pick from the title's list holds another.
- A click on an agent or a space moves THIS frame's client (the tty in
  `$SESSIONVIEW_PIN`) and no other: `switch-client -c TTY` on one server,
  `detach-client -t TTY -E` to replace it across two. With no pin a click
  moves nothing and a note says so. A click on an ask goes to the agent
  that holds it. A click on an agent also makes its window the current
  one of its session, which every client on that session sees: tmux
  keeps one current window a session. When the frame's right pane has died, a click makes it
  again and pins it.
- The finder (`/`, or a click on the foot's "Find a project") opens a
  project by name. Its list is every store's projects: `tm store list`
  for the stores and `tm project list --store PATH` for each, asked when
  the finder first opens and again after 60 s. Typing narrows it (the names
  that hold the text, and only when none does, those that hold its
  letters in order; the shown realm's projects first), the arrows move, Enter or a click
  picks, esc or a click outside closes. A project with a session is
  shown at once; one with none is made first, by `sessionview-session
  NAME --socket SOCK --store PATH`, as the classic picker makes it.
  A server that carries no realm label is not in the feed, so a project
  opened there shows on the right while the sidebar keeps the realm it
  had.
- WHAT is shown is a view, a list of sections in `agents_views`; HOW it
  is drawn is the sidebar and a look in `agents_looks`. `v` steps the
  view and `1`-`9` pick a look; `d` (dense rows), `c` (how this frame's
  own row is marked) and `r` (counts in a rounded chip) change the
  drawing. Each key writes its `agents_*` setting to the user's file, so
  it holds over a reload.
- Where this frame's client is comes from the feed's `clients`, pushed
  when it moves. Only while the feed does not hold the client (it is on
  a server with no realm label) does the sidebar ask tmux, `list-clients`
  on the server it was last on and on the default one, each 1.5 s.
- `q` reloads (exit 0), `Q` quits (exit 3), as the classic sidebar.
- It has no menus, mail row, remote hosts or store picker; those are the
  classic sidebar's.

## 3. Actions

- Click a project → `switch-client -c <sessionview client> -t SESSION`,
  after giving the session the sessionview look. Click a seat → the
  same on whichever store's tmux server it lives, then `select-window` /
  `select-pane`.
- Click a remote row → a local session named after the host, with one
  window per remote session running `ssh -t host tmux attach` (the
  seat's window and pane are selected first); raised if it already
  exists. The attach names the tmux server the session lives on there
  (`tmux -L SERVER`) when that is not the host's default one, and a tab
  is found again by the server and session its own attach names. The
  tab's pane carries the pane option
  `@sessionview_remote_host` = the host, so the agent pane menu knows
  the pane is an ssh attach and not the agent.
- Click the store name → that store's own session and its store view
  (`store_windows` tabs). `⋯` (or `s`) → Switch store, a menu over the
  sidebar.
- A click on a remote seat whose pane is in no session on its host (a
  stale pane id, a pane on a server the poll did not list) is refused
  with a note in the sidebar, as every refused action is; no tab opens
  and no ssh runs.
- A remote tab whose session has ended is flagged on the next clean
  poll: renamed `NAME (ended)`, with the ended session in the window
  option `@sessionview_remote_ended`. Remote hosts run
  `detach-on-destroy off`, so that tab now shows another live session
  under a name that is gone. It is flagged, not closed: the user may be
  typing in it, and a flag can be undone. A tab is judged by the session
  its own attach names, not by its name; a window that is not a remote
  attach, and any failed or empty poll, change nothing.
- **new** (`+`) → the picker: taskmaster projects plus the git repos
  under `project_dirs`, most recently opened first (`picker_order`;
  recency from `recent.tsv` or the store project's mtime, or its
  `tasks/` directory's, whichever is newest); typing
  filters, up/down move, enter opens the highlighted row or the typed
  name; open sessions are marked and a click on one just jumps. The
  same picker opens a new tab and starts an agent.
  - Each project row carries its ready badge on the right, counted as
    the project row's is, in the project's own repo. The counts run in
    threads (four at a time) when the picker opens and land a refresh
    later; a repo found is kept for the process, a count for 30 s.
  - `^g` shows only the projects with eggs, or whose count is `?`; a
    project still being counted stays out, and the hint line says how
    many are left. `^g` again shows them all.
  - Space marks the highlighted project and moves down; `^a` marks
    every row the filter shows, and again unmarks them. Marks survive a
    filter change. With marks, enter opens every marked project: the
    first as a single pick does, the view landing there; the rest in a
    thread, three at a time, while `opening N/M` shows above the
    projects. One that fails is named in a note. In a popup they all
    open before the jump. The new-tab and agent pickers have no marks:
    space is typed there.
- **sessionview session NAME [--repo DIR] [--plain] [--print]** builds
  the session from the `windows` list in config. Shipped tabs: `project`
  (the store project dir, the editor on PROJECT.md), `tasks`, `messages`
  (the project's mail, read-only, in neomutt; only when its mailbox
  exists), `repo` (a shell), `git` (lazygit, with a shell pane under it),
  `editor` (the README), and `shell` (the fallback when nothing else
  applies). An entry's `when` decides whether it applies to a project;
  some are picker-only. Every tab is a shell with the tool typed in.
  Repo resolves in the store the project was opened from. When `tm
  project get NAME`, asked from that store, gives a git url, the repo is
  the clone whose `origin` matches it (ssh://, https:// and `host:path`
  forms match, with or without `.git`), looked for at `~/Code/<url with :
  as />` minus `.git`, then by the url's last part and by NAME in
  `~/Code/*/*` and under `project_dirs`. No clone matches: the repo at
  that first path (it is named by the store's url, whatever its origin
  says), else no repo, never a same-named repo from another store. With
  no url (no taskmaster, or no such project), a `~/Code/*/*/NAME` glob,
  else a repo found under `project_dirs`, else none. `--plain` / `SESSIONVIEW_PROFILE=0` = one
  shell.
- **sessionview show FILE** moves the frame's client to where FILE
  belongs. Where: a Neovim that already has FILE open, else the project
  whose PROJECT.md `git_url` is the repo's raw `origin` (its store's
  server, the project's session, the window named `editor`, the Neovim in
  it; with two, the one with the file, else pane 0). A file in no repo
  belongs to main on the default server, where no window is ruled yet.
  Which client: the main pane (`@sessionview_main_pane`) of the frame
  whose terminal was used most recently, never another. What it sends,
  only where the place differs: the target's `select-window`, another
  pane's zoom undone (`resize-pane -Z`), `select-pane`; then the client:
  another server is `detach-client -E` re-attached there, another
  session is `switch-client`; then the sessionview look; then `nvim
  --server SOCK --remote FILE`, which is `:drop`. A missing session or
  `editor` window is made first by `sessionview session` (on the
  project's `--socket` and `--store`) and named first in the result. The
  moved client shows `shown: FILE · asked by NAME` for 2 s. Every ask
  and send is bounded; a dead socket is skipped. Read-only:
  `--current`, `--target FILE`, `--dry-run`. `--porcelain` is one
  tab-separated line for a shell caller: result, server, session, window
  id, pane id, the Neovim's socket. Exit 0 shown or already
  there, 1 a step failed, 2 usage, 3 not ours (no frame, or no window
  ruled for FILE): nothing moved, and a caller falls back to its own way.
  Known limit: `select-window` and `select-pane` act on the SESSION, so
  another client attached to the target session (another terminal, a
  tablet) sees the same window change; only grouped sessions avoid it.
  No frame on screen (every frame detached) is "not ours" too: moving a
  client nobody sees changes no screen.
- **sessionview panes** prints every agent pane's state as one JSON
  line, from each tmux server that carries a realm label (`tmux set -s
  @realm NAME`) and from no other: helper, probe and scratch servers
  get no client. `-L SERVER`
  names a server to read, labelled or not. The frame's own server is
  left out unless `-L` names it: it loads the same tmux config, so it
  can inherit a label. An unlabelled server is
  asked again (one `show -s`) every 30 s, so a label set later is
  heard. The line: `{REALM: [{name: PROJECT, asks, seats: [SEAT]}]}`,
  a SEAT being `{name, state, age, since, focus, reason, host, parent,
  pane, server, session, ask, kit, ctx}`. `ctx` is the seat's context
  use in percent, from `session list` (null with no reading); `--follow`
  asks again each 15 s and prints only when a value moved. A pane that
  reports a state with no
  session row (another user's seat, or one started by hand) is a seat
  too, named by its window, with `kit: false`; `session list` is asked
  again for it each 2 s for its first minute, then each 30 s. `state` is
  the pane's OSC 7501 state (tmux 3.9's
  `pane_program_state`, set by the program itself), else its
  `@agent_state` (a 3.8 server), else `idle`; `reason` is
  `pane_program_message`; `ask` is the pane's `@ask` and `ask_title` its
  `@ask_title`, the claimed ask's title ("" when unset; stale until the
  next claim); `ask_root` is the top ask that step serves (equal to
  `ask` when the pane holds a top ask), `ask_root_title` its title,
  `ask_stage` how far it is (claim, define, design, do, review, close;
  closed for a root that is closed)
  and `ask_stage_whose` whose turn: from one `atom asks --root` over
  every ask the panes hold, asked again each 15 s and when a pane's ask
  changes, each "" with no ask, with no atomnote, or when atom fails; `since` is when `state` last changed (first seen, for a
  pane already in it). REALM is the server's `@realm` (`tmux set -s @realm NAME`), else its socket
  name. Seats come from `session list --json`, joined on server and pane
  (by pid ancestry when its pane is null); a pane with no seat is left
  out, and `--flat` prints every pane instead. `--full` wraps the
  snapshot as `{realms: SNAPSHOT, servers: [{name, label}], sessions:
  [{server, name, realm, seats, panes}]}`: `label` is the server's raw
  `@realm` ("" when unset), and every session shows, a seatless one
  with `seats: 0`. It also carries `clients: [{tty, server, session,
  pane}]`: real clients only (no control-mode one), `pane` the active
  pane of the client's session's current window. `--follow` runs one
  control-mode client per server, with one subscription whose format
  loops `#{S:#{W:#{P:...}}}` (a `%*` subscription sees only the attached
  session) and a second that pushes the clients, and prints the whole
  snapshot again each time it changes, never on a clock tick and never
  for `age` alone. It runs `session
  list` again only when a pane comes, goes or starts another program, or
  a pane with a state has no seat yet. The servers are the sockets in
  the user's tmux directory and in the realm folder (`/Users/Shared/tmux`,
  one socket a realm, owned by the realm's user; `SESSIONVIEW_REALM_DIR`
  moves it), found by stat every 5 s, or those `-L` names and `-S`
  paths. A server reached both ways (a symlink) counts once, by its
  name; one outside the tmux directory is named by its path in
  `server`, for `tmux -S`. A socket that refuses a connect (its server gone) is never
  handed to tmux, which would start a server there; it is asked again by
  a connect each rescan, with no fork. A client whose session closes is
  attached again after 1 s,
  then 2, 4 and on up to 60 s while it fails. Known effect: the control
  client counts as an attached client of its session, and an untargeted
  tmux command run from outside tmux may pick it, so a caller that moves
  a client names it (`-c TTY`). Trust runs both ways: the feed attaches
  a control-mode client to every realm server it reads, including one
  another user owns that has granted `server-access -aw` to the reader;
  that owner's `detach-client -E CMD` against it was probed and ran
  nothing, though not exhaustively.
- **Tab bar**: click selects; drag reorders (`MouseDrag1Status
  swap-window -d -t=`); `+` opens the new-tab picker; a dim `×` closes
  the tab. The `×` is on by default; `@sessionview_tab_close 0` turns
  it off.
- **Right-click** → the menu of §5. Menus, prompts and confirms draw
  **inside the sidebar** (a tmux menu would appear in the other pane).
- **The agent pane menu** is a different thing: right-click or Option +
  right-click in one of your OWN panes (not the sidebar) that holds an
  agent, and tmux's pane menu gains Speak / Continue / Read Clipboard /
  Park / Succeed → that agent, each a subject-only mail
  (`bin/tmux-send-agent`, via sessionmail's `message send`). An agent's
  pane is one whose title is `<glyph> <address>`. Both keys
  (`MouseDown3Pane`, `M-MouseDown3Pane`) are bound from ONE menu in
  `tmux/agent-menu.conf`. The plain right-click tests for an agent's
  pane BEFORE the program's mouse mode (`mouse_any_flag`): on an agent's
  pane it opens the menu even when the program uses the mouse, as Claude
  Code does; on any other pane such a program still gets the click, and
  a mode other than copy/view still gets it too. Option + right-click is
  always the menu. The bindings are global to the server, so it is
  **opt-in** (`pane_menu`, default false): turning it on replaces both
  your own right-click bindings. The frame loads it at every launch when
  it is on, and binds `M-MouseDown3Pane` on its own server too: on the
  pane that runs your tmux the click goes through (`send-keys -M`) to
  your tmux and its agent menu; any other frame pane keeps that server's
  binding (tmux's stock menu). Without the frame, one `source-file -q`
  line in `~/.tmux.conf`. Its Kill is tmux's `kill-pane`, except on a
  remote tab (a pane marked `@sessionview_remote_host`): there it kills
  nothing and says on the bar that the agent runs on that host, because
  `kill-pane` would kill only the local ssh client.

## 4. Contract with the tools it calls

What sessionview runs, and what each tool must keep true. Besides these
it runs `ps` (to place a seat by its pid, and to read its voice and tm
flags), `pbcopy` (Copy name), and the commands config names: each
tab's `command`, `user_mail_command`, `agent_command`.

- **`session list --json [--no-recap] [--no-context]`** — the seats.
  `--no-recap` / `--no-context` are passed unless a format displays the
  recap or the context. Fields used: `name short session_id pid agent
  status state repo project cwd tmux_socket tmux_pane runtime_s idle_s
  context_pct context_used context_peak context_model` (+ `recap` when
  a format asks). `status` ∈ busy | idle | shell | waiting | blocked;
  `state` ∈ busy | idle with children | idle, absent from an older
  session tools.
  `tmux_socket` names the tmux server (`-L`) and `tmux_pane` the seat's
  pane on it, or null. Pane ids repeat across servers, so a local seat
  without `tmux_socket` is placed by its pid's ancestry on the viewed
  server; only a seat with no pid (or no `ps`) falls back to the pane id
  it reports. A remote seat is placed by its `tmux_socket` and its pane
  id on its own host; one that names no server (no `tmux_socket`, or
  one that is not a string) is read on that host's default server.
- **`session start --list-agents`** — the agents the picker offers.
  Starting one runs `agent_command` (default `session start
  --tmux-target {project} --no-switch {agent}`).
- **Remotes** — for each host in `remotes`, one ssh call per
  `remote_refresh` (default 5 s): `session list --json` plus tmux
  `list-panes` / `list-sessions` of the host's default server and of
  each server its seats name, with `BatchMode`. A server first named in
  a poll is asked in a second call at once, and in the one call from
  then on. A server name that is not plain (letters, digits, `.`, `_`,
  `-`) is never sent, and its seats have no session. The sidebar keeps
  no control socket of its own. With `remote_connect = "ride"` (the
  default) it asks `ssh -O check HOST` and uses only a control master
  you already hold, otherwise it shows `not connected · ssh HOST`;
  `auto` connects by itself. A remote attach runs with
  `TERM=xterm-256color` (a host without the local terminal's terminfo
  refuses tmux otherwise).
- **Mail** — every mail action runs `bin/sessionview-send ADDRESS ...`,
  which is sessionmail's `message send ADDRESS ...` sent as you
  (`bin/sessionview-from` resolves the name, from `$SESSIONVIEW_FROM`
  and `mail_from` down to `$USER`). ADDRESS is the seat's **session id**
  where it has one (the exact seat). sessionview never writes a maildir.
  The `messages` tab finds a mailbox with `message path` and opens it
  read-only in `neomutt -R`; its folder list comes from notmuch when
  notmuch is installed and indexes the `Type` and `Project` headers.
- **`tm`** — `tm store list -f json`, `tm project list -f json --store
  S`, `tm store boot NAME` (to open a store whose server is down), `tm
  project get NAME` (the repo url); the taskmaster plugin adds `tm kick`.
- **git** — `git -C REPO` `rev-parse`, `symbolic-ref` and `status` (the
  branch, the git status), and `git egg tags --local --open --json` (the
  ready badge; when it fails, `git --list-cmds=builtins,main,others,alias`
  tells a missing `git egg` from a failing one), re-run only when `show-ref --tags`, `config --get
  init.defaultBranch` and `for-each-ref` on origin/HEAD and the default
  heads say a tag or the measured commit moved. Read only.
- **tmux** — the substrate: every view and jump is a tmux command.

## 5. Plugins — `plugins/NAME/plugin.toml` (from herdr's contract)

A plugin is a directory `plugins/NAME/` with a `plugin.toml` manifest
(`SESSIONVIEW_PLUGINS=` names another plugin dir). A bad manifest is
reported on stderr and skipped.

- `requires = ["tm", "~/path"]` — a bare word must be on PATH, a path
  must exist; otherwise the plugin contributes **nothing** (hidden, not
  greyed).
- `[[actions]]`: `id title key contexts` (`agent` | `project` |
  `store`), optional `when` (a context field that must be truthy,
  `!field` negates, a list means all; false → **greyed**: it exists, it
  does not apply), and **one** `command = [argv]`: no shell ever sees
  the text. `{agent.name}`-style placeholders are filled from the row;
  a missing field greys the item. Optional: `prompt = "label"` (typed
  text → `{input}` and a subject-safe `{input_subject}`), `confirm =
  "text"` (y/n first), `body = "text"` (written to a 0600 file, its
  path is `{body}`). `"./name"` runs a script in the plugin dir;
  multi-step work ships a script.
- Env for the command: `SESSIONVIEW_CONTEXT_JSON`,
  `SESSIONVIEW_PLUGIN_ID`, `SESSIONVIEW_PLUGIN_ROOT`,
  `SESSIONVIEW_ACTION_ID`; cwd = the plugin dir. A non-zero exit shows
  its first stderr line in the note box.
- Contexts:
  - `agent.*` = name short session_id address pane window status agent
    repo cwd pid context_pct voice tm host rsession
  - `project.*` = name path repo branch branch_raw default git ready
    tm_dir socket super super_seat super_sid super_pane engineer_seat
    engineer_sid
  - `store.*` = name socket
- The shipped plugins: **session** owns the agent verbs (Message,
  Continue, Settle, Stand down, Succeed) and starting an agent;
  **voicemode** adds Speak; **taskmaster** keeps project things (Tasks,
  Kick, Message super, Speak super) and Kick on the store row. The
  builtins (Rename, New tab, Config, Settings, Close, Copy name, Jump
  to, Keys) use the same shape.
- Remote seats: mail and speak items are greyed (there is no
  cross-host address form yet); Jump to opens the ssh tab.

## 6. Config — `config.json`, JSON everywhere

`bin/sessionview-config` owns one cascade; a later layer wins:

1. `config/config.json`: the template, with every key and every default,
   explicit.
2. `~/.sessionkit/view/settings/view.json`: yours, made from the template
   on first read. If it is absent and an older install's file is present
   (see Upgrading in docs/configuration.md), nothing is made or read:
   `sessionview config` exits 3 and names both paths and the move. If both
   are present, the new one is used and a warning names the old one, which
   a walk-up under the home dir would read as an untrusted layer.
3. `STORE/.sessionview`.
4. `.sessionview`, walked up from the project root.

A store's or a project's `.sessionview` may reorder tabs and add plain
ones, but never sets a `command`: commands come only from the template
and your home file. An older home file is a copy of the template of its
day, so its `messages` tabs may name the messages tool by its old name,
which is not on PATH: the cascade reads those exact shipped commands as
`sessionview messages ...` and leaves the file as it is. Keys are
described in `config/README.md`. One TAB
in a format = "right-align the rest". Rows and layout live in config,
and so do two colours (`selected_fg`, `popup_bg`) and the idle
thresholds (`agent_idle_orange`, `agent_idle_blink`, `agent_idle_red`,
in minutes); the rest do not yet (the glyph palette is in the sidebar,
the tab bar's in the tmux confs).
`get KEY --where` names the file that decided. `sidebar` (`classic` or
`agents`) picks which sidebar the frame runs; the `agents_*` keys shape
the agents one and the other row and layout keys the classic one.

## 7. Known limits

- A remote seat has no cross-host mail address yet, so Message and
  Speak are greyed for `@host` rows.
- Kill on a remote tab refuses rather than killing the agent on its
  host: the tab knows the host and remote session, not which tmux
  server there holds the agent, so a kill from here could hit the
  wrong pane.
- Two tmux servers on one remote host that each hold a session of the
  same name show as two rows and two tabs of that name; nothing on the
  row says which server.
- A remote seat's voice and tm are read from local `ps` argv; over ssh
  they are unknown, so Speak is greyed. `session list --json` could
  carry them.
- Hover is impossible in a tmux status line, so the tab `×` is either
  always shown or off.
- `switch-client` moves the whole client: a sidebar pane inside the
  session would be left behind. That is why the sidebar runs in the
  frame or as a popup.
- The sidebar tells a drag from a terminal resize by whether the
  frame's window width changed since its last redraw. A drag and a width
  resize of the terminal between two redraws read as a resize, and the
  drag is put back: drag again.
