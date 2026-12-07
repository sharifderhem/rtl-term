#!/bin/sh
# rtl-term installer:  curl -fsSL https://raw.githubusercontent.com/sharifderhem/rtl-term/master/install.sh | sh
# Uninstall:           curl -fsSL https://raw.githubusercontent.com/sharifderhem/rtl-term/master/install.sh | sh -s -- --uninstall
# Installs into ~/.local/share/rtl-term (its own Python environment) and puts
# the `rtl` command in ~/.local/bin. No sudo needed. Run again to upgrade.
set -e

REPO="https://github.com/sharifderhem/rtl-term/archive/refs/heads/master.tar.gz"
DIR="${RTL_TERM_HOME:-$HOME/.local/share/rtl-term}"
BIN="$HOME/.local/bin"

say() { printf '%s\n' "$*"; }
die() { printf 'rtl-term: %s\n' "$*" >&2; exit 1; }

if [ "${1:-}" = "--uninstall" ]; then
    rm -rf "$DIR"
    [ -L "$BIN/rtl" ] && rm -f "$BIN/rtl"
    say "rtl-term removed."
    exit 0
fi

command -v python3 >/dev/null 2>&1 || die "python3 is required (e.g. sudo apt install python3)"

say "Installing rtl-term into $DIR ..."
if [ ! -x "$DIR/bin/python" ]; then
    python3 -m venv "$DIR" 2>/dev/null || {
        rm -rf "$DIR"
        die "could not create a Python environment. On Debian/Ubuntu run: sudo apt install python3-venv   then run this installer again."
    }
fi
"$DIR/bin/python" -m pip install --quiet --upgrade pip >/dev/null 2>&1 || true
"$DIR/bin/python" -m pip install --quiet --upgrade --force-reinstall "$REPO" \
    || die "installing failed (no internet connection?)"

mkdir -p "$BIN"
ln -sf "$DIR/bin/rtl" "$BIN/rtl"

say "Installed: $("$BIN/rtl" --version)"
case ":$PATH:" in
    *":$BIN:"*) ;;
    *) say ""
       say "Add ~/.local/bin to your PATH, then open a new terminal:"
       say "    echo 'export PATH=\"\$HOME/.local/bin:\$PATH\"' >> ~/.bashrc" ;;
esac
say ""
say "Use it:   rtl claude   |   rtl kimi   |   rtl codex   |   rtl   (wraps your shell)"
