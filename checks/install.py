"""Installing latex-workbench as a command (python3 check.py install): the wheel built from the checkout is
latex_workbench/ as it is (every file of it in git, tex-exec executable) and nothing else of the checkout (checks/,
docs/), with one command, latex-workbench; installed in a virtual environment of its own, with uv tool and with pipx
(from the checkout, into folders of their own), `latex-workbench --version` answers. The installed command runs a
preview on a scratch paper as `python .../live.py`, which previews recognise, that builds with the installed latexmkrc
and serves the installed viewer, and answers forward search; `latex-workbench init` (and, without installing,
`python3 latex_workbench/live.py init`) writes the VS Code tasks, has git ignore them,
adds the forward-search key to keybindings.json (keeping its comments), asks before replacing anything, and says what
it did. Without uv or pipx, latexmk or TeX, what needs them is skipped, and says so."""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
import zipfile

from .base import ENV, HERE, PACKAGE, PORT, fail, ok, wait_for
from .helpers import git, make_state, patched, put, read_bytes, read_text, texlive_image

INSTALL_PORT = PORT + 13  # (the hub of the installed command's preview: the warm standby's ports, free once preview's threads end)
WANTED = ("viewer.html", "viewer/main.js", "viewer/storage.js", "pdfjs/build/pdf.min.mjs", "pdfjs/LICENSE", "codemirror/view.js",
          "codemirror/LICENSE", "latexmkrc", "latex_report.py", "tex-exec", "VERSION", "standby.py", "live.py", "forward.py",
          "cli.py", "vscode.py")


def run(argv, env=None, cwd=None, timeout=600, stdin=subprocess.DEVNULL):
    return subprocess.run(argv, env=env or ENV, cwd=cwd, capture_output=True, text=True, timeout=timeout, stdin=stdin)


def version():
    return read_text(os.path.join(PACKAGE, "VERSION")).strip()


def build_wheel(out):
    """The wheel built from the checkout (uv build, else pip wheel), or None (with why, printed) if neither can."""
    os.makedirs(out)
    if shutil.which("uv"):
        r = run(["uv", "build", "--wheel", "-q", "-o", out, HERE])
    else:
        r = run([sys.executable, "-m", "pip", "wheel", "-q", "--no-deps", "-w", out, HERE])
    wheels = [os.path.join(out, n) for n in os.listdir(out) if n.endswith(".whl")]
    if r.returncode or len(wheels) != 1:
        if "hatchling" in r.stdout + r.stderr and re.search(r"(?i)network|connect|resolve|offline|index", r.stdout + r.stderr):
            print(f"skip: the wheel can't be built here (its build backend, hatchling, can't be fetched), so installing is not"
                  f" checked: {(r.stderr or r.stdout).strip().splitlines()[-1:]}", flush=True)
            return None
        fail(f"the wheel doesn't build from the checkout:\n{r.stdout}{r.stderr}")
    return wheels[0]


def wheel_checks(wheel):
    tracked = run(["git", "-C", HERE, "ls-files", "-s", "latex_workbench"]).stdout.splitlines()
    files = {line.split("\t", 1)[1] for line in tracked if not line.startswith("120000")}  # (not links: none in there)
    with zipfile.ZipFile(wheel) as z:
        infos = {i.filename: i for i in z.infolist()}
        entry_points = z.read(next(n for n in infos if n.endswith(".dist-info/entry_points.txt"))).decode()
    names = set(infos)
    package = {n for n in names if n.startswith("latex_workbench/")}
    others = sorted(n for n in names - package if ".dist-info/" not in n)
    missing = sorted((files - package) | {f"latex_workbench/{w}" for w in WANTED} - package) if tracked else ["(git ls-files failed)"]
    mode = infos["latex_workbench/tex-exec"].external_attr >> 16 if "latex_workbench/tex-exec" in infos else 0
    if missing or others or not mode & 0o111 or any("__pycache__" in n for n in names):
        fail(f"the wheel lacks {missing[:10]}, or holds more than latex_workbench/ ({others[:10]}), or tex-exec isn't"
             f" executable in it (mode {oct(mode)})")
    scripts = entry_points.split("[console_scripts]", 1)[-1].split("\n[", 1)[0].split("\n")
    if [line.strip() for line in scripts if line.strip()] != ["latex-workbench = latex_workbench.cli:main"]:
        fail(f"the wheel's commands: {entry_points}")
    ok(f"the wheel built from the checkout is latex_workbench/ as it is ({len(package)} files: every one in git, tex-exec"
       " executable), with one command, latex-workbench, and nothing else of the checkout")


def command_checks(bin_dir, how, package_dir=None):
    """bin_dir's latex-workbench answers --version, and there is no latex-live (its name before 0.5.0) beside it."""
    env = {**ENV, "PATH": bin_dir + os.pathsep + ENV.get("PATH", "")}
    new = run([os.path.join(bin_dir, "latex-workbench"), "--version"], env=env, timeout=60)
    want = f"latex-workbench {version()}"
    if new.returncode or new.stdout.strip() != want or new.stderr.strip():
        fail(f"{how}: latex-workbench --version: {new.returncode} {new.stdout!r} {new.stderr!r}, not {want!r}")
    if os.path.lexists(os.path.join(bin_dir, "latex-live")):
        fail(f"{how}: installed a latex-live command beside latex-workbench")
    if package_dir and not os.access(os.path.join(package_dir, "tex-exec"), os.X_OK):
        fail(f"{how}: the installed tex-exec is not executable")


def installed_package(venv):
    r = run([os.path.join(venv, "bin", "python"), "-I", "-c", "import latex_workbench, os; print(os.path.dirname(latex_workbench.__file__))"],
            timeout=60)  # (-I: not the checkout's, from the folder the checks run in)
    return r.stdout.strip()


def tool_checks(tmp):
    """uv tool and pipx install the checkout (a local path) into folders of their own; and uv tool install -e, whose
    command runs the checkout's own latex_workbench/ (how people follow main)."""
    done = []
    if shutil.which("uv"):
        env = {**ENV, "UV_TOOL_DIR": os.path.join(tmp, "uv-tools"), "UV_TOOL_BIN_DIR": os.path.join(tmp, "uv-bin")}
        r = run(["uv", "tool", "install", "-q", HERE], env=env)
        if r.returncode:
            fail(f"uv tool install of the checkout:\n{r.stdout}{r.stderr}")
        tools = os.path.join(tmp, "uv-tools", "latex-workbench")
        command_checks(env["UV_TOOL_BIN_DIR"], "uv tool install", installed_package(tools))
        env = {**ENV, "UV_TOOL_DIR": os.path.join(tmp, "uv-tools-e"), "UV_TOOL_BIN_DIR": os.path.join(tmp, "uv-bin-e")}
        r = run(["uv", "tool", "install", "-q", "-e", HERE], env=env)
        if r.returncode:
            fail(f"uv tool install -e of the checkout:\n{r.stdout}{r.stderr}")
        editable = installed_package(os.path.join(tmp, "uv-tools-e", "latex-workbench"))
        if os.path.realpath(editable or "/nonexistent") != os.path.realpath(PACKAGE):
            fail(f"uv tool install -e of the checkout runs {editable!r}, not the checkout's {PACKAGE}")
        command_checks(env["UV_TOOL_BIN_DIR"], "uv tool install -e", editable)
        done.append("uv tool, also -e")
    else:
        print("skip: no uv, so uv tool install is not checked", flush=True)
    pipx = [shutil.which("pipx")] if shutil.which("pipx") else ["uv", "tool", "run", "pipx"] if shutil.which("uv") else None
    if pipx:
        # (in a folder with a space in its name, as pipx's default on macOS is: the preview's process then runs the
        # interpreter itself, cli.main)
        env = {**ENV, "PIPX_HOME": os.path.join(tmp, "pipx home"), "PIPX_BIN_DIR": os.path.join(tmp, "pipx-bin"),
               "PIPX_MAN_DIR": os.path.join(tmp, "pipx-man")}
        r = run([*pipx, "install", HERE], env=env)
        if r.returncode:
            fail(f"pipx install of the checkout:\n{r.stdout}{r.stderr}")
        command_checks(env["PIPX_BIN_DIR"], "pipx install", installed_package(os.path.join(tmp, "pipx home", "venvs", "latex-workbench")))
        done.append("pipx")
    else:
        print("skip: no pipx (nor uv to run it), so pipx install is not checked", flush=True)
    return done


PAPER = r"""\documentclass{article}
\begin{document}
\section{Installed}
A paper that the installed command previews.

It has a second paragraph, for forward search.
\end{document}
"""


def preview_checks(tmp, venv, package):
    """The installed command's preview on a scratch paper: python .../live.py (is_live_argv), the installed latexmkrc
    and viewer, a build, and forward search."""
    if not shutil.which("latexmk"):
        return print("skip: no latexmk, so the installed command's preview is not checked", flush=True)
    image, pulled = texlive_image()
    if not pulled and not shutil.which("pdflatex"):
        return print("skip: no TeX (neither the image nor pdflatex), so the installed command's preview is not checked", flush=True)
    paper, state = os.path.join(tmp, "paper"), os.path.join(tmp, "state")
    put(os.path.join(paper, "main.tex"), PAPER)
    token = make_state(state)
    env = {**ENV, "LATEX_WORKBENCH_STATE": state, "LATEX_WORKBENCH_STANDBY": "0"}
    log = open(os.path.join(tmp, "installed.log"), "w")
    command = os.path.join(venv, "bin", "latex-workbench")
    proc = subprocess.Popen([command, "main.tex", "--no-open", "--port", str(INSTALL_PORT)], cwd=paper, env=env, stdout=log,
                            stderr=subprocess.STDOUT, start_new_session=True)
    try:
        def built():
            try:
                lock = json.loads(read_text(os.path.join(paper, "build", "main-live.lock")) or "{}")
                with urllib.request.urlopen(f"http://127.0.0.1:{lock['port']}/status/main.pdf?t={token}", timeout=5) as r:
                    status = json.loads(r.read())
                return (lock, status) if (status.get("build") or {}).get("ok") else None
            except (OSError, ValueError, KeyError):
                return None
        lock, status = wait_for("the installed command's preview to build", built, timeout=240)
        from latex_workbench.instances import is_live_argv
        try:
            with open(f"/proc/{lock['pid']}/cmdline", "rb") as f:
                argv = f.read().decode().split("\0")[:-1]
        except OSError:  # (macOS)
            argv = run(["ps", "-o", "command=", "-p", str(lock["pid"])]).stdout.split()
        if lock["pid"] != proc.pid or len(argv) < 2 or os.path.realpath(argv[1]) != os.path.realpath(os.path.join(package, "live.py")) \
                or not is_live_argv(argv):
            fail(f"the installed command's preview runs as {argv} (pid {lock['pid']}, the command's {proc.pid}), not as python"
                 " .../latex_workbench/live.py, which previews recognise")
        with urllib.request.urlopen(f"http://127.0.0.1:{lock['port']}/viewer.html?t={token}", timeout=10) as r:
            page = r.read()
        output = read_text(log.name)
        if page != read_bytes(os.path.join(package, "viewer.html")) or os.path.join(package, "latexmkrc") not in output \
                or status.get("latexWorkbench", {}).get("version") != version():
            fail(f"the installed command's preview doesn't serve the installed viewer or build with its latexmkrc:\n{output[-1500:]}")
        forward = run([command, "forward", os.path.join(paper, "main.tex"), "5"], env=env, timeout=120)
        target = os.path.join(paper, "build", "main-live.forward.json")
        if forward.returncode or not os.path.isfile(target) or json.loads(read_text(target)).get("page") != 1:
            fail(f"latex-workbench forward on the installed preview's paper: {forward.returncode} {forward.stdout}{forward.stderr}")
    finally:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(30)
        except ProcessLookupError:
            pass
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
        log.close()
    ok("the installed command runs a preview as python .../latex_workbench/live.py (which previews recognise), building with the installed latexmkrc and serving the installed viewer, and latex-workbench forward"
       " shows a line in it")


KEYS = """// my keys
[
  { "key": "ctrl+k ctrl+t", "command": "workbench.action.selectTheme" } // mine
]
"""


def init_checks(tmp, venv):
    """latex-workbench init (and latex_workbench/live.py init from the checkout): the tasks, git told to ignore them, the key."""
    from latex_workbench import vscode
    for text, want in (("", True), ("[]", True), ("[\n  {\"key\": \"a\", \"command\": \"b\"},\n]\n", True), (KEYS, True),
                       ("{\"not\": \"a list\"}", False), ("[ // open", False)):
        got = vscode.with_key(text, {"key": "x", "command": "y"})
        if (got is not None) != want or (got and vscode.plain_json(got)[-1] != {"key": "x", "command": "y"}):
            fail(f"adding a key to keybindings.json {text!r}: {got!r}")
    home, folder = os.path.join(tmp, "home"), os.path.join(tmp, "folder")
    settings = ("Library", "Application Support") if sys.platform == "darwin" else (".config",)  # (vscode.keybinding_files)
    keys = os.path.join(home, *settings, "Code", "User", "keybindings.json")
    dotfiles = os.path.join(home, "dotfiles", "keybindings.json")  # (keybindings.json a link to it, which stays one)
    put(dotfiles, KEYS.replace("[\n", "[ // the key for \"LaTeX: show line in PDF\" goes here\n", 1))  # (a comment isn't a key)
    os.makedirs(os.path.dirname(keys))
    os.symlink(dotfiles, keys)
    os.makedirs(folder)
    git(folder, "init", "-q")
    put(os.path.join(folder, ".git", "info", "exclude"), "# mine, without a last line ending\n*.log")
    env = {k: v for k, v in ENV.items() if k != "XDG_CONFIG_HOME"}
    env["HOME"] = home
    command = os.path.join(venv, "bin", "latex-workbench")
    init = lambda *args, cmd=(command,): run([*cmd, "init", folder, *args], env=env, timeout=60)
    first = init()  # (not at a terminal: the key isn't added without --force)
    tasks_path = os.path.join(folder, ".vscode", "tasks.json")
    tasks = vscode.plain_json(read_text(tasks_path) or "{}")
    labels = [t.get("label") for t in tasks.get("tasks", [])]
    preview, forward = (tasks["tasks"] + [{}, {}])[:2]
    if first.returncode != 1 or labels != [vscode.PREVIEW, vscode.FORWARD] or not preview.get("command", "").startswith(command) \
            or forward.get("command") != command or forward.get("args") != ["forward", "${file}", "${lineNumber}"] \
            or "// mine" not in read_text(keys) or len(vscode.plain_json(read_text(keys))) != 1 \
            or "--force adds the key" not in first.stdout or not read_text(os.path.join(folder, ".git", "info", "exclude")).endswith("*.log\n/.vscode/tasks.json\n"):
        fail(f"latex-workbench init in a git checkout, not at a terminal: {first.returncode}\n{first.stdout}{first.stderr}\n{tasks}")
    if run(["git", "-C", folder, "check-ignore", "-q", ".vscode/tasks.json"]).returncode:
        fail("after latex-workbench init, git doesn't ignore .vscode/tasks.json")
    second = init("--force")
    bindings = vscode.plain_json(read_text(keys))
    if second.returncode or len(bindings) != 2 or bindings[-1].get("args") != vscode.FORWARD or "// mine" not in read_text(keys) \
            or not os.path.islink(keys):
        fail(f"latex-workbench init --force: {second.returncode} {second.stdout}{second.stderr}\n{read_text(keys)}")
    third = init()
    if third.returncode or "already" not in third.stdout or len(vscode.plain_json(read_text(keys))) != 2:
        fail(f"latex-workbench init again: {third.returncode}\n{third.stdout}{third.stderr}")
    put(tasks_path, "{ \"version\": \"2.0.0\", \"tasks\": [] } // mine\n")
    refused = init()
    if refused.returncode != 1 or "// mine" not in read_text(tasks_path) or os.path.exists(tasks_path + ".bak"):
        fail(f"latex-workbench init over another tasks.json, not at a terminal: {refused.returncode}\n{refused.stdout}")
    replaced = init("--force")
    if replaced.returncode or "// mine" not in read_text(tasks_path + ".bak") or "latex-workbench init" not in read_text(tasks_path) \
            or run(["git", "-C", folder, "check-ignore", "-q", ".vscode/tasks.json.bak"]).returncode:
        fail(f"latex-workbench init --force over another tasks.json: {replaced.returncode}\n{replaced.stdout}")
    # Over tasks from before (a checkout's live.py, settings, another task): the settings kept, the other task named,
    # the first backup kept
    put(tasks_path, '{ "version": "2.0.0", "tasks": [\n  { "label": "LaTeX: live preview", "type": "shell", "isBackground": true,'
                    ' "command": "/usr/bin/python3 ${env:HOME}/src/latex-workbench/latex_workbench/live.py --no-open --replace",'
                    ' "options": { "env": { "LATEX_WORKBENCH_ANON_TERMS": "(?i)projectx" } } }, // mine too\n'
                    '  { "label": "LaTeX: live preview (current file)", "type": "shell", "command": "x" } ] }\n')
    again = init("--force")
    preview = vscode.preview_task(vscode.old_tasks(read_text(tasks_path)))
    if again.returncode or (preview or {}).get("options") != {"env": {"LATEX_WORKBENCH_ANON_TERMS": "(?i)projectx"}} \
            or "LATEX_WORKBENCH_ANON_TERMS" not in again.stdout or "(current file)" not in again.stdout \
            or "// mine too" not in read_text(tasks_path + ".bak2") or "// mine" not in read_text(tasks_path + ".bak") \
            or not preview.get("command", "").startswith(command) or init().stdout.count("already") != 3:
        fail(f"latex-workbench init --force over tasks from before: {again.returncode}\n{again.stdout}\n{read_text(tasks_path)}")
    # A worktree's subfolder whose name has wildcards in it, and a tasks.json in git, which init leaves (but with --force)
    sub = os.path.join(tmp, "work", "a[b] *")
    put(tasks_path, "{ \"version\": \"2.0.0\", \"tasks\": [] } // the team's\n")
    git(folder, "add", "-f", ".vscode/tasks.json")
    git(folder, "commit", "-q", "-m", "tasks")
    git(folder, "worktree", "add", "-q", os.path.join(tmp, "work"))
    os.makedirs(sub)
    inside = run([command, "init", sub, "--no-key"], env=env, timeout=60)
    in_git = run([command, "init", os.path.join(tmp, "work"), "--no-key"], env=env, timeout=60)
    if inside.returncode or run(["git", "-C", sub, "check-ignore", "-q", ".vscode/tasks.json"]).returncode \
            or in_git.returncode != 1 or "is in git" not in in_git.stdout:
        fail(f"latex-workbench init in a worktree's folder named with wildcards: {inside.returncode} {inside.stdout}; over a"
             f" tasks.json in git: {in_git.returncode} {in_git.stdout}")
    elsewhere = os.path.join(tmp, "not-git")
    os.makedirs(elsewhere)
    live = os.path.join(PACKAGE, "live.py")
    checkout = run([sys.executable, live, "init", elsewhere, "--no-key"], env=env, timeout=60)
    tasks = vscode.plain_json(read_text(os.path.join(elsewhere, ".vscode", "tasks.json")) or "{}")
    forward = (tasks.get("tasks") or [{}, {}])[1]
    if checkout.returncode or "not in a git checkout" not in checkout.stdout or "latex_workbench/live.py" not in tasks["tasks"][0]["command"] \
            or forward.get("args", [""])[0] not in (live, live.replace(os.path.expanduser("~"), "${env:HOME}", 1)) \
            or forward.get("args", ["", ""])[1] != "forward":
        fail(f"latex_workbench/live.py init from the checkout, outside git: {checkout.returncode}\n{checkout.stdout}{checkout.stderr}\n{tasks}")
    ok("latex-workbench init writes the VS Code tasks (the installed command's; latex_workbench/live.py's from a checkout), has git ignore"
       " them (in a worktree's folder named with wildcards too), adds the forward-search key to keybindings.json keeping its"
       " comments and a link to it (asking first: not at a terminal, only with --force), replaces another tasks.json only"
       " with --force (keeping it, and each backup, ignored too, and the old preview task's settings, naming its other"
       " tasks; one in git, only with --force), and says what it did")


def command_line_units():
    """Which processes are previews (instances.is_live_argv): python running the package's live.py (which the command
    runs in its place), or the command itself, but not their forward or init, nor the command's name before 0.5.0
    (latex-live); and what the VS Code tasks run (cli.launcher): installed, the command; else the package's live.py."""
    from latex_workbench import cli, config, instances
    cases = {("/usr/bin/python3", "/x/checkout/latex_workbench/live.py", "--no-open"): True,
             ("/v/bin/python", "/v/lib/python3.12/site-packages/latex_workbench/live.py", "main.tex"): True,
             ("/v/bin/python3.12", "-u", "/home/u/.local/bin/latex-workbench", "--no-open"): True,
             ("/v/bin/python", "/home/u/.local/bin/latex-live"): False,
             ("/usr/bin/python3", "/x/live.py", "init"): False, ("/v/bin/python", "/b/latex-workbench", "forward", "a.tex", "3"): False,
             ("/usr/bin/python3", "-m", "latex_workbench"): False, ("/usr/bin/vim", "/x/live.py"): False}
    wrong = {argv: want for argv, want in cases.items() if instances.is_live_argv(list(argv)) != want}
    joined = {" ".join(argv): want for argv, want in cases.items()}
    joined.update({"/Users/a b/Library/Application Support/pipx/venvs/latex-workbench/bin/python /Users/a b/x/latex_workbench/live.py"
                   " --no-open": True, "/Users/a b/.venv/bin/python3 /Users/a b/x/live.py init": False,
                   "/usr/bin/python3 /Users/a/x/live.py main.tex": True, "/bin/zsh /x/live.py": False})
    wrong.update({command: want for command, want in joined.items() if instances.is_live_command(command) != want})
    if wrong:
        fail(f"instances.is_live_argv (or is_live_command, for macOS's ps) is wrong for {wrong}")
    with patched(sys, argv=["/c/latex_workbench/live.py", "init"], executable="/usr/bin/python3"):
        with patched(config, HERE="/c/latex_workbench"):
            checkout = cli.launcher()
    with patched(sys, argv=["/v/bin/latex-workbench", "init"], executable="/v/bin/python"):
        installed = cli.launcher()
    site = "/v/lib/python3.12/site-packages"
    with patched(sys, argv=[f"{site}/latex_workbench/__main__.py", "init"], executable="/v/bin/python"), \
            patched(cli.sysconfig, get_paths=lambda: {"purelib": site, "platlib": site}):
        with patched(config, HERE=f"{site}/latex_workbench"):
            module = cli.launcher()
        with patched(config, HERE="/c/latex_workbench"):
            module_checkout = cli.launcher()  # (python -m with a checkout on the path)
    if checkout != (["/usr/bin/python3", "/c/latex_workbench/live.py"], ["/usr/bin/python3", "/c/latex_workbench/live.py", "forward"]) \
            or installed != (["/v/bin/latex-workbench"], ["/v/bin/latex-workbench", "forward"]) \
            or module != (["/v/bin/python", "-m", "latex_workbench"], ["/v/bin/python", "-m", "latex_workbench", "forward"]) \
            or module_checkout != (["/v/bin/python", "/c/latex_workbench/live.py"], ["/v/bin/python", "/c/latex_workbench/live.py", "forward"]):
        fail(f"what latex-workbench init has the tasks run: {checkout}, {installed}, {module}, {module_checkout}")
    ok("a preview's process is python running the package's live.py or the command (not latex-live, its name before"
       " 0.5.0), not its forward or init; and init has the tasks run the installed command, python -m for a package in"
       " site-packages, else the package's live.py")


def install_checks(tmp):
    command_line_units()
    wheel = build_wheel(os.path.join(tmp, "dist"))
    if not wheel:
        return
    wheel_checks(wheel)
    venv = os.path.join(tmp, "venv")
    r = run([sys.executable, "-m", "venv", venv])
    r = r if r.returncode else run([os.path.join(venv, "bin", "python"), "-m", "pip", "install", "-q", "--no-index", "--no-deps", wheel])
    if r.returncode:
        fail(f"installing the wheel in a virtual environment:\n{r.stdout}{r.stderr}")
    package = installed_package(venv)
    command_checks(os.path.join(venv, "bin"), "the wheel in a virtual environment", package)
    tools = tool_checks(tmp)
    ok(f"installed ({', '.join(['from the wheel in a virtual environment', *tools])}), latex-workbench --version answers"
       f" {version()} (and no latex-live command is installed), and tex-exec is executable")
    init_checks(tmp, venv)
    preview_checks(tmp, venv, package)
