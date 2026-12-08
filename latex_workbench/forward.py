"""Forward search: show a source line in the browser viewer (SyncTeX). `latex-workbench forward FILE LINE`, which the
"LaTeX: show line in PDF" VS Code task runs (from a checkout: forward.py FILE LINE).

Finds the paper root (nearest ancestor of FILE with build/*-live.synctex.gz),
maps FILE:LINE to boxes in the most recently built job that contains it, and
writes build/<job>.forward.json. The viewer picks that up on its next poll,
scrolls to the spot, and highlights it (in the notes-free PDF, the "clean" target).
"""

import glob
import json
import os
import sys
import time

from .config import setting
from .synctex import forward_target
from .tools import synctex_unavailable


def main(argv=None, prog="latex-workbench forward"):
    argv = sys.argv[1:] if argv is None else argv
    usage = f"usage: {prog} FILE LINE   (shows the line in the viewer of the paper the file is in)"
    if argv[:1] in (["-h"], ["--help"]):
        return print(usage)
    if len(argv) != 2 or not argv[1].isdigit():
        sys.exit(usage)
    src, line = os.path.realpath(argv[0]), int(argv[1])
    root = os.path.dirname(src)
    build = setting("LATEX_WORKBENCH_BUILD", "build")
    while not any(glob.glob(os.path.join(root, build, folder, "*-live.synctex.gz")) for folder in ("", "shown")):
        if root == os.path.dirname(root):
            sys.exit(f"latex-workbench: no latex-workbench build above {src}")
        root = os.path.dirname(root)
    found = forward_target(root, src, line)
    if not found:
        why = synctex_unavailable() or f"{os.path.relpath(src, root)}:{line} is not in any latex-workbench build"  # (or SyncTeX can't run)
        sys.exit(f"latex-workbench: {why}")
    pdf, target = found
    clean = forward_target(root, src, line, clean=True)  # the same spot in the notes-free PDF, if built
    if clean:
        target["clean"] = clean[1]
    out = pdf[: -len(".pdf")] + ".forward.json"
    with open(out + ".tmp", "w") as f:
        json.dump({"seq": time.time(), **target}, f)
    os.replace(out + ".tmp", out)
    doc = os.path.basename(pdf)[: -len("-live.pdf")]
    print(f"latex-workbench: {os.path.relpath(src, root)}:{line} -> {doc}.pdf page {target['page']}")
