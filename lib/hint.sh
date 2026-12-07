# lib/hint.sh - the install command for a missing tool, on THIS machine.
#
#   . "$SESSIONVIEW_ROOT/lib/hint.sh"
#   sv_install neomutt                    brew install neomutt | sudo apt install neomutt | ...
#   sv_install python@3.14 python3.11     a different package name off macOS
#
# macOS (or SESSIONVIEW_OS=Darwin): Homebrew. Elsewhere: apt, dnf or pacman,
# whichever is on PATH, else "install NAME with your package manager". The
# hints were all `brew install`, which a Linux user cannot run.
# POSIX sh, sourced by sh and bash tools alike; defines one function, prints nothing.
sv_install() {
  case "${SESSIONVIEW_OS:-$(uname -s 2>/dev/null)}" in
    Darwin) echo "brew install $1";;
    *)
      if command -v apt-get >/dev/null 2>&1; then echo "sudo apt install ${2:-$1}"
      elif command -v dnf >/dev/null 2>&1; then echo "sudo dnf install ${2:-$1}"
      elif command -v pacman >/dev/null 2>&1; then echo "sudo pacman -S ${2:-$1}"
      else echo "install ${2:-$1} with your package manager"
      fi;;
  esac
}
