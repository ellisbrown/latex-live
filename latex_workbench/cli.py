"""The command line: `latex-workbench [doc] [options]` runs a preview (main), `latex-workbench forward FILE LINE` shows a
source line in its viewer (forward), and `latex-workbench init [FOLDER]` writes the VS Code tasks and the forward-search
key (vscode). Without installing, `python3 <checkout>/latex_workbench/live.py` runs it too.

A preview runs as `python <this folder>/live.py ...`, however it was started (the command, python -m, pipx): previews
tell a preview's process from another by that (instances.is_live_argv), and it is the interpreter itself, never a
launcher in front of it."""

import os
import sys
import sysconfig

from . import config

COMMANDS = ("forward", "init")  # (a document of one of these names is given with its .tex)


def main(argv=None, prog="latex-workbench", here=False):
    """Run the command line argv (default: this process's). here: run a preview in this process, which is a preview's
    already (live.py); else as live.py, in place of this process."""
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["forward"]:
        from .forward import main as forward
        return forward(argv[1:], prog=f"{prog} forward")
    if argv[:1] == ["init"]:
        from .vscode import main as init
        return init(argv[1:], prog=f"{prog} init", launcher=launcher())
    if here or not sys.executable:
        from .main import main as preview
        return preview(argv, prog=prog)
    python = sys.executable
    if any(c.isspace() for c in python):  # (on macOS, previews tell a preview from ps's output, where a path with spaces
        python = os.path.realpath(python)  # in it can't be told apart: the interpreter itself, of which live.py needs
    os.execv(python, [python, os.path.join(config.HERE, "live.py"), *argv])  # nothing else)


def launcher():
    """How VS Code's tasks start latex-workbench as it runs now: (the preview's command line, forward search's), each a
    list. Installed, the latex-workbench command that runs, or python -m for a package in this Python's site-packages
    (whose path changes with its version); else (live.py run by its path, or python -m, from a checkout) this folder's
    live.py, which runs from anywhere."""
    script = os.path.abspath(sys.argv[0]) if sys.argv and sys.argv[0] else ""
    if os.path.basename(script) == "latex-workbench":
        return [script], [script, "forward"]
    python = sys.executable or "python3"
    paths = sysconfig.get_paths()
    if any(os.path.realpath(os.path.dirname(config.HERE)) == os.path.realpath(paths[key]) for key in ("purelib", "platlib")):
        return [python, "-m", "latex_workbench"], [python, "-m", "latex_workbench", "forward"]
    live = os.path.join(config.HERE, "live.py")
    return [python, live], [python, live, "forward"]
