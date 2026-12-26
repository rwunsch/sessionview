# lib/console.sh - the console pane's size rule, in ONE place. Sourced by
# bin/sessionview-session, which builds a console, and by
# bin/sessionview-console, which rehooks the consoles already open. Bash.
#
# A console is a shell pane under a tab's own (the git tab's, under lazygit).
# Two hooks on THAT window size it. Leaving the console folds it to one row.
#   window-pane-changed (a click, a select): focusing the console GROWS it to
#     the target only when it is shorter, so a click never makes it smaller.
#     A console dragged taller keeps its height.
#   window-resized, while it has focus: it is SET to the target. Grow-only
#     here would ratchet: tmux hands a growing window's rows to the panes, so
#     a console at 20 in a 30-row window had 35 at 60 rows, and kept them when
#     the window shrank again (measured, tmux 3.8).
#
# The target is the `console_height` setting: N lines (2-200) or N% of the
# window (10-90). The default is 20 lines. After a command has run, the console's own fit to that
# command (lib/console.bash) takes the target's place.

CONSOLE_HEIGHT_DEFAULT=20

# console_target VALUE [SOURCE] - set CON_ROWS (the target in rows, as a tmux
# format) and CON_Y (resize-pane -y's argument). An empty VALUE is the
# default. A bad one says so on stderr, naming SOURCE (the file it came
# from), and the default is used: the console still works.
console_target() {
  local v="$1" src="${2:-}" n
  [ -n "$v" ] || v="$CONSOLE_HEIGHT_DEFAULT"
  if [[ "$v" =~ ^[0-9]{1,3}$ ]] && (( 10#$v >= 2 && 10#$v <= 200 )); then
    n=$((10#$v)); CON_ROWS="$n"; CON_Y="$n"
  elif [[ "$v" =~ ^([0-9]{1,2})%$ ]] && (( 10#${BASH_REMATCH[1]} >= 10 && 10#${BASH_REMATCH[1]} <= 90 )); then
    n=$((10#${BASH_REMATCH[1]}))
    CON_ROWS="#{e|/:#{e|*:#{window_height},$n},100}"; CON_Y="$n%"
  else
    printf 'sessionview: console_height %s%s is not N lines (2-200) or N%% (10-90); using %s\n' \
      "$v" "${src:+ (from $src)}" "$CONSOLE_HEIGHT_DEFAULT" >&2
    CON_ROWS="$CONSOLE_HEIGHT_DEFAULT"; CON_Y="$CONSOLE_HEIGHT_DEFAULT"
  fi
}

# console_target_from_config [--store DIR] [--project DIR] - console_target,
# from the cascade (sessionview-config get console_height --where).
console_target_from_config() {
  local line v src
  line="$("$SESSIONVIEW_ROOT/bin/sessionview-config" get console_height --where "$@" 2>/dev/null)"
  v="${line%%$'\t'*}"; src=""
  [[ "$line" == *$'\t'* ]] && src="${line#*$'\t'}"
  console_target "$v" "$src"
}

# console_hook PANE [focus|resize] - the command a window hook runs: focus
# (window-pane-changed) grows only, resize (window-resized) sets the size.
# The size is the console's last fit (@sv_fit, set by lib/console.bash after
# each command) or, before any, the target. A format can't be resize-pane's
# -y, so run-shell expands it and runs tmux (by its full path: run-shell's
# PATH is the server's) on the same server ($TMUX is set in run-shell).
# The outer if-shell is "is the console still in this window?", so a closed
# console makes the hook do nothing rather than error. rehook knows a console
# hook by that first clause, so keep it as it is.
console_hook() {
  local p="$1" size grow tm
  tm="$(type -P tmux)"; tm="${tm:-tmux}"   # type -P: the binary, not a tmux() wrapper
  size="#{?#{@sv_fit},#{@sv_fit},$CON_ROWS}"
  grow="run-shell -t $p '$tm resize-pane -t $p -y $size'"
  [ "${2:-focus}" = resize ] || grow="if-shell -F -t $p '#{e|<:#{pane_height},$size}' { $grow }"
  printf '%s' "if-shell -F '#{P:#{?#{==:#{pane_id},$p},1,}}' { if-shell -F '#{==:#{pane_id},$p}' { $grow } { resize-pane -t $p -y 1 } }"
}

# console_shell - the command a console pane runs, on stdout: bash --rcfile
# lib/console.bash when the server's default-shell is bash 4.4 or newer (PS0
# needs it), else nothing (a plain pane: no fit). Call it with tmux aimed at
# the right server.
console_shell() {
  local sh v
  sh="$(tmux show-options -gv default-shell 2>/dev/null)"
  [ "$(basename "$sh" 2>/dev/null)" = bash ] || return 0
  v="$("$sh" -c 'echo $(( BASH_VERSINFO[0] * 100 + BASH_VERSINFO[1] ))' 2>/dev/null)"
  [[ "$v" =~ ^[0-9]+$ ]] && (( v >= 404 )) || return 0
  printf 'exec %q --rcfile %q -i' "$sh" "$SESSIONVIEW_ROOT/lib/console.bash"
}
