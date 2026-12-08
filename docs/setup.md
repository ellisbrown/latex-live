# Setting up latex-workbench

This guide installs latex-workbench for your own previews, on Linux or macOS,
either on the machine you work on or on a remote one you edit through VS Code
Remote-SSH (a lab server or workstation, say). It is written for a person or a
coding agent. An agent can do steps 1–4 and 6 on its own; step 5 (VS Code)
needs the person. To share a preview with coauthors, set this up first, then
follow [shared-mode.md](shared-mode.md).

## Rules for an agent

- **Never print the token**, a URL containing `?t=`, or a shared preview's
  users file (it holds personal links' tokens). They grant access to the
  viewer. When a command's output may contain a token, redact it first, e.g.
  `sed -E 's/t=[A-Za-z0-9_-]{8,}/t=REDACTED/g'`.
- **Don't modify the paper's sources.** latex-workbench writes into `build/` plus
  the published `<doc>.pdf`, and into the sources only when the person adds,
  edits, or deletes a note from the viewer, or saves in the browser editor.
  Only the `.vscode/tasks.json` added in step 4 goes in the paper checkout, and
  it stays out of git (`latex-workbench init` sees to both).
- **Stop any instance you start for testing** before handing over. Only one
  instance runs per document, and the person's VS Code task (`--replace`)
  stops a leftover one and takes over.

## 1. Check the prerequisites

```bash
python3 --version             # 3.9 or newer; standard library only
latexmk -v | head -2          # latexmk and perl on the host
pdftotext -v 2>&1 | head -1    # poppler-utils: pdftotext, pdfinfo, pdffonts, pdfimages
podman --version               # Linux: rootless podman runs the TeX tools
pdflatex --version | head -1   # macOS: TeX on the host instead
git --version
```

- **Linux:** install anything missing with your package manager, e.g.
  `sudo apt install latexmk poppler-utils podman git` or the same with `dnf`.
  Without root, ask the machine's admin for these.
- **macOS:** `xcode-select --install` (python3 and git),
  `brew install --cask mactex-no-gui` (TeX Live with latexmk and synctex; open a
  new terminal afterwards, or run `eval "$(/usr/libexec/path_helper)"`, so
  `/Library/TeX/texbin` is on `PATH`), and `brew install poppler`. Skip podman:
  without it, latex-workbench uses the host's TeX (warm standbys too). Previews work
  on macOS; shared mode needs rootless podman (and Linux for
  `LATEX_WORKBENCH_IDENTITY_HEADER`).

## 2. Install latex-workbench and the TeX image

```bash
uv tool install git+https://github.com/ellisbrown/latex-live    # or: pipx install git+https://github.com/ellisbrown/latex-live
podman pull docker.io/minidocks/texlive:2024-full                # Linux, once: a 4.6 GB download, about 8 GB on disk
```

This installs the `latex-workbench` command (into `~/.local/bin`, which should
be on your `PATH`; `uv tool update-shell` or `pipx ensurepath` puts it there).
It needs [uv](https://docs.astral.sh/uv/) or pipx; with neither, `python3 -m
pip install --user git+https://github.com/ellisbrown/latex-live` works too. A
release instead of the newest code: add its tag, e.g. `...latex-live@v0.5.0`.
A folder with the code (a checkout, say) installs the same way, by its path.

**Or run it from a checkout,** to change it or to follow `main` with
`git pull`:

```bash
git clone https://github.com/ellisbrown/latex-live ~/.local/share/latex-workbench
```

Then, wherever this guide says `latex-workbench`, run
`python3 ~/.local/share/latex-workbench/live.py` (e.g. `live.py --no-open`,
`live.py init`); forward search is `forward.py FILE LINE` there. A checkout from
before 0.5.0, such as `~/.local/share/latex-live`, works where it is (see [From
latex-live](#from-latex-live-before-050)).

pdflatex, bibtex and latexdiff run in that TeX Live 2024 image, which is close
to Overleaf, and so does synctex unless the host has one; latexmk runs on the
host. latex-workbench checks for the
image on each call. While it is missing, builds use the TeX installed on the
host, if there is one, and the viewer shows ⚠ TeX image missing. Once the image
is pulled again, latex-workbench uses it with no restart. `--host-tex` uses the
host's TeX on purpose; its version may differ from Overleaf's.

## 3. First run from a terminal

From the paper's root folder (the one with the main `.tex` file):

```bash
latex-workbench --no-open
```

It builds the root `.tex` file (one with a `\documentclass`) whose sources
were edited last; the viewer's top bar switches to another. To start with a
given one, name it, e.g. `latex-workbench main --no-open`. Without `--no-open`, local
mode (the default on macOS) opens the viewer in your browser; in token mode, it
opens the PDF in a VS Code editor tab.

Expected output, in order:

1. `=== latex-workbench: viewer: http://localhost:44100/p/...` in local mode (with a
   single-user warning line, and no `?t=`), or in token mode
   `=== latex-workbench: viewer (on a remote machine, forward port 44100 first): http://localhost:44100/p/...?t=...`
   (a second, direct URL follows with `LATEX_WORKBENCH_HOST`). The first run
   creates the token, `~/.config/latex-workbench/token` (mode 0600; in
   `~/.config/latex-live/` instead, the state folder of a setup from before
   0.5.0, if that is there), which every checkout shares (kept in local mode too, so switching to token mode needs no
   setup). If others can read an existing token file, latex-workbench makes
   it private (`chmod 600`) and says so: delete it and restart your previews for
   a new token if anyone may have read it.
2. `=== latex-workbench <version>: building <doc>.tex`, naming the other root files.
3. `=== latex-workbench: TeX Live 2024 (podman)` (with `LATEX_WORKBENCH_IMAGE`, the image's
   name), or without podman `=== latex-workbench: TeX from the host (no podman)`.
4. latexmk output, ending with `=== Watching for updated files`. The first build
   takes about a minute.

Check it without printing the token:

```bash
PORT=$(python3 -c 'import json; print(json.load(open("build/<doc>-live.lock"))["port"])')
TOKEN=$(cat ~/.config/latex-workbench/token 2>/dev/null || cat ~/.config/latex-live/token)   # (latex-live: from before 0.5.0)
curl -s "http://127.0.0.1:$PORT/status/<doc>.pdf?t=$TOKEN" | python3 -m json.tool | grep '"ok"'   # "ok": true
```

Then stop it with Ctrl+C, or `kill` its process if you started it in the
background (a preview's process is `python .../live.py`, also when started as
`latex-workbench`).

The build goes into `build/`, and the PDF to `<doc>.pdf` beside the source.
Keep both out of git, e.g. `printf 'build/\n<doc>.pdf\n' >> .git/info/exclude`
(or add them to the paper's `.gitignore`).

## 4. Add the VS Code tasks

From the folder you open in VS Code (the paper's):

```bash
latex-workbench init
```

It writes `.vscode/tasks.json` with two tasks, has git ignore it (in
`.git/info/exclude`), and adds the forward-search key of step 5 to VS Code's
`keybindings.json` when VS Code's settings are on this machine (on a remote
machine they are on your laptop: it prints the line to add there). It says
what it did; it replaces an existing `tasks.json` or adds the key only once you
say yes (or with `--force`; the old `tasks.json` is kept as `tasks.json.bak`,
its preview task's settings move to the new one, and it names the old file's
other tasks), and a `tasks.json` that is in git only with `--force`.
From a checkout, `python3 ~/.local/share/latex-workbench/live.py init` writes
tasks that run the checkout's `live.py` and `forward.py`.

The tasks, to write or adjust by hand (the commands are those of your install,
which `init` puts in):

```jsonc
{
  // latex-workbench: starts when this folder opens, or with Cmd+Shift+B.
  "version": "2.0.0",
  "tasks": [
    {
      "label": "LaTeX: live preview",
      "type": "shell",
      // --replace: take over an instance already running for this document (say, one left in
      // a terminal from before VS Code reconnected), instead of reporting "already running".
      "command": "${env:HOME}/.local/bin/latex-workbench --no-open --replace",
      // Optional (regular expressions): affiliations the anonymity check should flag, and
      // codenames that must never reach the arXiv source.
      "options": { "env": { "LATEX_WORKBENCH_ANON_TERMS": "\\bExample University\\b", "LATEX_WORKBENCH_PRIVATE_TERMS": "(?i)projectx" } },
      "isBackground": true,
      "group": { "kind": "build", "isDefault": true },
      "runOptions": { "runOn": "folderOpen" },
      "presentation": { "reveal": "always", "panel": "dedicated", "clear": true },
      "problemMatcher": {
        "owner": "latex-workbench",
        "source": "LaTeX",
        "fileLocation": "absolute",
        "pattern": { "regexp": "^(/.+?):(\\d+): (error|warning|info): (.*)$", "file": 1, "line": 2, "severity": 3, "message": 4 },
        "background": { "activeBegin": true, "beginsPattern": "^Latexmk: Run number|^Rc files read", "endsPattern": "^=== Watching for updated files" }
      }
    },
    {
      "label": "LaTeX: show line in PDF",
      "type": "process",
      "command": "${env:HOME}/.local/bin/latex-workbench",
      "args": ["forward", "${file}", "${lineNumber}"],
      "presentation": { "reveal": "never", "echo": false, "focus": false, "panel": "shared", "showReuseMessage": false, "close": true },
      "problemMatcher": []
    }
  ]
}
```

From a checkout, the first command is `python3 ${env:HOME}/.local/share/latex-workbench/live.py --no-open --replace`,
and the second task runs `python3` with the args `["${env:HOME}/.local/share/latex-workbench/forward.py", "${file}", "${lineNumber}"]`.
Use the Python itself (e.g. `/usr/bin/python3`) if your `python3` is a wrapper
(see [Troubleshooting](#troubleshooting)).

For a folder with several papers (say, a notes repository with each paper in a
subfolder), add a copy of the first task whose command passes the current file,
`latex-workbench "${file}" --no-open --replace`, with a label such as `LaTeX: live preview
(current file)` and without `runOn`. It previews the paper of the file in front
of you (its folder, or the nearest one above with a root file), beside any
other instance.

The problem matcher sends LaTeX errors and warnings to the Problems panel. The
[environment variables](#environment-variables) below describe the two in
`options`; add them to the task that `init` writes, or leave them out if you
don't need them.

## 5. In VS Code (the person)

1. **Allow the automatic task.** Open the paper folder. VS Code asks whether to
   allow tasks that run on folder open; allow it. To start the task by hand,
   press Cmd+Shift+B (Ctrl+Shift+B on Linux and Windows).
2. **Remote machine only: one port.** Every preview is served on port 44100.
   Open *Preferences: Open Remote Settings (JSON)* and add:

   ```json
   "remote.portsAttributes": {
     "44100": { "label": "latex-workbench", "requireLocalPort": true, "onAutoForward": "silent" },
     "44101-44110": { "label": "latex-workbench (behind 44100)", "onAutoForward": "ignore" }
   }
   ```

   The first line keeps the laptop's port the same as the remote machine's, so
   saved URLs keep working, and latex-workbench answers `localhost` only on its own
   ports (see [Ports and the token](#ports-and-the-token)). The second stops
   VS Code from offering to forward each preview's own port, which you never
   need.
3. **Open the viewer.**
   - On a remote machine, forward port 44100 in the Ports panel (once; VS Code
     often does it by itself).
   - Open the task's `http://localhost:44100/p/.../?t=...` URL in any browser,
     or in VS Code (*Simple Browser: Show*).
   - The token becomes a sign-in cookie, so later visits work without it, and
     `http://localhost:44100/` lists every running preview. *Sign out* in the ⋯
     menu forgets it.
4. **A key for forward search.** `latex-workbench init` adds it where VS Code's
   settings are on the same machine. Otherwise (on a remote machine, they are on
   your laptop) add this to your `keybindings.json` (*Preferences: Open Keyboard
   Shortcuts (JSON)*; use `ctrl+alt+j` on Linux and Windows):

   ```json
   { "key": "cmd+alt+j", "command": "workbench.action.tasks.runTask", "args": "LaTeX: show line in PDF", "when": "resourceExtname == .tex" }
   ```

Check that:

- saving a `.tex` file rebuilds, and the page reloads in place;
- double-clicking the PDF jumps to the source line;
- the forward-search key in a `.tex` file highlights that line in the viewer.

[viewer.md](viewer.md) describes the rest of the viewer.

## 6. Updating

```bash
uv tool upgrade latex-workbench     # or: pipx upgrade latex-workbench
git -C ~/.local/share/latex-workbench pull    # from a checkout
```

Then restart the task with Cmd+Shift+B; until then, the viewer shows "restart
to update". With the installed command, restart it right away: an upgrade
replaces the installed files, which a preview still running reads as it builds
(a checkout keeps the old paths working until the restart). Releases are tagged `v<VERSION>` (`latex-workbench --version` prints
the version, and the viewer's ⋯ menu shows it), with notes on the GitHub
releases page. To stay on a release, install its tag (e.g.
`uv tool install --force git+https://github.com/ellisbrown/latex-live@v0.5.0`), or
check it out (`git -C ~/.local/share/latex-workbench checkout v0.5.0`).
`uv tool uninstall latex-workbench` (or `pipx uninstall latex-workbench`)
removes the command; the state folder stays. To propose a change, see
[CONTRIBUTING.md](../CONTRIBUTING.md).

## From latex-live (before 0.5.0)

latex-workbench was called latex-live before 0.5.0. Updating needs no change to
your setup: what you set up under the old names keeps working.

- **The checkout and the VS Code tasks:** a checkout cloned as
  `~/.local/share/latex-live` stays where it is, and tasks that run its
  `live.py` and `forward.py` work as before. To move to the installed command,
  install it (step 2) and run `latex-workbench init --force` in the paper's
  folder, which replaces the tasks (keeping the old file as `tasks.json.bak`,
  and the preview task's settings).
- **The command:** `latex-live`, installed with the package, still runs
  latex-workbench (with a line saying it is now called latex-workbench).
- **Settings:** each [environment variable](#environment-variables) also works
  by its old name, `LATEX_LIVE_*` (e.g. `LATEX_LIVE_ANON_TERMS`); when both are
  set, the `LATEX_WORKBENCH_*` one wins.
- **The state folder:** while `~/.config/latex-workbench` doesn't exist (or
  holds no `token` yet), `~/.config/latex-live` is used as it is (the token, the
  `port` file, the running previews), so previews from before and after the
  update share one hub, one token and one list. Leave it where it is, and put
  what the docs say goes in the state folder (a `port` file, say) there.
- **Papers:** a `% latex-live: notes ...` declaration still declares note
  macros ([Notes](viewer.md#notes)).
- **The viewer:** what your browser remembered (theme, layout, open files,
  unsaved edits) carries over on the first load.
- **The TeX image's container** (`latex-live-texlive` in [Keeping the
  image](#keeping-the-image)) and a [shared instance](shared-mode.md)'s service
  and settings keep working under their names.

A preview that runs while you update keeps running, and its viewer shows
"restart to update" until its task restarts.

## Ports and the token

- **One port for every preview.** Each preview runs in its own process (its
  own terminal, latexmk and version) on its own port, from 44101 to 44110.
  Whichever preview holds the hub also serves port 44100, and forwards
  `/p/<folder>-<hash>/<doc>/` to the right preview; when it stops, another
  takes over within a second. `/` opens the only preview or lists them all,
  and `/papers` lists them too.
- **Moving the ports.** The hub's port is `--port`, else `$LATEX_WORKBENCH_PORT`,
  else the number in the `port` file of the state folder
  (`~/.config/latex-workbench/port`, or `~/.config/latex-live/port` for a state folder
  from before 0.5.0), else 44100; the previews take the ten ports
  after it. Use the file to move every preview at once, e.g.
  `echo 28100 > ~/.config/latex-workbench/port`, then restart the preview tasks and
  update the ports in step 5.
- **Choosing the port.** Pick one that outgoing connections don't use. Linux
  gives them the ports in `/proc/sys/net/ipv4/ip_local_port_range` (often
  32768 and up, which includes 44100), so on a busy machine a connection can
  hold the hub's port just when the hub starts; a port a few thousand below
  that range, such as 28100, avoids it. macOS gives them 49152 and up, so
  44100 is fine there. When the port is taken, the message says whether this
  is why, and suggests a port.
- **The token.** Outside local mode, every request needs the token in the state
  folder's `token` file: `?t=` once, after which the browser has a sign-in
  cookie. The cookie is never the token itself: it is a new one for each link
  you open, it lasts a year (renewed each day you use it), and it stops working
  when the token changes. Your browser keeps one cookie per host name, whatever
  the port, so *Sign out* in the viewer's ⋯ menu signs that browser out of
  every preview at that address. To end every sign-in at once, delete the
  `token` file and restart your previews: they make a new one.
- **Local mode (`--local`, default on macOS).** On a single-user laptop, local
  mode accepts connections only from this machine (`127.0.0.1` and `[::1]`),
  needs no token, and opens the viewer in your browser on first start (unless
  `--no-open` or `--replace` is passed). It turns on automatically on macOS
  outside SSH (`SSH_CONNECTION`, `SSH_CLIENT`, `SSH_TTY`), shared mode, and
  `LATEX_WORKBENCH_HOST` / `LATEX_WORKBENCH_ALLOWED_HOSTS` (pass `--token` or
  `LATEX_WORKBENCH_LOCAL=0` to keep the token — notably in a local `tmux`/`screen`
  pane later attached over SSH, which has no SSH variables; pass `--local` or
  `LATEX_WORKBENCH_LOCAL=1` to opt in on a Linux laptop). The hub keeps one mode at
  a time: a local hub serves only local previews and a token hub serves only
  token previews (an instance in the opposite mode uses its own port until the
  running hub stops, then joins or takes over the hub in its own mode).
  - **What local mode defends against:** web pages in your browser — the
    loopback-only `Host` allowlist blocks DNS rebinding, the `Origin` check
    blocks cross-site `POST`s (and `POST`s with no `Origin`), nothing acts on a
    `GET`, `Sec-Fetch-Site: cross-site` requests are refused (except iframe
    navigation `GET`s so VS Code's Simple Browser can load the viewer;
    `frame-ancestors` still blocks every other site from framing it), and every
    response sends `Cross-Origin-Resource-Policy: same-origin` and
    `X-Content-Type-Options: nosniff` with no CORS headers.
  - **What local mode does NOT defend against:** other local processes on the
    machine, which can forge `Host` and `Origin` headers. Processes running as
    your own user could already read the `0600` token file, so the real
    difference is **other accounts on the machine**: use local mode on
    single-user machines only, never on a shared server or in shared mode.
- **Host names.** A preview and the hub answer only to `localhost`,
  `127.0.0.1` and `[::1]` on their own ports (the hub's, and each preview's),
  to the name in `LATEX_WORKBENCH_HOST` on those ports, and to the names in
  `LATEX_WORKBENCH_ALLOWED_HOSTS`, so that a web page can't reach them under a name
  of its own (DNS rebinding). Actions (notes, saves, downloads, switching and
  comparing) count only from the viewer's own page under one of those names,
  so another site can't make your browser act. Forward a port to the same port
  number on your laptop (as the settings in step 5 do); for another one, add
  it, e.g. `LATEX_WORKBENCH_ALLOWED_HOSTS=localhost:8100`. The pages run only
  latex-workbench's own scripts, and no other site may frame them (VS Code's
  Simple Browser may).
- **The state folder** is `~/.config/latex-workbench` (`$XDG_CONFIG_HOME/latex-workbench`
  if that is set, or `$LATEX_WORKBENCH_STATE`), or `~/.config/latex-live` if
  that exists and `~/.config/latex-workbench` doesn't, or holds no `token` (from
  before 0.5.0). It
  holds the token, the `port` file, the hub's lock and the list of running
  instances, shared by every checkout of latex-workbench.

## Options

```
latex-workbench [doc | PATH] [--port N] [--page-limit N] [--build-dir DIR] [--no-build] [--no-open] [--host-tex] [--local | --token] [--replace] [--version]
latex-workbench forward FILE LINE
latex-workbench init [FOLDER] [--force] [--no-key]
```

From a checkout, `live.py` takes the same (and `forward.py FILE LINE` is
forward search). A document named `forward` or `init` is given with its
`.tex`.

- **`forward FILE LINE`:** shows that line of the file in the viewer of its
  paper (forward search; the VS Code task of step 4 runs it).
- **`init [FOLDER]`:** writes the VS Code tasks into `FOLDER/.vscode/tasks.json`
  (default: the current folder), has git ignore them, and adds the
  forward-search key ([step 4](#4-add-the-vs-code-tasks)). `--force` replaces
  an existing `tasks.json` (kept as `tasks.json.bak`) and adds the key without
  asking; `--no-key` leaves `keybindings.json` alone.

- **`doc`:** a root `.tex` file, with or without the extension. Without one,
  latex-workbench picks the root file whose sources were edited last; on a tie, the
  last one it built. Given a path instead, e.g. the editor's current file, it
  runs in that file's paper and builds the file if it is a root one.
- **`--page-limit N`:** the main-text page limit for the page badge. Without
  it, the limit comes from the venue style
  ([the venues](viewer.md#page-limit-and-space)). Pass it for other venues,
  for an ACL short paper (4), and for a camera-ready's extra page.
- **`--replace`:** one instance runs per document. Another one for the same
  document prints the running viewer's URL and exits; `--replace` stops the
  running one and takes over. An instance that no longer answers is replaced
  without asking.
- **`--build-dir DIR`:** keeps every output in `DIR` (relative to the paper
  root), including `<doc>.pdf`. A second instance, such as a development
  version, can then run beside the usual one without touching its files.
- **`--host-tex`:** use the host's TeX rather than the image.
- **`--local` / `--token`:** turn local mode (connections from this machine
  only, no token, open browser; single-user machines only) on or off. Default:
  on on macOS outside SSH, shared mode, and `LATEX_WORKBENCH_HOST`/`LATEX_WORKBENCH_ALLOWED_HOSTS`;
  off on Linux. Never allowed in shared mode or with `LATEX_WORKBENCH_HOST` /
  `LATEX_WORKBENCH_ALLOWED_HOSTS`.
- **`--no-open`:** don't open the viewer in the browser (local mode; `--replace`
  skips reopening too) or the PDF in a VS Code editor tab (token mode).
- **`--no-build`:** serve the viewer only; don't run latexmk.
- **`--port N`:** the hub's port (see above). A shared instance needs it.
- **`--version`:** print the version.

## Environment variables

Set these in the VS Code task's `options.env` (step 4). Those for shared mode
are in [shared-mode.md](shared-mode.md#settings). An on/off setting takes `1`
or `0`; another value is taken as its default, with a warning (a shared
instance refuses to start with one in `LATEX_WORKBENCH_COMMIT` or
`LATEX_WORKBENCH_LOOKUPS`). Each also works by its name before 0.5.0,
`LATEX_LIVE_*` (e.g. `LATEX_LIVE_ANON_TERMS`); when both are set, the
`LATEX_WORKBENCH_*` one wins.

- `LATEX_WORKBENCH_ANON_TERMS`: a regular expression of affiliations and other
  terms that identify the authors, for the anonymity check, e.g.
  `\bExample University\b`. Author names are found automatically (git
  `user.name` and the note-macro comments).
- `LATEX_WORKBENCH_PRIVATE_TERMS`: a regular expression of codenames and other
  internal names that must never appear in the arXiv source, e.g.
  `(?i)projectx|cluster-a`, for the arXiv source check.
- `LATEX_WORKBENCH_PROTECTED`: a regular expression for a marker of text that must
  stay as written, e.g. `\\eb\{as written\}` at the end of a paragraph or
  inside a caption. Notes written from the viewer (replies too) go after the
  paragraph or caption it marks, and the note buttons can't edit, resolve, or
  delete the marker. The browser editor doesn't guard it: whoever may edit can
  change it there like any other text.
- `LATEX_WORKBENCH_AGENT_CMD`: an [agent plugin](agent-plugins.md) for the source
  pane's "Polish with the agent", e.g. `/path/to/agent-claude.sh` (a copy of the
  repository's `examples/agent-claude.sh`, or the file in a checkout).
  Off by default, and never in shared mode. `LATEX_WORKBENCH_AGENT_ENV` names the
  variables it gets besides a minimal environment, separated by commas.
- `LATEX_WORKBENCH_EDITOR`: the editor command that double-click opens the source
  in while the browser editor is closed (`<editor> -g FILE:LINE[:COLUMN]`), e.g.
  `cursor`. Without it, latex-workbench uses `code`, and only from a VS Code
  terminal; elsewhere, double-click opens the browser editor instead. On a
  Mac, Cursor's local terminals don't set the variable VS Code terminals set,
  so set this to the `cursor` symlink to the app (`/usr/local/bin/cursor`);
  Cursor's bundled `code` script doesn't reach the open window.
- `LATEX_WORKBENCH_STANDBY=0`: turn off the warm standby. By default each preview
  keeps a pdflatex run waiting that has read the paper's preamble already, so
  a save waits only for the body: a quarter to a third less time for a
  typical paper. The PDF, the errors and SyncTeX are what a normal build gives. After
  a change to the preamble, or to a file it reads, the next pass runs
  normally while a new standby is checked against it, and the passes after
  that use the standby. A pass that can't use the standby runs normally, and
  the task's output says why once (`=== latex-workbench: ... warm standby ...`).
  When the paper has notes, the view without notes gets a warm standby of
  its own too, so it shows each change sooner (about a second for each of
  its TeX runs; two with line numbers), with the same PDF and SyncTeX as
  without it. A waiting standby holds about 100-150 MB of memory (pdflatex, its podman
  client and its keeper): each preview keeps at most one waiting for its
  build and one for the view without notes, plus those in use while it
  builds. It runs only in the TeX Live image (or on the host's TeX, with
  `--host-tex` or without podman), and not in shared mode. `LATEX_WORKBENCH_STANDBY=0`
  turns off both.
- `LATEX_WORKBENCH_CLEAN_STANDBY=0`: turn off only the standby of the view
  without notes (see `LATEX_WORKBENCH_STANDBY`), e.g. to save its memory.
- `LATEX_WORKBENCH_TIMING=1`: measure where the time goes between a save and the
  page in the viewer. After each build, the task's output gets a line
  `=== latex-workbench timing: ...` with each phase of the build (latexmk starting
  the run, each pass, the warm standby, publishing the PDF, the end of the run,
  the pass without notes), in milliseconds after the save; and the viewer logs
  in the browser's console, for each new PDF, how long it took to notice it,
  fetch it, and draw its first page. Off by default.
- `LATEX_WORKBENCH_LOOKUPS=0`: turn off the Refs tab's online lookups. They are the
  only requests latex-workbench sends out, and only on a click: looking up an arXiv
  ID (on export.arxiv.org) or a DOI (on api.crossref.org), and the Crossref
  part of *Check* (which sends the titles and DOIs of up to 30 cited entries
  to Crossref; *Check* still runs its local duplicate and uncited checks when
  off). On by default in your own previews, off in shared mode unless set to `1`
  ([shared mode](shared-mode.md#security-model)).
- `LATEX_WORKBENCH_HOST`: a host name under which a browser reaches this machine,
  e.g. the name a tunnel exposes: the previews answer to it on their ports
  (see [Ports and the token](#ports-and-the-token)), and a direct viewer URL
  on it is printed too.
- `LATEX_WORKBENCH_ALLOWED_HOSTS`: more names the previews answer to, separated by
  commas: a name alone on their ports, `name:port` on that port only, e.g.
  `paper.example.org:443` for a reverse proxy on this machine, or
  `localhost:8100` for a port forwarded to another number.
- `LATEX_WORKBENCH_LOCAL`: `1` to turn local mode on, `0` to turn it off (overrides
  the OS default; `--local` and `--token` take precedence over it). Use in a VS
  Code task's `options.env` to pin either mode. Never allowed in shared mode or
  with `LATEX_WORKBENCH_HOST`/`LATEX_WORKBENCH_ALLOWED_HOSTS`.
- `LATEX_WORKBENCH_PORT`: the hub's port (see [Ports and the token](#ports-and-the-token)).
- `LATEX_WORKBENCH_STATE`: the state folder (default `~/.config/latex-workbench`, or
  `~/.config/latex-live` while only that one exists: see [Ports and the token](#ports-and-the-token)).
- `LATEX_WORKBENCH_IMAGE`: the TeX Live image that TeX runs in (default
  `docker.io/minidocks/texlive:2024-full`), e.g. a smaller one that has what
  your papers use.

## Keeping the image

Some shared machines run a daily `podman system prune -a`, which removes every
image no container is using. A container that only sleeps keeps the TeX Live
image in use. With systemd and lingering on (`loginctl show-user $USER -p
Linger`), put this in `~/.config/containers/systemd/latex-workbench-texlive.container`:

```ini
[Container]
Image=docker.io/minidocks/texlive:2024-full
ContainerName=latex-workbench-texlive
Exec=sleep infinity
Network=none
RunInit=true
Pull=missing

[Service]
Restart=always
RestartSec=60

[Install]
WantedBy=default.target
```

Then run `systemctl --user daemon-reload && systemctl --user start
latex-workbench-texlive`. It starts again at boot and pulls the image if it is
missing. The container's name is yours to choose: one set up before 0.5.0 as
`latex-live-texlive` keeps working as it is.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| ⚠ TeX image missing in the viewer, or `is not pulled` in the task output | Pull the image (step 2). No restart is needed. If it keeps disappearing, a cleanup job is probably pruning unused podman images (`podman system prune -a`). See [Keeping the image](#keeping-the-image). |
| `already running for <doc>.tex` | Another instance builds that document, e.g. from another VS Code window, and still answers. It prints that instance's URL; `--replace` (which the VS Code task in step 4 passes) stops it and runs here instead. `http://localhost:44100/papers` lists every running preview. |
| "restart to update" in the viewer | latex-workbench changed on disk (e.g. after a pull) since the task started. Restart the task, then reload. |
| 403 in the browser | Open the full URL with `?t=` once. The token is in the state folder's `token` file (`~/.config/latex-workbench/token`, or `~/.config/latex-live/token` from before 0.5.0). |
| 403 `this preview does not answer to <name>` | The browser reaches the preview under a name or port it doesn't answer to (see [Ports and the token](#ports-and-the-token)): forward the port to the same number, or add the name to `LATEX_WORKBENCH_HOST` or `LATEX_WORKBENCH_ALLOWED_HOSTS` in the task's `options.env`, and restart the task. |
| Stopping the task leaves latexmk running | Your `python3` may be a wrapper that doesn't pass signals on. Use the interpreter itself, e.g. `/usr/bin/python3`. |
| Double-click opens the browser editor, not VS Code | latex-workbench runs outside a VS Code terminal, so `code` can't reach the window. Start it with the VS Code task, or set `LATEX_WORKBENCH_EDITOR`. |
| Double-click does nothing, or says the image is not pulled | Without a `synctex` on the host, SyncTeX runs in the image: pull it (step 2). |
| `port 44100 is taken, so the hub waits for it` | Another program holds 44100, or, if the message says it is among the ports for outgoing connections, a connection may hold it for a while. Move latex-workbench for good with `echo 28100 > ~/.config/latex-workbench/port` (in `~/.config/latex-live` if that is your state folder) (or the port the message suggests; every preview reads it; the previews' own ports follow, from 28101), restart the preview tasks, and update the ports in step 5. Meanwhile each viewer works on its preview's own port, which the task prints; forward that port by hand. |
| Every `localhost:44100/p/...` viewer hangs | The preview serving the hub is paused (Ctrl+Z in its terminal: run `fg` there) or stuck. Starting a preview of another document (or with `--replace`) replaces a stuck one after about 10 s. |
| `no free port in 44101-44110` | Too many previews: stop old ones (`pgrep -af /live.py` on Linux; `pgrep -fl /live.py` on macOS). |
| Viewer shows an old PDF with a red banner | The last build failed and the previous PDF was kept. Click the error to open it. |
| `=== latex-workbench: this pass ran without the warm standby: ...` (or `no warm standby ...`) | Nothing to fix: that pass ran normally, as without the standby, and the line says why. Typical reasons are a change to the preamble or to a file it reads (the standby is then rebuilt and checked) and a new file in the paper, such as the first build's `<doc>.pdf`. Set `LATEX_WORKBENCH_STANDBY=0` to turn the standby off. |
