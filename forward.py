#!/usr/bin/env python3
"""latex-workbench's forward search from a checkout: forward.py FILE LINE, which the "LaTeX: show line in PDF" VS Code
task runs (as `latex-workbench forward FILE LINE` does once installed). The code is in latex_workbench/forward.py."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # (latex_workbench/ next to this file, wherever it is run from)
from latex_workbench.forward import main  # noqa: E402


if __name__ == "__main__":
    main(prog="forward.py")
