# Shared mode

Shared mode gives coauthors who don't run LaTeX themselves the live preview of
your paper, in their own browsers. They open one link and read the PDF, write
notes as themselves (with their own note macro), and, if they are editors,
edit the LaTeX beside the PDF. Each can download the paper as built, without
its notes, or with its notes in the margin or as PDF comments. The preview runs on a separate copy
of the paper (a git worktree on its own branch) and can commit each person's
edits to git as theirs, for you to merge.

A shared instance is a `latex-workbench` run (or a checkout's `live.py`) with `LATEX_WORKBENCH_USERS` set to a users
file. It needs rootless podman and the TeX Live image, so set up
[your own previews](setup.md) first.

- [Roles](#roles)
- [How coauthors reach it](#how-coauthors-reach-it)
- [Setting it up](#setting-it-up)
- [The users file](#the-users-file)
- [Settings](#settings)
- [Security model](#security-model)
- [Known gaps](#known-gaps)

## Roles

Each person in the users file has one role, and each role may do what the ones
before it may:

- **viewer:** reads the PDF, the notes it shows and the outline, and downloads
  the PDF: with its notes, without them, or with them in the margin or as
  PDF comments;
- **commenter:** also writes notes, as their own note macro and in plain text;
  edits and deletes only their own notes, and replies to and resolves anyone's;
- **editor:** also edits the sources in the browser (notes too, as LaTeX) and
  searches them (for the text as typed, never as a regular expression), rebuilds (the coauthors together at most every 20 seconds), sees the
  pre-submission checks and the build's error messages and log, and compares with
  earlier commits of the copy's branch (the diff, and the change highlights
  against the last commit or push); uses the Refs tab (the bibliography, with
  online lookups only if you turn them on: `LATEX_WORKBENCH_LOOKUPS`); sees who else
  has the paper open, by name, and which file and line each is on (the other
  editors and the owner, who see the same of them); uses the Files tab:
  makes source files, uploads figures (at most 100 MB a day each), and renames
  and removes the document's sources and figures; and uses the History tab: the
  commits of the copy's branch that changed the paper's files, by author, what
  each changed, and restoring a source as one left it;
- **owner:** everything a preview of your own allows (the arXiv package
  too), except switching to another document: a shared instance serves one.

Viewers and commenters see the current PDF and what it shows, nothing more:

- the notes the PDF shows (not those in `\iffalse` or a switch that is off,
  nor any while `\todotxt` hides them, and none until the PDF has been
  built since the instance started or the sources last changed). This needs a
  `\todotxt` of one argument made with `\newcommand`, `\def`,
  `\DeclareRobustCommand` or `\NewDocumentCommand` (with one `m` argument;
  `\DeclareDocumentCommand` and `\NewExpandableDocumentCommand` too); with any
  other (one with an optional argument, say), they see no notes at all.
  [Declared note macros](viewer.md#notes) get the same guarantee, each on its
  own: one redefined to drop its argument, or with an optional one, shows
  them none of its notes;
- whether the build failed and how many errors it had, not the messages, which
  quote the sources;
- the figures without their labels and source lines, and not the list of
  figure files, which marks changed figures;
- forward search only to the notes they see, and SyncTeX's lines without the
  names of files the source pane doesn't open;
- not who else has the paper open, and no one sees that they do.

The earlier versions (the baselines and the diff) are for editors and the
owner. The downloads with notes in the margin and as comments show every note
outside a false branch, even while `\todotxt` hides them in the PDF.

A badge in the top bar shows each person their name and role. Double-clicking
the PDF opens the source pane at that line for editors; for viewers and
commenters, it just selects a word, as anywhere else. The first time a coauthor opens the preview, a short welcome guide for
their role explains the live PDF, commenting, editing, finding your way, the
downloads, and where their changes go; "Welcome guide" in the ⋯ menu reopens
it.

## How coauthors reach it

The instance answers only connections from this machine, at most 64 at a
time. Coauthors reach it in one of two ways:

- through an authenticating reverse proxy on this machine, which names each
  signed-in user in a request header (Linux only);
- with a personal link each, through a reverse proxy or tunnel on this machine
  that doesn't sign anyone in.

## Setting it up

An agent can do these steps once the person has said who gets which role and
how coauthors reach the machine.

### 0. Check podman's limits

Every TeX run of a shared instance is a container with memory and CPU limits,
which rootless podman can set only with cgroup v2 and those controllers
delegated to your user. It runs as your own user inside the container, which
needs subordinate uids for your user (a line for you in `/etc/subuid` and
`/etc/subgid`, as rootless podman usually has). This prints `ok` where they
work:

```bash
podman run --rm --pull=never --network=none --userns=keep-id --read-only \
  --memory=4g --memory-swap=4g --cpus=2 --entrypoint= \
  docker.io/minidocks/texlive:2024-full true && echo ok
```

- If it fails over cgroups, ask an administrator to delegate the `memory` and
  `cpu` controllers to user sessions (systemd's `Delegate=` for `user@.service`).
- The first run takes a while (half a minute or more): podman makes a copy of
  the image's files for your user's mapping, about 3.5 GB more disk, once for
  each version of the image. Running this check makes that copy now rather
  than in the first build.

### 1. Make a separate copy of the paper

From your paper's checkout, add a git worktree on a branch of its own:

```bash
git worktree add -b shared ../paper-shared
```

Run the shared instance there, never in your own checkout:

- coauthors' saves and notes land in the copy, so they never touch your
  working tree or your uncommitted work;
- the LaTeX that editors write can read any file in the copy (see
  [Security model](#security-model)), and a worktree holds only the branch's
  files: git's own folder, with your remotes' settings, stays outside it;
- with `LATEX_WORKBENCH_COMMIT=1`, each person's edits become commits on `shared`,
  authored by them, which you merge like any other branch (step 6): their
  saves and notes, and the files they make, upload, rename or remove in the
  Files tab (but those that git ignores).

Editors can compare with any commit that the copy's branch builds on, and see
its changes and authors in the History tab, so its whole history (in the paper's
folder) is part of what you share. Share a branch whose history you are
happy to show (e.g. one squashed commit on top of what you would publish).

While it runs, leave the copy's files to latex-workbench: a commit takes whole
files, so a change you made there by hand would go in as a coauthor's. Edit
in your own checkout and merge (step 6), or in the shared viewer as the
owner.

### 2. Write the users file

Put it outside the copy, e.g. `~/.config/latex-workbench-shared/users.json` (after
`mkdir -m 700 ~/.config/latex-workbench-shared`), in the format of
[The users file](#the-users-file), and keep it private (`chmod 600`;
latex-workbench warns while others can read it).

- **Names:** each key is the name the proxy signs that person in as, exactly.
  With personal links only, any short name will do.
- **Yourself:** add yourself with role `owner`. Through the proxy you are then
  the owner, and your name and email commit coauthors' edits.
- **Roles:** give each person the least role they need, and treat editors as
  trusted coauthors (see [Security model](#security-model)).
- **Note macros:** `macro` must be a note macro that the paper defines, the
  way it defines the others, e.g. `\newcommand{\cy}[1]{\todotxt{[CY: #1]}}`
  (or [declared](viewer.md#notes)).
  Add the missing ones to the paper, in the copy too, before you start the
  instance. Without one, a coauthor can read but is told "your note macro \cy
  is not defined in the paper" when commenting.
- **Personal links:** give each such person a `token`. This puts one in the
  file without printing it:

  ```bash
  python3 - ~/.config/latex-workbench-shared/users.json cy <<'EOF'
  import json, secrets, sys
  path, user = sys.argv[1:]
  with open(path) as f:
      data = json.load(f)
  data["users"][user]["token"] = secrets.token_urlsafe(18)
  with open(path, "w") as f:
      json.dump(data, f, indent=2)
  EOF
  ```

  Their link is the public URL followed by `/?t=` and their token. Send it
  privately: anyone with the link is that person. Deleting the token ends that
  access at once.

### 3. Run it

From the copy's paper folder (the same subfolder as in your checkout, if the
paper isn't at the top of the repository), on a free port outside the ones
your own previews use (44100–44110, or the same block from the number in
the `port` file of their state folder, if you moved them), e.g. 44120. `--port` is
required: the instance serves exactly that port, never the hub.

Behind an authenticating proxy that names the user in a header:

```bash
LATEX_WORKBENCH_USERS=~/.config/latex-workbench-shared/users.json \
LATEX_WORKBENCH_STATE=~/.config/latex-workbench-shared \
LATEX_WORKBENCH_PUBLIC_URL=https://paper.example.org \
LATEX_WORKBENCH_IDENTITY_HEADER=x-remote-user \
LATEX_WORKBENCH_PROXY_HOST=proxy.internal \
LATEX_WORKBENCH_PROXY_UID=0 \
LATEX_WORKBENCH_COMMIT=1 \
latex-workbench --port 44120 --no-open
```

- Point the proxy at `http://127.0.0.1:44120` (or `[::1]:44120`), and have it
  replace any copy of the header that a browser sends.
- `LATEX_WORKBENCH_PUBLIC_URL` is the address coauthors open, as their browsers
  send it: scheme, host, and the port unless it is the default one.
- `LATEX_WORKBENCH_PROXY_HOST` is the `Host` header the proxy sends to latex-workbench,
  often a backend name rather than the public one.
- `LATEX_WORKBENCH_PROXY_UID` is the uid the proxy runs as (`ps -o uid= -p <its
  pid>`; 0 for root).

With personal links only, leave out the three proxy settings:

```bash
LATEX_WORKBENCH_USERS=~/.config/latex-workbench-shared/users.json \
LATEX_WORKBENCH_STATE=~/.config/latex-workbench-shared \
LATEX_WORKBENCH_PUBLIC_URL=https://paper.example.org \
LATEX_WORKBENCH_COMMIT=1 \
latex-workbench --port 44120 --no-open
```

(From a checkout, run `python3 ~/.local/share/latex-workbench/live.py` in place
of `latex-workbench`.)

The reverse proxy or tunnel must run on this machine too, and pass the
browser's `Host` header on; if it sends another one, set
`LATEX_WORKBENCH_PROXY_HOST` to that.

The instance refuses to start without a state folder of its own
(`LATEX_WORKBENCH_STATE`, not your previews' one), with `LATEX_WORKBENCH_IDENTITY_HEADER`
but without `LATEX_WORKBENCH_PROXY_UID` or off Linux, with `--host-tex`, or without
podman.

Expected output, in order:

1. Warnings, if any, about weak settings, e.g. a users file that others can
   read. Fix what they name.
2. `=== latex-workbench: shared with the users in <users file>: <public URL>/ ...`,
   the link for coauthors.
3. `=== latex-workbench: on this machine: http://localhost:44120/ ...`: your own
   link on this machine, without its token, which is in the `token` file it
   names (step 4 uses it).
4. `=== latex-workbench: each user's edits are committed as theirs after 60 s of quiet (LATEX_WORKBENCH_COMMIT)`
5. `=== latex-workbench <version>: building <doc>.tex`
6. `=== latex-workbench: TeX Live 2024 (podman), confined, each run in a container of its own`
   (with `LATEX_WORKBENCH_IMAGE`, the image's name)
7. `=== latex-workbench: published <doc>.pdf at <time>` once the first build is
   done, and again after each later one (no latexmk output: a shared instance
   runs the TeX tools itself).

### 4. Check it

Without printing a token. As the owner, with this instance's token:

```bash
TOKEN=$(cat ~/.config/latex-workbench-shared/token)
curl -s -b "latex_live=$TOKEN" http://127.0.0.1:44120/me | grep -o '"role": "[a-z]*"'   # "role": "owner"
```

As a coauthor, the way the proxy asks:

```bash
curl -s -H 'Host: proxy.internal' -H 'x-remote-user: ben' http://127.0.0.1:44120/me | grep -o '"role": "[a-z]*"'   # "role": "editor"
```

With `LATEX_WORKBENCH_PROXY_UID` set, the second prints nothing (it gets a 403)
unless you run it as the proxy's user: that setting keeps other users of the
machine from signing in as anyone. Then open the public URL in a browser, as
a coauthor would: the badge in the top bar shows their name and role. Use the public
URL for your own visits too: your browser keeps one latex-workbench cookie per host
name, whatever the port, so the local link would replace the cookie your own
previews use on `localhost`.

### 5. Keep it running

A systemd user service keeps it running, restarting it whenever it exits. (One
set up before 0.5.0, such as `latex-live-shared` with `LATEX_LIVE_*` settings and
`live.py` from a `latex-live` checkout, keeps working as it is: the old names of
the settings still work.) Put
this in `~/.config/systemd/user/latex-workbench-shared.service`, with your paths
and the settings of step 3 (`%h` is your home folder; systemd doesn't expand
`~`):

```ini
[Unit]
Description=latex-workbench shared preview

[Service]
WorkingDirectory=%h/papers/paper-shared
Environment=LATEX_WORKBENCH_USERS=%h/.config/latex-workbench-shared/users.json
Environment=LATEX_WORKBENCH_STATE=%h/.config/latex-workbench-shared
Environment=LATEX_WORKBENCH_PUBLIC_URL=https://paper.example.org
Environment=LATEX_WORKBENCH_IDENTITY_HEADER=x-remote-user
Environment=LATEX_WORKBENCH_PROXY_HOST=proxy.internal
Environment=LATEX_WORKBENCH_PROXY_UID=0
Environment=LATEX_WORKBENCH_COMMIT=1
ExecStart=%h/.local/bin/latex-workbench --port 44120 --no-open
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
```

Then run `systemctl --user daemon-reload && systemctl --user enable --now
latex-workbench-shared`.

- From a checkout, the command is `ExecStart=/usr/bin/python3
  %h/.local/share/latex-workbench/live.py --port 44120 --no-open`.
- If `podman` is outside the `PATH` that `systemctl --user show-environment`
  shows, add an `Environment=PATH=...` line.
- With lingering on (see [Keeping the image](setup.md#keeping-the-image)), it
  keeps running after you log out, and starts at boot.
- `journalctl --user -u latex-workbench-shared` shows its output. It prints no
  token, but names the users file and the state folder.
- `systemctl --user stop latex-workbench-shared` commits pending edits before the
  instance stops. After updating latex-workbench, use `restart` instead of `stop`.

### 6. Bring the changes back

Coauthors' edits collect on the `shared` branch: with `LATEX_WORKBENCH_COMMIT=1`,
as commits by them, once each one pauses, and when the instance stops. In
your own checkout, review and merge them like any other branch:

```bash
git log --format='%an: %s' ..shared   # what coauthors changed
git merge shared
```

Without `LATEX_WORKBENCH_COMMIT`, commit their edits in the copy yourself first.

To bring your newer work into the copy, stop the instance, merge your branch
(`main` here) into the copy, and start it again:

```bash
systemctl --user stop latex-workbench-shared   # commits pending edits first
git -C ~/papers/paper-shared merge main
systemctl --user start latex-workbench-shared
```

Open viewers wait meanwhile and reconnect. Edits that weren't saved yet are
saved then, merged with your changes.

## The users file

The users file is JSON, readable only by you (mode 0600). It is read again
whenever it changes, so adding or removing someone needs no restart; while an
edit leaves it broken, the last good version stays, and the output says why.

```json
{
  "users": {
    "ada": {"name": "Ada Example", "email": "ada@example.org", "macro": "ad", "role": "owner"},
    "ben": {"name": "Ben Example", "email": "ben@example.org", "macro": "be", "role": "editor"},
    "cy": {"name": "Cy Example", "email": "cy@example.org", "macro": "cy", "role": "commenter", "token": "<personal-link secret>"},
    "dee": {"role": "viewer"}
  }
}
```

- **Key:** the name the proxy signs the person in as (up to 64 letters,
  digits, `.`, `_`, `@` and `-`), matched exactly.
- **`role`:** `viewer`, `commenter`, `editor` or `owner`; the only field
  required.
- **`macro`:** their note macro, without the backslash. It must be one of the
  paper's note macros; without one, they can read but not comment.
- **`name`, `email`:** how the viewer names them, and the author of their
  commits (`LATEX_WORKBENCH_COMMIT`).
- **`token`:** the secret of a personal link, for someone who doesn't come
  through an authenticating proxy: 16 to 128 letters, digits, `-` and `_`,
  e.g. from Python's `secrets.token_urlsafe(18)`. Their link is the public URL
  followed by `/?t=` and the token.

Two people can't share a macro or a token.

## Settings

A shared instance reads these environment variables, beside those in
[setup.md](setup.md#environment-variables) (`LATEX_WORKBENCH_HOST` doesn't apply:
it answers this machine only; `LATEX_WORKBENCH_ALLOWED_HOSTS` does, e.g. for a
tunnel that sends another `Host`).

- `LATEX_WORKBENCH_USERS`: the users file, which turns on shared mode, e.g.
  `~/.config/latex-workbench-shared/users.json`.
- `LATEX_WORKBENCH_STATE`: a state folder of its own, e.g.
  `~/.config/latex-workbench-shared`, for its own owner token (the `token` file
  there) and no place on the hub of your own previews. Required; the default
  folder is refused, since there it would share your previews' token.
- `LATEX_WORKBENCH_PUBLIC_URL`: the origin that coauthors' browsers use (scheme,
  host and port, no path), e.g. `https://paper.example.org`. Notes, saves and
  other actions are accepted only from pages there, and it is the link the
  instance prints. Without it, coauthors who come through a proxy can read but
  not comment or edit.
- `LATEX_WORKBENCH_IDENTITY_HEADER`: the header in which an authenticating reverse
  proxy names the signed-in user, e.g. `x-remote-user`. Without it, coauthors
  use personal links.
- `LATEX_WORKBENCH_PROXY_HOST`: the exact `Host` header that the proxy sends (`host`
  or `host:port`), e.g. `proxy.internal`. The identity header counts only on
  requests with this Host.
- `LATEX_WORKBENCH_PROXY_UID`: the user id the proxy runs as, e.g. `0`. The identity
  header then counts only on connections from that user's processes. Required
  with `LATEX_WORKBENCH_IDENTITY_HEADER`.
- `LATEX_WORKBENCH_COMMIT`: `1` commits each person's saves and notes to git as
  theirs (with the owner as committer) once they pause. It has no effect
  outside shared mode.
- `LATEX_WORKBENCH_COMMIT_IDLE`: the seconds of quiet after a person's last edit
  before it is committed (default 60).
- `LATEX_WORKBENCH_BUILD_LIMIT`: the most disk space the build folder may take, in
  MB (default 2048). Past it, the build is stopped and the build folder
  emptied, and the viewer says so.
- `LATEX_WORKBENCH_LOOKUPS`: `1` lets editors look up references online in the Refs
  tab (see [Online lookups](#security-model) below). Off by default here.

## Security model

Coauthors who may edit write the LaTeX that this machine compiles, so a shared
instance treats the paper and everything TeX writes as theirs.

- **This machine only.** It drops connections from other machines without
  answering, and serves exactly `--port`, never the hub of your own previews.
  Its pages can't be framed by another site, and run only latex-workbench's own
  scripts.
- **Requests at once.** A connection must send its request line and headers
  within 10 seconds. Each coauthor may have 32 requests in progress at once
  (the viewer's own files aside), and 2 of those that may start a program
  (SyncTeX lookups, forward search, the commit lists and a commit's diff, a
  note); past that, the instance answers "too many requests" at once, so one
  coauthor's browser or script can't hold the others' connections or the
  SyncTeX slots. Your own requests are never refused this way.
- **The identity header counts only from the proxy.** Any program on this
  machine can connect to the port and send that header, so latex-workbench trusts
  it only as exactly one header, with the `Host` in `LATEX_WORKBENCH_PROXY_HOST`,
  and from a process of the user in `LATEX_WORKBENCH_PROXY_UID` (which only Linux
  can check: elsewhere the instance refuses the header). Requests that carry it
  ignore tokens and cookies.
- **Host and Origin.** The instance answers only to loopback names on its own
  port, the public URL's host, the proxy's `Host` and the names in
  `LATEX_WORKBENCH_ALLOWED_HOSTS`, so a web page can't reach it under another name
  (DNS rebinding). Every POST counts only when the browser's `Origin` is
  `LATEX_WORKBENCH_PUBLIC_URL` (or a loopback page on the instance's own port, for a
  loopback address), so another site, or another program's page on this
  machine, can't act through a coauthor's browser. Both are checked before a
  POST's body is read. Nothing acts or starts a build on a GET: the downloads
  built on request and the change-highlight baselines start only with such a
  POST, each at most once per build of the paper and one at a time, however
  many ask.
- **Editors are trusted coauthors.** An editor can change the paper's `.tex`,
  `.bib`, `.sty` and `.cls` files, in effect any such file in the copy (an
  `\input` adds one to the paper). The LaTeX they write can read any file below
  the copy's paper folder and typeset it. Keep nothing in the copy that they
  shouldn't see. Commenters write plain text only, up to 2,000 characters a
  note, and no note grows a file past the 4 MB the editor opens (History's
  restore still puts back one that grew past it). The browser editor and the
  notes read and write a file only as it was checked: a folder or file that
  something on this machine swaps for a link meanwhile is not followed.
- **The Files tab** shows a coauthor the document's files only: the sources the
  editor opens, and the figures its last build read or that were added through
  the Files tab (yours too, once the document includes them). Uploads are
  figures only, up to 10 MB each, 100 MB a day per coauthor, and 250 MB and
  400 figures for the whole paper (a MB is 1,000,000 bytes); the sources
  added there hold at most 20 MB in all, and each coauthor writes at most 100 MB of changes to the sources a
  day (saves, notes, entries added in the Refs tab, new files, restores: a day of
  editing takes a small part of that), so the copy and its history stay
  bounded; nothing is written over a file that is there, into the build folder,
  or through a link.
- **No latexmk.** latexmk is a Perl program on the host that reads the files
  TeX writes, and it passes the bibliography names in the `.aux` to a shell, so
  a crafted name would run a command here. live.py itself watches the paper's
  files and runs pdflatex, and bibtex, biber or makeindex where the paper uses
  them, with fixed arguments, as latexmk would (up to six passes, until the
  references settle). A tool that failed runs again on every build until it
  succeeds, and its log's last lines are in the build's errors. It also watches
  the bibliographies and styles that the `.aux` or `.bcf` names (in any
  folder), and files a build missed or that an `\input` or `\include` names
  before they exist. Saves in a row make one build: one starts once the files
  have been quiet for a second (at most 10 seconds after the first change), and
  never within 2 seconds of the last. Other tools that a paper's own
  `latexmkrc` would add (makeglossaries, say) don't run, and a `latexmkrc` in
  the paper is not read.
- **Every TeX run is confined.** Each run is a container of its own from the
  TeX Live image, never the host's TeX: pdflatex, bibtex, biber, makeindex,
  the downloads, the baselines, latexdiff and SyncTeX. A container has no
  network, no capabilities, no new privileges, no shell escape, at most 4 GB
  of memory and no swap beyond it, 2 CPUs, 512 processes, files of 1 GB, and
  10 minutes (or its caller's shorter deadline). It runs as your own user, not
  as root: the container's root is a subordinate uid of yours, not you. Its
  root file system is read-only, with a 512 MB `/tmp` (counted in its memory)
  for what TeX caches, such as the bitmap fonts it makes, and podman's default
  seccomp filter stays on. SELinux labelling is off for these containers
  (`label=disable`): on an SELinux host, the container could not read the
  paper otherwise. The paper folder is mounted read-only, with only the build
  folder writable and the paper's dot entries at any depth (`.git`, whose
  config may hold a remote's credentials, `.env`, `chapters/.private/`, ...)
  hidden. A paper with a dot entry whose name holds a newline, `:` or `,`, or
  with more than 1000 dot entries, doesn't build. TeX opens files only below
  the paper folder and in its own tree (`openin_any=p`), and writes only into
  the build folder (`openout_any=p`). Builds and downloads share three
  container slots, and the live build has one of its own. A rebuild stops the
  run in progress, its containers too, and so does stopping the instance.
- **The build folder is the coauthors'.** TeX can write any file there, so the
  instance keeps the build's state, its errors and what it published in memory
  rather than reading them back, serves the PDF without following links, reads
  the files there (the `.aux` files and the ones they name, file lists,
  SyncTeX, logs, JSON) only within the folder, without links, and up to a
  bound, copies none of them through a link (for the downloads, the diff, the
  baselines and the notes-free pass), and never sends its token to a port that a file there names. The
  messages of downloads, diffs and baselines that fail, and the build's log that
  editors read, name the paper's files relative to it, never the server's
  folders. The build
  folder may grow to `LATEX_WORKBENCH_BUILD_LIMIT`, checked every second (with
  `--no-build` too); past it, it is emptied but for the instance's own lock
  file, and the build tried again a few times.
- **Host tools.** The pre-submission checks read the PDF with poppler's tools
  on the host (the image has none), under time and memory limits, so only
  editors and the owner can run them.
- **Online lookups.** A shared instance sends nothing out unless you set
  `LATEX_WORKBENCH_LOOKUPS=1`. Then an editor's click in the Refs tab can look up an
  arXiv ID on export.arxiv.org or a DOI on api.crossref.org, and *Check* sends
  the titles and DOIs of up to 30 cited entries to api.crossref.org, so turn it
  on only for papers whose references may be seen there (not, say, unpublished
  work under blind review). The requests go over HTTPS to those two hosts only
  (redirects too), at most two at once, one a second to Crossref and one every
  three seconds to arXiv, each with a time limit; what they answer goes into
  the `.bib` file as plain text. Without the setting, the Refs tab still lists, counts and inserts citations and adds
  pasted BibTeX.
- **Agent plugins.** A shared instance never runs an [agent
  plugin](agent-plugins.md), whatever `LATEX_WORKBENCH_AGENT_CMD` says, not even for
  the owner.
- **Links and tokens.** Shared mode never runs in local mode (`--local` and
  `LATEX_WORKBENCH_LOCAL=1` are refused). Anyone with a personal link is that person: send links
  privately, and delete a token to end that access. The instance's owner token
  (in `$LATEX_WORKBENCH_STATE`) opens everything: keep it to yourself; if others can
  read its file, the instance makes it private at the start and says so. The
  instance prints no token.
- **Sessions.** A link's token is exchanged for a sign-in cookie that is never
  the token itself: a new one each time the link is opened, signed with the
  token, so it stops working as soon as the token changes or is deleted, and
  after a year (each day of use renews it). *Sign out* in the ⋯ menu makes the
  browser forget it; coauthors whom the proxy signs in have nothing to sign
  out of there.

## Known gaps

- **No podman, no shared mode.** It needs rootless podman and the TeX Live
  image, and never falls back to the host's TeX, so it doesn't run where there
  is no podman (e.g. a Mac with MacTeX only). Its containers' memory and CPU
  limits need cgroup v2 with those controllers delegated to your user
  ([step 0](#0-check-podmans-limits)).
- **The identity header is Linux only.** `LATEX_WORKBENCH_PROXY_UID` looks the
  connection's user up in Linux's `/proc/net`; elsewhere, coauthors use
  personal links.
- **A killed server** (`kill -9`) can't stop its containers; each still stops
  itself after 10 minutes.
- **Connections can still run out.** The instance takes 64 connections at
  once. Anything that reaches the port (the proxy, a tunnel, a program on this
  machine) can open that many and hold each for up to 10 seconds before
  sending a request, without signing in, and keep doing so: meanwhile, others
  can't connect. The per-coauthor limits only apply once someone is signed in.
- **No hard disk quota.** The build folder's size is checked every second,
  not enforced by the file system, so a build can pass
  `LATEX_WORKBENCH_BUILD_LIMIT` by what TeX writes in that second before it is
  stopped.
- **Only pdflatex, bibtex, biber and makeindex.** Tools that a paper's own
  `latexmkrc` would add (makeglossaries, say) don't run in shared builds.
- **poppler on the host.** The pre-submission checks read the PDF with
  poppler's tools on the host, not in a container (the image has none), so only
  editors and the owner can run them, under time and memory limits.
- **Signing out forgets, it doesn't revoke.** *Sign out* removes the cookie
  from that browser; a copy of the cookie taken from it would keep working
  until its token changes. To end every sign-in of a personal link, give the
  person a new token; for your own, delete the state folder's `token` file and
  restart the instance.
- **No real-time co-editing.** Edits reach others when they are saved, a
  moment after typing stops; each save is merged with what others saved
  meanwhile, and edits to the same lines become a conflict to settle.
