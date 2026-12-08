"""latex-workbench: LaTeX Workshop-style live preview without the extension.

The latex-workbench command (cli; without installing it, live.py) runs main from a paper's root folder: `latexmk -pvc`
rebuilds the document into build/ whenever one of its files changes, latex_report.py publishes <doc>.pdf after each
successful pass, and the server sends the PDF.js viewer (viewer.html, viewer/) and the JSON it asks for, behind the
hub's one port for every preview on the machine. This folder holds all it runs and serves, installed as it is. With
LATEX_WORKBENCH_USERS, an instance runs in shared mode instead: coauthors open it in their roles, and it builds without
latexmk, each TeX run in a confined container. README.md and docs/ say what users see; CONTRIBUTING.md maps the code.

Its modules, from the bottom up (each imports only from those before it; CONTRIBUTING.md says what each is for):
config, standby, parent_watch, latex_report, auth, roles, files, tools, git, latex, synctex, document, notes, sources, commits,
note_writer, editor, file_actions, bib, agent, navigation, forward, instances, build, baselines, status, logs, timing,
shared_watch, shared_build, export, review_anchors, review_layout, review, lints, arxiv, checks, web, hub, handler, main,
vscode, cli, live.
"""

DESCRIPTION = __doc__.splitlines()[0]  # (latex-workbench --help)
