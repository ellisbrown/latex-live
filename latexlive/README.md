# latexlive/ (kept for running previews from before 0.5.0)

latex-workbench was called latex-live before 0.5.0, and its code was in this folder. A preview started then
keeps running after an update until its task restarts, and its latexmk and server still run `standby.py` and
`parent_watch.py` from here by path. These are links to the files in `latex_workbench/`, which accept the
settings such a preview passes (`LATEX_LIVE_*`). And `agent.py` keeps the plugin test as the docs gave it
then, `python3 -m latexlive.agent --test "<command>"`. Nothing else uses this folder.
