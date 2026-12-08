"""`latex-workbench init [FOLDER]`: what docs/setup.md has one write by hand for VS Code. The tasks that start a preview
when the folder opens (or with Cmd/Ctrl+Shift+B) and show the editor's line in it, in FOLDER/.vscode/tasks.json, which
git is then told to ignore (the checkout's info/exclude); and the forward-search key, in the user's keybindings.json of
each VS Code-like editor on this machine (VS Code has no keys of a folder's own; on a remote machine, they are on the
laptop: printed then). It replaces no file and adds no key without asking (or --force), and says what it did."""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys

PREVIEW, FORWARD = "LaTeX: live preview", "LaTeX: show line in PDF"  # (the tasks' labels: the key runs the second by its)
EDITORS = ("Code", "Code - Insiders", "Cursor", "VSCodium")  # (the names of their folders of user settings)

TASKS = """{
  // latex-workbench (written by `latex-workbench init`): the preview starts when this folder opens, or with
  // Cmd/Ctrl+Shift+B; "LaTeX: show line in PDF" shows the editor's line in it. See docs/setup.md.
  "version": "2.0.0",
  "tasks": [
    {
      "label": PREVIEW_LABEL,
      "type": "shell",
      // --replace: take over an instance already running for this document (say, one left in a terminal from before
      // VS Code reconnected), instead of reporting "already running".
      "command": PREVIEW_COMMAND,
      // Settings (docs/setup.md#environment-variables), e.g.:
      // "options": { "env": { "LATEX_WORKBENCH_ANON_TERMS": "\\\\bExample University\\\\b" } },
      "isBackground": true,
      "group": { "kind": "build", "isDefault": true },
      "runOptions": { "runOn": "folderOpen" },
      "presentation": { "reveal": "always", "panel": "dedicated", "clear": true },
      "problemMatcher": {
        "owner": "latex-workbench",
        "source": "LaTeX",
        "fileLocation": "absolute",
        "pattern": { "regexp": "^(/.+?):(\\\\d+): (error|warning|info): (.*)$", "file": 1, "line": 2, "severity": 3, "message": 4 },
        "background": { "activeBegin": true, "beginsPattern": "^Latexmk: Run number|^Rc files read", "endsPattern": "^=== Watching for updated files" }
      }
    },
    {
      "label": FORWARD_LABEL,
      "type": "process",
      "command": FORWARD_COMMAND,
      "args": FORWARD_ARGS,
      "presentation": { "reveal": "never", "echo": false, "focus": false, "panel": "shared", "showReuseMessage": false, "close": true },
      "problemMatcher": []
    }
  ]
}
"""


def say(message):
    print(f"latex-workbench init: {message}", flush=True)


def in_home(path):
    """path, under the home folder as ${env:HOME}/... (VS Code puts the home folder there), so that the tasks name it
    as the user would."""
    home = os.path.expanduser("~")
    return "${env:HOME}" + path[len(home):] if home != os.sep and (path + os.sep).startswith(home + os.sep) else path


def tasks_json(launcher, options=None):
    """The tasks.json for launcher: (the preview's command line, forward search's), each a list (cli.launcher); with
    the preview task's options (its settings) if given."""
    preview, forward = ([in_home(part) if os.path.isabs(part) else part for part in line] for line in launcher)
    values = {"PREVIEW_LABEL": PREVIEW, "FORWARD_LABEL": FORWARD,
              "PREVIEW_COMMAND": " ".join(map(shlex.quote, [*preview, "--no-open", "--replace"])),
              "FORWARD_COMMAND": forward[0], "FORWARD_ARGS": [*forward[1:], "${file}", "${lineNumber}"]}
    text = re.sub(r"\b(PREVIEW|FORWARD)_(LABEL|COMMAND|ARGS)\b", lambda m: json.dumps(values[m.group(0)]), TASKS)
    if options:
        kept = ("      // Settings (docs/setup.md#environment-variables), kept from the tasks.json this one replaced:\n"
                f"      \"options\": {json.dumps(options)},\n")
        text = re.sub(r"      // Settings \(.*\n      // \"options\": .*\n", lambda m: kept, text)
    return text


def old_tasks(text):
    """The tasks of a tasks.json's text, as dicts ([] if it has none, or isn't JSON with comments)."""
    try:
        tasks = plain_json(text).get("tasks")
    except (ValueError, AttributeError):
        return []
    return [task for task in tasks if isinstance(task, dict)] if isinstance(tasks, list) else []


def preview_task(tasks):
    """The task among tasks that starts the preview: by its label, else the first background one that runs
    latex-workbench (or live.py), if any."""
    runs = lambda task: re.search(r"live\.py|latex-workbench|latex-live", json.dumps([task.get("command"), task.get("args")]))
    return next((task for task in tasks if task.get("label") == PREVIEW), None) \
        or next((task for task in tasks if task.get("isBackground") and runs(task)), None)


def write_file(path, text):
    """Write text to path whole (to the file it links to, for a link: it stays one)."""
    target = os.path.realpath(path)
    with open(target + ".tmp", "w") as f:
        f.write(text)
    os.replace(target + ".tmp", target)


def backup(path):
    """Copy path to a backup beside it that is not there yet (path.bak, path.bak2, ...): its name."""
    name, n = path + ".bak", 2
    while os.path.lexists(name):
        name, n = f"{path}.bak{n}", n + 1
    shutil.copy2(path, name)
    return name


def ask(question):
    """Whether the person at the terminal says yes (no, without one)."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return False
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def git(folder, *args):
    try:
        r = subprocess.run(["git", "-C", folder, *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def tracked(folder, name):
    return git(folder, "ls-files", "--error-unmatch", "--", name) is not None


def pattern(path):
    """A line of info/exclude that matches exactly path (relative to the top of the checkout): its wildcards and a
    trailing space escaped."""
    path = re.sub(r"([\\*?\[\]!#])", r"\\\1", path)
    return "/" + re.sub(r" +$", lambda m: "\\ " * len(m.group()), path)


def ignore(folder, names):
    """Have git ignore names (relative to folder) in folder's checkout, in its info/exclude unless it ignores them
    already; each said, once git says it does."""
    exclude, prefix = git(folder, "rev-parse", "--git-path", "info/exclude"), git(folder, "rev-parse", "--show-prefix")
    if exclude is None or prefix is None:
        return say("not in a git checkout, so there is nothing to tell git to ignore")
    exclude = os.path.join(folder, exclude)
    for name in names:
        if tracked(folder, name):
            say(f"{name} is in git already (ignoring it would change nothing): leave it out of your commits")
        elif git(folder, "check-ignore", "-q", "--", name) is not None:
            say(f"git ignores {name} already")
        else:
            os.makedirs(os.path.dirname(exclude), exist_ok=True)
            with open(exclude, "a+") as f:
                f.seek(0)
                last = f.read()[-1:]
                f.write(("\n" if last not in ("", "\n") else "") + pattern(prefix + name) + "\n")
            if git(folder, "check-ignore", "-q", "--", name) is not None:
                say(f"git ignores {name} now ({os.path.relpath(exclude, folder)})")
            else:
                say(f"added {name} to {os.path.relpath(exclude, folder)}, but git still doesn't ignore it: add it to"
                    " the paper's .gitignore, or leave it out of your commits")


def write_tasks(folder, launcher, force):
    """Write folder/.vscode/tasks.json; False if one that differs is there and is to stay."""
    path = os.path.join(folder, ".vscode", "tasks.json")
    try:
        with open(path) as f:
            old = f.read()
    except FileNotFoundError:
        old = None
    tasks = old_tasks(old or "")
    kept = preview_task(tasks)
    options = kept.get("options") if kept and isinstance(kept.get("options"), dict) else None
    text = tasks_json(launcher, options)
    names = [".vscode/tasks.json"]
    if old == text:
        say(".vscode/tasks.json has these tasks already")
    elif tracked(folder, names[0]) and not force:
        say(".vscode/tasks.json is in git: left as it is, since the tasks name this machine's paths and would go in your"
            " next commit (--force replaces it anyway, keeping it as tasks.json.bak; or add the tasks to it by hand:"
            " docs/setup.md, step 4)")
        return False
    elif old is None or force or ask(".vscode/tasks.json is there, with other contents: replace it (kept as tasks.json.bak)?"):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        saved = backup(path) if old is not None else None
        write_file(path, text)
        say(f"wrote .vscode/tasks.json: \"{PREVIEW}\" (starts when the folder opens) and \"{FORWARD}\""
            + (f" (the old one is {os.path.basename(saved)})" if saved else ""))
        if saved:
            names.append(".vscode/" + os.path.basename(saved))
            if options:
                env = sorted((options.get("env") or {}) if isinstance(options.get("env"), dict) else ())
                say("kept the old preview task's settings (options" + (f": {', '.join(env)}" if env else "") + ")")
            others = [str(task.get("label")) for task in tasks if task is not kept and task.get("label") not in (PREVIEW, FORWARD)]
            if others:
                say(f"the old file's other tasks ({', '.join(others)}) are in {os.path.basename(saved)}: add back those you want")
    else:
        say(".vscode/tasks.json is there, with other contents: left as it is (--force replaces it, keeping it as"
            " tasks.json.bak; or add the tasks to it by hand: docs/setup.md, step 4)")
        return False
    ignore(folder, names)
    return True


def code_positions(text):
    """The positions in a JSON-with-comments text (keybindings.json) of what isn't a comment or white space."""
    found, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            found.extend(range(i, min(j + 1, n)))
            i = j + 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            if not c.isspace():
                found.append(i)
            i += 1
    return found


def plain_json(text):
    """A JSON-with-comments text as JSON: no comments, no white space outside strings, no trailing comma."""
    code = "".join(text[i] for i in code_positions(text))
    return json.loads(re.sub(r",(?=[\]}])", "", code))


def with_key(text, entry):
    """keybindings.json's text with entry added at the end of its list, its comments kept; None if it isn't a list."""
    line = json.dumps(entry)
    if not text.strip():
        return f"[\n  {line}\n]\n"
    at = code_positions(text)
    if len(at) < 2 or text[at[0]] != "[" or text[at[-1]] != "]":
        return None
    last, close = at[-2], at[-1]
    head = text[:last + 1] + ("" if text[last] in "[," else ",")
    middle = text[last + 1:close]
    new = head + middle + ("" if middle.endswith("\n") else "\n") + f"  {line}\n" + text[close:]
    try:
        bindings = plain_json(new)
    except ValueError:
        return None
    return new if isinstance(bindings, list) and bindings and bindings[-1] == entry else None


def keybinding_files():
    """keybindings.json of each VS Code-like editor whose user settings are on this machine."""
    if sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return [os.path.join(base, editor, "User", "keybindings.json") for editor in EDITORS
            if os.path.isdir(os.path.join(base, editor, "User"))]


def add_key(force):
    """Add the forward-search key where an editor's user settings are; else say what to add. False if one is refused."""
    key = "cmd+alt+j" if sys.platform == "darwin" else "ctrl+alt+j"
    entry = {"key": key, "command": "workbench.action.tasks.runTask", "args": FORWARD, "when": "resourceExtname == .tex"}
    files = keybinding_files()
    if not files:
        other = {**entry, "key": "ctrl+alt+j" if key.startswith("cmd") else "cmd+alt+j"}
        say("VS Code's user settings are not on this machine (on a remote machine, they are on your laptop): for the"
            " forward-search key, add this to keybindings.json (Preferences: Open Keyboard Shortcuts (JSON)), with"
            f" cmd on a Mac:\n  {json.dumps(other if key.startswith('cmd') else entry)}")
        return True
    done = True
    for path in files:
        shown = in_home(path).replace("${env:HOME}", "~")
        try:
            with open(path) as f:
                text = f.read()
        except FileNotFoundError:
            text = ""
        try:
            keys = plain_json(text) if text.strip() else []
        except ValueError:
            keys = None
        if isinstance(keys, list) and any(isinstance(k, dict) and k.get("args") == FORWARD for k in keys):
            say(f"{shown} has a key for \"{FORWARD}\" already")
            continue
        new = with_key(text, entry)
        if new is None:
            say(f"{shown} isn't a list of keys this can add to: add this to it yourself:\n  {json.dumps(entry)}")
            done = False
        elif force or ask(f"Add the forward-search key ({key}) to {shown}?"):
            write_file(path, new)
            say(f"added the forward-search key ({key}) to {shown}")
        else:
            say(f"left {shown} as it is (--force adds the key); the line to add:\n  {json.dumps(entry)}")
            done = False
    return done


def main(argv, prog="latex-workbench init", launcher=None):
    ap = argparse.ArgumentParser(prog=prog, description="Write the VS Code tasks that start latex-workbench's preview when"
                                 " FOLDER opens and show the editor's line in it (FOLDER/.vscode/tasks.json, which git is"
                                 " told to ignore), and add the forward-search key to VS Code's keybindings.json.")
    ap.add_argument("folder", nargs="?", default=".", help="the folder you open in VS Code: the paper's (default: this one)")
    ap.add_argument("--force", action="store_true", help="replace a tasks.json with other contents (kept as tasks.json.bak),"
                    " and add the key without asking")
    ap.add_argument("--no-key", action="store_true", help="leave VS Code's keybindings.json alone")
    args = ap.parse_args(argv)
    folder = os.path.abspath(args.folder)
    if not os.path.isdir(folder):
        sys.exit(f"{prog}: {args.folder} is not a folder")
    ok = write_tasks(folder, launcher, args.force)
    ok = (args.no_key or add_key(args.force)) and ok
    say("next: open the folder in VS Code and allow its automatic task (docs/setup.md, step 5)")
    sys.exit(0 if ok else 1)
