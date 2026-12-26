# lib/console.bash - a console's bash startup: the user's own first, then the fit.
# A console pane runs `bash --rcfile` on this file when the panes' shell is
# bash 4.4 or newer (bin/sessionview-session, console()); any other shell gets
# a plain pane, with no fit.
#
# THE USER'S OWN STARTUP. A tmux pane runs a LOGIN shell, which reads
# /etc/profile (macOS path_helper orders PATH there), then the first of
# ~/.bash_profile, ~/.bash_login and ~/.profile. --rcfile makes an interactive
# NON-login shell, which reads none of them, so this reads them itself, in
# that order: the console gets the PATH, aliases and prompt any pane gets.
# One difference stays: `shopt -q login_shell` is false here, so a profile
# that tests it takes the other branch.
[ -r /etc/profile ] && . /etc/profile
for __sv_f in ~/.bash_profile ~/.bash_login ~/.profile; do
  if [ -r "$__sv_f" ]; then . "$__sv_f"; break; fi
done
unset __sv_f

# THE FIT. After each command the console sizes
# to THAT command: its prompt and command line, its output and the new prompt,
# growing or shrinking. It is capped at two-thirds of the window, or at
# console_height when that is taller. The size is kept in the pane option
# @sv_fit, and focusing the console snaps back to it after leaving folded it
# to one row (lib/console.sh).
#
# How: PS0 runs after a command is read and before it runs, and marks the
# line its output starts on (history_size + cursor_y, an absolute line
# number) in the pane option @sv_start. The prompt command reads the line it
# is on now. Neither prints anything, and both keep $? for the prompt.
# Not fitted: a full-screen program (vim, less) draws on the other screen and
# leaves only its command line; after `clear` the count starts again; past
# tmux's history-limit the count reads low; a wrapped command line counts as
# one row.
__sv_lines() {  # the rows a prompt string takes: 1 + its \n escapes and newlines
  local p="$1" n=1 nl=$'\n' esc='\n'
  local t="${p//"$esc"/}"; n=$(( n + (${#p} - ${#t}) / 2 ))
  t="${p//"$nl"/}"; n=$(( n + ${#p} - ${#t} ))
  echo "$n"
}
__sv_fit() {
  local rc=$? s n w fit cap want pl
  [ -n "${TMUX_PANE:-}" ] || return $rc
  s=$(command tmux show -pqv -t "$TMUX_PANE" @sv_start 2>/dev/null)
  [ -n "$s" ] || return $rc
  command tmux set -pu -t "$TMUX_PANE" @sv_start 2>/dev/null
  read -r n w < <(command tmux display -p -t "$TMUX_PANE" '#{e|+:#{history_size},#{cursor_y}} #{window_height}' 2>/dev/null)
  [[ "${n:-}" =~ ^[0-9]+$ && "${w:-}" =~ ^[0-9]+$ ]] || return $rc
  pl=$(__sv_lines "${PS1:-}")
  fit=$(( n - s + 2 + 2 * (pl - 1) ))     # old prompt + command line, output, new prompt
  (( fit < 2 )) && fit=2
  cap=$(( w * 2 / 3 ))
  want="${SESSIONVIEW_CONSOLE_HEIGHT:-}"
  if [[ "$want" =~ ^[0-9]+$ ]]; then want=$((10#$want))
  elif [[ "$want" =~ ^([0-9]+)%$ ]]; then want=$(( w * 10#${BASH_REMATCH[1]} / 100 ))
  else want=0; fi
  (( want > cap )) && cap=$want
  (( fit > cap )) && fit=$cap
  command tmux set -p -t "$TMUX_PANE" @sv_fit "$fit" 2>/dev/null
  command tmux resize-pane -t "$TMUX_PANE" -y "$fit" 2>/dev/null
  return $rc
}
PS0="${PS0:-}"'$(command tmux set -p -t "$TMUX_PANE" -F @sv_start "#{e|+:#{history_size},#{cursor_y}}" 2>/dev/null)'
if [[ "$(declare -p PROMPT_COMMAND 2>/dev/null)" == "declare -a"* ]]; then
  PROMPT_COMMAND=(__sv_fit "${PROMPT_COMMAND[@]}")
else
  PROMPT_COMMAND="__sv_fit${PROMPT_COMMAND:+;$PROMPT_COMMAND}"
fi
