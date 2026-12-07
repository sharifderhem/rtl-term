# rtl-term

Read Arabic, Persian and Hebrew correctly in **any** terminal program: any AI
coding agent (Claude Code, Codex, Kimi, opencode, Gemini, Aider, ...), shells,
TUIs, in any terminal (VS Code, GNOME Terminal, xterm, ...). It does not know or
care which program is running: it fixes what the program draws on the screen.

Install once, then just open a new terminal: everything you run there is fixed
automatically. Nothing to configure per agent, nothing to type.

```
curl -fsSL https://raw.githubusercontent.com/sharifderhem/rtl-term/master/install.sh | sh
```

## The problem

Most terminals draw text one cell at a time, left to right, with no
right-to-left support and no Arabic letter joining (VS Code's terminal,
xterm.js, has had an open issue for this since 2017). On top of that, TUI
programs repaint the screen in pieces, which defeats the bidi support of the
terminals that do have it. Result: RTL text shows reversed, letters unjoined.

Programs differ too: some write RTL text in normal (logical) order, others
(e.g. Claude Code) already reverse it themselves, which then looks correct-but-
unjoined in VS Code and *reversed again* in terminals with their own bidi
(GNOME Terminal).

## How it works

`rtl` starts the program in a pseudo-terminal and sits between it and your
terminal:

1. The program's output goes to your terminal **unchanged**: speed,
   scrollback, colours, mouse and keyboard all keep working.
2. The same bytes update a hidden copy of the screen (`pyte`).
3. Every line that changed and contains RTL text is redrawn in place:
   reordered with the Unicode Bidirectional Algorithm and with Arabic letters
   joined (presentation forms), keeping each character's colour. Box borders,
   prompts and list markers stay where they are. Lines are fixed before they
   scroll off, so the scrollback is readable too.
4. Per line it detects whether the program already reversed the text (then it
   only joins the letters) or not (full reordering). Override with
   `--order logical|visual` or `RTL_ORDER=...`.

The only dependency is `pyte`; bidi and shaping are implemented on Python's own
Unicode database and tested against `python-bidi` and `arabic-reshaper`.

## Install

One command, no sudo:

```
curl -fsSL https://raw.githubusercontent.com/sharifderhem/rtl-term/master/install.sh | sh
```

Run it again to upgrade. To remove:

```
curl -fsSL https://raw.githubusercontent.com/sharifderhem/rtl-term/master/install.sh | sh -s -- --uninstall
```

Needs `python3` (on Debian/Ubuntu also `python3-venv`). Prefer pipx?
`pipx install git+https://github.com/sharifderhem/rtl-term`

### Automatic mode

The installer turns it on: every new interactive terminal (VS Code, GNOME
Terminal, any other) starts inside `rtl`. It adds a small marked block to
`~/.bashrc` / `~/.zshrc`; scripts, pipes and agents' own command shells are
not affected.

```
rtl --auto off       # back to normal terminals
rtl --auto on
rtl --auto status
RTL_TERM_OFF=1 bash  # one plain shell, just this once
```

Without automatic mode, wrap a single program: `rtl claude`, `rtl kimi`.

## Usage notes

- **Ctrl+] then r** toggles the fix off/on, for example before copying text
  (copied text comes out in display order with joined-letter characters).
- Running `rtl` inside `rtl` just runs the program (no double wrapping).
- In VTE terminals (GNOME Terminal, Tilix) `rtl` switches the terminal's own
  bidi to explicit mode while it runs, so text is not reversed twice.

## Limitations

- RTL text stays where the program put it (left-aligned); it is not
  right-aligned.
- Each line is handled on its own: a wrapped paragraph's continuation line that
  starts with an English word may get left-to-right base direction.
- When a program reverses text itself, its own ordering choices are kept.
- The joined "لا" ligature uses one cell instead of two; the freed cell is
  padded with a space.
- Linux and macOS only (uses a pty).
- In automatic mode, VS Code's shell integration (command decorations) is not
  active inside the wrapped shell.

## Development

```
python3 -m venv .venv && .venv/bin/pip install -e . pytest python-bidi arabic-reshaper
.venv/bin/pytest
```

MIT licensed.
