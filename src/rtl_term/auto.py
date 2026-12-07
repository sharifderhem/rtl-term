"""`rtl --auto on|off|status`: run every new interactive terminal inside rtl.

Adds a small marked block to ~/.bashrc and ~/.zshrc. When an interactive
shell starts in a terminal, the block restarts that shell inside rtl, once
(rtl sets RTL_TERM, so the inner shell skips it). Scripts, pipes, ssh commands
and agents' own tool shells are not interactive terminals and are untouched.
Escape hatch for one terminal: start it with RTL_TERM_OFF=1.
"""

import os
import shutil
import sys

BEGIN = "# >>> rtl-term >>>"
END = "# <<< rtl-term <<<"

_BLOCK = """{begin}
# Arabic/Hebrew/Persian right-to-left in every terminal. Remove: rtl --auto off
if [ -z "$RTL_TERM" ] && [ -z "$RTL_TERM_OFF" ] && [ -t 0 ] && [ -t 1 ]; then
  case $- in *i*)
    if "{rtl}" --version >/dev/null 2>&1; then exec "{rtl}" {shell}; fi ;;
  esac
fi
{end}
"""

_SHELLS = {
    ".bashrc": '"$BASH"',
    ".zshrc": '"$(command -v zsh)"',
}


def _rtl_path():
    found = shutil.which("rtl")
    return os.path.abspath(found or sys.argv[0])


def _strip(text):
    if BEGIN not in text:
        return text
    head, rest = text.split(BEGIN, 1)
    tail = rest.split(END, 1)[1] if END in rest else ""
    return head.rstrip("\n") + "\n" + tail.lstrip("\n") if head else tail.lstrip("\n")


def _rc_files(create_bashrc):
    home = os.path.expanduser("~")
    files = []
    for name in _SHELLS:
        path = os.path.join(home, name)
        if os.path.exists(path) or (name == ".bashrc" and create_bashrc):
            files.append((name, path))
    return files


def enable():
    rtl = _rtl_path()
    changed = []
    for name, path in _rc_files(create_bashrc=True):
        old = open(path).read() if os.path.exists(path) else ""
        block = _BLOCK.format(begin=BEGIN, end=END, rtl=rtl, shell=_SHELLS[name])
        new = _strip(old).rstrip("\n")
        new = (new + "\n\n" if new else "") + block
        if new != old:
            with open(path, "w") as f:
                f.write(new)
            changed.append(path)
    print("rtl: automatic mode is ON. Every new terminal (VS Code, GNOME Terminal, ...)")
    print("     now runs inside rtl. Open a new terminal to start using it.")
    for p in changed:
        print("     updated", p)
    return 0


def disable():
    for _name, path in _rc_files(create_bashrc=False):
        old = open(path).read()
        new = _strip(old)
        if new != old:
            with open(path, "w") as f:
                f.write(new)
            print("rtl: removed from", path)
    print("rtl: automatic mode is OFF (new terminals start normally).")
    return 0


def status():
    on = [p for _n, p in _rc_files(create_bashrc=False) if BEGIN in open(p).read()]
    print("rtl: automatic mode is", "ON (%s)" % ", ".join(on) if on else "OFF")
    print("rtl: this terminal is", "inside rtl" if os.environ.get("RTL_TERM") else "not inside rtl")
    return 0


def main(arg):
    return {"on": enable, "off": disable, "status": status}.get(arg, lambda: _usage())()


def _usage():
    print("usage: rtl --auto on|off|status", file=sys.stderr)
    return 2
