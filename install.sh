#!/bin/sh
# ==============================================================================
#  gdiff installer (Linux and macOS)
#
#  Usage:
#    curl -fsSL https://raw.githubusercontent.com/0Crazy-0/gdiff/main/install.sh | sh
#
#  Installs gdiff-cli from PyPI as an isolated tool, using the first of these
#  that is available:
#    1. uv
#    2. pipx
#    3. uv, installed on the fly with Astral's official installer
#
#  Re-running this script updates gdiff. Your rule file
#  (~/.config/gdiff/rule.txt) is never touched.
#
#  Windows: use windows-setup.ps1 instead.
# ==============================================================================

set -u

PACKAGE='gdiff-cli'
UV_INSTALLER_URL='https://astral.sh/uv/install.sh'
WINDOWS_INSTALLER_URL='https://raw.githubusercontent.com/0Crazy-0/gdiff/main/windows-setup.ps1'

# PATH as the user's shell sees it (we may extend ours while installing uv)
ORIGINAL_PATH="$PATH"

abort() {
  printf 'Error: %s\n' "$1" >&2
  shift
  if [ $# -gt 0 ]; then
    printf '%s\n' "$@" >&2
  fi
  exit 1
}

ohai() {
  printf '==> %s\n' "$1"
}

warn() {
  printf 'Warning: %s\n' "$1" >&2
}

has() {
  cmd=$1
  command -v "$cmd" > /dev/null 2>&1
}

download() {
  url=$1
  if has curl; then
    curl -fsSL "$url"
  elif has wget; then
    wget -qO- "$url"
  else
    abort "neither curl nor wget is installed." \
          "Install one of them and re-run this script."
  fi
}

detect_platform() {
  case "$(uname -s | tr '[:upper:]' '[:lower:]')" in
    mingw*|msys*|cygwin*) printf 'win32' ;;
    *) printf 'unix' ;;
  esac
}

# Warn if a package-manager install is detected, so the user does not end up
# with two installations shadowing each other.
check_existing_install() {
  if has apt-get && dpkg -s gdiff > /dev/null 2>&1; then
    abort "gdiff is already installed via APT." \
          "If you prefer to use this installer, remove it first:  sudo apt remove gdiff"
  elif has dnf && dnf list installed gdiff > /dev/null 2>&1; then
    abort "gdiff is already installed via DNF." \
          "If you prefer to use this installer, remove it first:  sudo dnf remove gdiff"
  elif has pacman && pacman -Qi gdiff > /dev/null 2>&1; then
    abort "gdiff is already installed via AUR." \
          "If you prefer to use this installer, remove it first:  yay -R gdiff (or paru -R gdiff)"
  fi
}

install_uv() {
  tmp_dir="$(mktemp -d)" || abort "could not create a temporary directory."
  trap 'rm -rf "$tmp_dir"' EXIT INT TERM HUP

  ohai "Installing uv with its official installer ($UV_INSTALLER_URL)"
  download "$UV_INSTALLER_URL" > "$tmp_dir/uv-install.sh" || abort "could not download the uv installer."

  uv_dir="${XDG_BIN_HOME:-$HOME/.local/bin}"
  UV_INSTALL_DIR="$uv_dir" sh "$tmp_dir/uv-install.sh" || abort "the uv installer failed."

  # The uv installer edits your shell profile, but that does not reach this process
  PATH="$uv_dir:$PATH"
  export PATH
  has uv || abort "uv was installed but it is not on PATH." \
                  "Open a new terminal and re-run this script."
}

install_with_uv() {
  ohai "Installing $PACKAGE with uv"
  # --reinstall also makes a re-run pick up the latest release
  uv tool install --reinstall --no-build "$PACKAGE" || abort "uv could not install $PACKAGE."
  bin_dir="$(uv tool dir --bin 2> /dev/null)" || bin_dir=''
  [ -n "$bin_dir" ] || bin_dir="${XDG_BIN_HOME:-$HOME/.local/bin}"
  path_hint='uv tool update-shell'
}

install_with_pipx() {
  ohai "Installing $PACKAGE with pipx"
  pipx install --force --pip-args='--only-binary=:all:' "$PACKAGE" || abort "pipx could not install $PACKAGE." \
    "gdiff needs Python 3.10 or newer. If yours is older, install uv and re-run this script."
  bin_dir="${PIPX_BIN_DIR:-$HOME/.local/bin}"
  path_hint='pipx ensurepath'
}

verify_install() {
  case ":$ORIGINAL_PATH:" in
    *":$bin_dir:"*) ;;
    *)
      printf '\n'
      warn "$bin_dir is not on your PATH."
      printf 'Open a new terminal. If "gdiff" is still not found, run:\n' >&2
      printf '  %s\n' "$path_hint" >&2
      ;;
  esac

  found="$(command -v gdiff 2> /dev/null || true)"
  if [ -n "$found" ] && [ "$found" != "$bin_dir/gdiff" ]; then
    printf '\n'
    warn "another gdiff at $found takes precedence over the one just installed ($bin_dir/gdiff)."
  fi

  printf '\n'
  ohai "gdiff installed successfully!"
  printf 'Run "gdiff --help" to get started, or "gdiff rule init" to create an editable rule.\n'
}

main() {
  if [ "$(detect_platform)" = 'win32' ]; then
    abort "this installer does not support Windows shells." \
          "Run this in PowerShell instead:" \
          "  irm $WINDOWS_INSTALLER_URL | iex"
  fi

  check_existing_install

  if has uv; then
    installer='uv'
  elif has pipx; then
    installer='pipx'
  else
    install_uv
    installer='uv'
  fi

  case "$installer" in
    uv) install_with_uv ;;
    *) install_with_pipx ;;
  esac

  verify_install
}

main