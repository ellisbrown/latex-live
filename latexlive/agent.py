"""`python3 -m latexlive.agent --test "<command>"`, from the checkout, as docs/agent-plugins.md gave the plugin test
before 0.5.0: latex_workbench.agent's (python3 -m latex_workbench.agent now)."""

import runpy

if __name__ == "__main__":
    runpy.run_module("latex_workbench.agent", run_name="__main__", alter_sys=True)
