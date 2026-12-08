"""The command line: `latex-workbench [doc] [options]` runs a preview (main), `latex-workbench forward FILE LINE` shows a
source line in its viewer (forward), and `latex-workbench init [FOLDER]` writes the VS Code tasks and the forward-search
key (vscode). The checkout's live.py runs it too, and so does `latex-live`, the command's name before 0.5.0 (old_main).

A preview runs as `python <this folder>/live.py ...`, as a checkout's does: previews tell a preview's process from
another by that (instances.is_live_argv), those from before 0.5.0 too, which share the hub and the instance list."""

import os
import sys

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
        return init(argv[1:], prog=f"{prog} init", launcher=launcher(prog, here))
    if here or not sys.executable:
        from .main import main as preview
        return preview(argv, prog=prog)
    python = sys.executable
    if any(c.isspace() for c in python):  # (on macOS, previews tell a preview from ps's output, where a path with spaces
        python = os.path.realpath(python)  # in it can't be told apart, those from before 0.5.0 too: the interpreter itself,
    os.execv(python, [python, os.path.join(config.HERE, "live.py"), *argv])  # of which live.py needs nothing else)


def old_main():
    """`latex-live`, the command's name before 0.5.0: says so, once, and runs latex-workbench."""
    print("latex-live is now called latex-workbench: run that (this name still works, for now)", file=sys.stderr, flush=True)
    main()


def launcher(prog, here):
    """How VS Code's tasks start latex-workbench as it runs now: (the preview's command line, forward search's), each a
    list. From a checkout (live.py), its live.py and forward.py by the paths it was run through (a link to the
    checkout stays one); installed, the latex-workbench command beside the one that runs; else (python -m) the
    checkout's scripts, or python -m installed."""
    script = os.path.abspath(sys.argv[0]) if sys.argv and sys.argv[0] else ""
    python = sys.executable or "python3"
    if here and prog == "live.py":
        return [python, script], [python, os.path.join(os.path.dirname(script), "forward.py")]
    if os.path.basename(script) in ("latex-workbench", "latex-live"):
        command = os.path.join(os.path.dirname(script), "latex-workbench")
        command = command if os.path.isfile(command) else script
        return [command], [command, "forward"]
    root = os.path.dirname(config.HERE)
    if all(os.path.isfile(os.path.join(root, name)) for name in ("live.py", "forward.py")):  # (python -m in a checkout,
        return [python, os.path.join(root, "live.py")], [python, os.path.join(root, "forward.py")]  # which a paper can't import)
    return [python, "-m", "latex_workbench"], [python, "-m", "latex_workbench", "forward"]
