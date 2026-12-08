"""A preview, as a script: what `latex-workbench [doc] [options]` runs in place of itself (cli), so that the preview's
process is `python .../live.py ...` (instances.is_live_argv); and latex-workbench from a checkout without installing it
(`python3 <checkout>/latex_workbench/live.py [doc] [options]`, `... live.py forward FILE LINE`). It takes this folder off Python's path
(the package's modules are not to be found as top-level ones) and loads the package from it by its path, which puts
nothing else of the folder above (site-packages, say) ahead of the standard library, and no other copy of the package
in its place."""

import importlib.util
import os
import sys

if __name__ == "__main__":
    here = os.path.dirname(os.path.realpath(__file__))
    sys.path[:] = [p for p in sys.path if os.path.realpath(p or ".") != here]
    spec = importlib.util.spec_from_file_location("latex_workbench", os.path.join(here, "__init__.py"),
                                                  submodule_search_locations=[here])
    package = importlib.util.module_from_spec(spec)
    sys.modules["latex_workbench"] = package
    spec.loader.exec_module(package)
    from latex_workbench.cli import main
    main(prog="latex-workbench", here=True)
