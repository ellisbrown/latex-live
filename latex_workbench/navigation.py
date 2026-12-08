"""Between the PDF and the sources, for the viewer: forward search for its lists (/forward),
inverse search (/synctex), and opening a source line in the owner's editor (/open)."""

import math
import os
import re
import shutil
import subprocess
import time
import unicodedata

from . import config
from .files import plain_rel, shown_synctex, shown_synctexes, within
from .notes import margin_notes, notes, shown_notes
from .roles import at_least
from .sources import editable_files
from .synctex import bib_source, forward_target, inverse_search, stamp, synctex_input
from .tools import synctex_unavailable


def shared_result(server, key, compute, miss_ttl=None, hit=bool):
    """compute()'s result for key, computed once (server.results, a synctex.Kept): a request for the same key while it
    runs waits for it, and later ones reuse it (keys hold what the result depends on, e.g. the build's version). This
    keeps many identical requests, e.g. from several open viewers, to one container run. With miss_ttl, a result that
    hit() calls a miss (by default an empty one, None: a lookup that found nothing, or failed for now, e.g. while the
    image is missing or SyncTeX timed out) is reused for only that many seconds, then computed again."""
    return server.results.get(key, None, compute, miss_ttl, hit)


def forward_request(server, query, user=None):
    """/forward?file=<relative path>&line=N[&clean=1]: forward search for the viewer's lists. The same
    lookup is made once per build: requests for it while it runs wait for its answer (shared_result), and
    one that found nothing is made again after 5 s (it may have failed for now: a busy slot, the image).
    In shared mode, below editor, only for the notes the PDF shows them (shown_notes), whose rows are
    what they click: other lines would tell them which source files exist, and where."""
    paper_root = server.paper_root
    try:
        src, line = os.path.realpath(os.path.join(paper_root, query["file"][0])), int(query["line"][0])
    except (KeyError, ValueError):
        return 400, {"error": "expected file, line"}
    if not within(src, os.path.realpath(paper_root)):
        return 404, {"error": "not a file in the paper"}
    if config.SHARED and user is not None and not at_least(user, "editor"):
        pdf = server.default_pdf
        shown = shown_notes(server, pdf, notes(paper_root, pdf) + margin_notes(paper_root, pdf))
        if not any(n.get("line") == line and os.path.realpath(os.path.join(paper_root, n.get("file") or "")) == src for n in shown):
            return 404, {"error": "that line is not in the PDF"}  # (as for any line not in it: no hint either way)
    clean = query.get("clean") == ["1"]
    builds = tuple(sorted(shown_synctexes(paper_root, clean)))
    found = shared_result(server, ("forward", src, line, clean, builds), lambda: forward_target(paper_root, src, line, clean),
                          miss_ttl=5)
    if found:
        return 200, found[1]
    if missing := synctex_unavailable():
        return 503, {"error": missing}
    return 404, {"error": "that line is not in the PDF"}


def open_source(paper_root, req):
    """POST /open {file, line, column?}: open a project file at a line in VS Code (build-error links in the viewer), and
    at a column in it when the request has one (an inverse search that found the double-clicked word). The line and
    column are numbers, or strings of digits."""
    file, numbers = req.get("file"), [req.get("line"), req.get("column") or 0]
    if not isinstance(file, str) or "\0" in file or not all(type(n) is int or isinstance(n, str) and n.isascii() and n.isdigit()
                                                            for n in numbers):
        return 400, "expected file, line"
    src, (line, column) = os.path.realpath(os.path.join(paper_root, file)), map(int, numbers)
    if not within(src, os.path.realpath(paper_root)) or not os.path.isfile(src):
        return 404, "not a file in the paper"
    return open_in_vscode(src, line, paper_root, column)


def editor_cli():
    """The editor's command-line tool: LATEX_WORKBENCH_EDITOR (e.g. cursor), else `code` in a VS Code terminal, else None."""
    if config.EDITOR:
        return shutil.which(config.EDITOR)
    return shutil.which("code") if "VSCODE_IPC_HOOK_CLI" in os.environ else None


def open_in_vscode(src, line, paper_root, column=0):
    """Open src at line in the editor (editor_cli), at a column from 0 when there is one (as VS Code counts: UTF-16
    units). Without an editor, say so rather than fail quietly."""
    where = f"{os.path.relpath(src, paper_root)}:{line}"
    code, editor = editor_cli(), config.EDITOR
    if not code:
        why = (f"LATEX_WORKBENCH_EDITOR ({editor}) is not a command here" if editor else
               "latex-workbench is not running in a VS Code terminal (start it with the VS Code task), and LATEX_WORKBENCH_EDITOR is not set")
        return 409, f"{where}, not opened: {why}"
    target = f"{src}:{line}:{column + 1}" if column > 0 else f"{src}:{line}"
    subprocess.Popen([code, "-g", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return 200, where


# Inverse search lands on the double-clicked word, not just its line. SyncTeX answers with a line, and a paragraph is
# often one long source line, so the viewer sends the word from the PDF's text (as a key: letters and digits, lowercase,
# without accents), the words beside it, and which of its line's same words it is; the word is then looked for among
# the words that the source line prints. The idea is lattice's (synctex-word.ts), written anew here.
IN_WORD_SYMBOLS = "'\"`^~=.-"  # (control symbols that change a letter, such as \'e, or split one: hy\-phen)
IN_WORD_COMMANDS = set("uvHcdbtrk")  # (accents spelled as letters: Dvo\v{r}\'ak is one word)
# Commands whose arguments are keys or names, never text on the page (what they print, a citation's number or a
# reference's label, is not in the source).
KEY_COMMAND_RE = re.compile(r"[A-Za-z]*cite[A-Za-z]*|[A-Za-z]*ref|label|begin|end|includegraphics|input|include|"
                            r"usepackage|documentclass|[hv]space|bibliography|bibliographystyle|url|color|textcolor")


def word_key(text):
    """A word as the viewer sends it: letters and digits, without accents, lowercase, ligatures spelled out."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).lower()


def word_char(c):
    return c.isalnum() or unicodedata.category(c).startswith("M")


def skip_arguments(text, i):
    """Past a key command's star, optional arguments and first argument, from just after its name."""
    while i < len(text):
        if text[i] in " *":
            i += 1
        elif text[i] in "[{":
            depth, close = 0, "]" if text[i] == "[" else "}"
            opening = text[i]
            while i < len(text):
                if text[i] == "\\":
                    i += 1
                elif text[i] == opening:
                    depth += 1
                elif text[i] == close:
                    depth -= 1
                    if depth == 0:
                        break
                i += 1
            i += 1
            if close == "}":
                return i
        else:
            return i
    return i


def source_words(text):
    """The words that a source line prints, as (key, column from 0): without the comment, command names, braces and
    key arguments; accents and \\- stay inside their word."""
    words, word, start, i = [], "", 0, 0

    def end():
        nonlocal word
        if key := word_key(word):
            words.append((key, start))
        word = ""
    while i < len(text):
        c, at = text[i], i
        if c == "%":
            break
        if c == "\\":
            name = re.match(r"[A-Za-z@]*", text[i + 1:]).group()
            i += 1 + max(len(name), 1)  # (past the command, or the control symbol)
            if name in ("i", "j"):  # (the dotless letters that an accent sits on: na\"{\i}ve)
                start = start if word else at
                word += name
            elif name:
                if name not in IN_WORD_COMMANDS:
                    end()
                if KEY_COMMAND_RE.fullmatch(name):
                    i = skip_arguments(text, i)
            elif not (text[at + 1:at + 2] and text[at + 1] in IN_WORD_SYMBOLS):  # (\%, \& and \\ separate words)
                end()
            continue
        if c not in "{}":  # (braces only group: \'{e} and {\em word} read as letters)
            if word_char(c):
                start = start if word else at
                word += c
            else:
                end()
        i += 1
    end()
    return words


STRICT_INT_DIGITS = 100  # (far past any page or count; Python refuses to read a string of more than 4300 digits)


def _strict_int(value, signed=False):
    """Parse value as an exact integer (not a bool, fractional float, infinity or NaN), or None: also for a string of
    more than STRICT_INT_DIGITS digits, which is no page or count."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            return None
        try:
            return int(value)
        except OverflowError:
            return None
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"-?[0-9]{1,%d}" % STRICT_INT_DIGITS if signed else r"[0-9]{1,%d}" % STRICT_INT_DIGITS, text):
            return int(text)
    return None


def clicked_word(query):
    """The double-clicked word that the viewer sends with an inverse search ({"word", "before", "after", "occurrence",
    "count"}), or None. Accepts either a query-string mapping (values are lists) or a JSON object."""
    def raw(key):
        value = query.get(key)
        return (value[0] if value else None) if isinstance(value, list) else value

    def text(key):
        value = raw(key)
        return "" if value is None or isinstance(value, bool) else str(value)[:100]

    word = word_key(text("word"))
    if not word:
        return None
    occ = _strict_int(raw("occurrence"), signed=True)
    cnt = _strict_int(raw("count"), signed=True)
    return {"word": word, "before": word_key(text("before")), "after": word_key(text("after")),
            "occurrence": -1 if occ is None else occ, "count": 0 if cnt is None else cnt}


def word_column(path, line, word):
    """Where the clicked word starts in line (from 1) of path: a column from 0, in UTF-16 units (as VS Code and the
    browser's editor count), or None when the word is not there or its places can't be told apart. Its neighbours tell
    places apart first; then, when the PDF's line holds the word as often as the source line, its place among them."""
    if not word:
        return None
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for n, text in enumerate(f, 1):
                if n == line:
                    break
            else:
                return None
    except OSError:
        return None
    if len(text) > 100_000:
        return None
    words = source_words(text.rstrip("\r\n"))
    places = [i for i, (key, _) in enumerate(words) if key == word["word"]]
    if not places:
        return None

    def score(i):
        return ((word["before"] != "" and i > 0 and words[i - 1][0] == word["before"])
                + (word["after"] != "" and i + 1 < len(words) and words[i + 1][0] == word["after"]))
    best = max(map(score, places))
    top = [i for i in places if score(i) == best]
    if len(places) == 1 or (best > 0 and len(top) == 1):
        place = top[0]
    elif len(places) == word["count"] and 0 <= word["occurrence"] < len(places) and score(places[word["occurrence"]]) == best:
        place = places[word["occurrence"]]
    else:
        return None
    return len(text[:words[place][1]].encode("utf-16-le")) // 2


def synctex_lookup(server, query, user=None):
    """GET /synctex?file&page&x&y[&clean=1]: inverse search that only reads. It answers where the spot's source is, as
    JSON, and opens no editor (POST /synctex does that). Returns (status, body): body is {"file": the source's path in
    the editor's list (editable_files), "line"}, with "column" when the query names the double-clicked word (word,
    before, after, occurrence, count: clicked_word) and the line has it; or, with status 200, {"file": None, "reason"}
    for a spot whose source the editor doesn't open (a class file of TeX's, or generated text in the build directory).
    In shared mode, a coauthor's reason doesn't name the file (SyncTeX knows every file the build read)."""
    found = synctex_spot(server, query)
    if config.SHARED and user and user["role"] != "owner" and found[1].get("file") is None and "reason" in found[1]:
        return 200, {"file": None, "reason": "no source line the editor opens here"}
    return found


def synctex_spot(server, query):
    """synctex_lookup's answer, with the reason naming the file, and the column of the double-clicked word in the line
    when the query names it and the line has it (word_column)."""
    try:
        name = query["file"][0]
        page, x, y = int(query["page"][0]), float(query["x"][0]), float(query["y"][0])
    except (KeyError, ValueError):
        return 400, {"error": "expected file, page, x, y"}
    found = cached_input(server, name, page, x, y, query.get("clean") == ["1"])
    if isinstance(found[0], int):
        return found[0], {"error": found[1]}
    src, line = found
    root = os.path.realpath(server.paper_root)
    path = os.path.realpath(os.path.join(root, src))
    if path.endswith(".bbl") and (entry := bib_source(server.paper_root, path, line)):  # (an entry of the bibliography)
        src, line = entry
        path = os.path.realpath(src)
    if within(path, os.path.realpath(os.path.join(root, config.BUILD))):
        return 200, {"file": None, "reason": f"generated text ({os.path.basename(src)}); no source line"}
    if not within(path, root):
        return 200, {"file": None, "reason": f"{os.path.basename(src)} is not one of the paper's files"}
    rel = next((rel for rel, real in editable_files(server, fresh=False).items() if real == path), None)
    if not rel:
        return 200, {"file": None, "reason": f"{os.path.basename(src)} is not one of the files the editor opens"}
    try:
        with open(path, "rb") as f:
            data = f.read()
        lines = max(1, data.count(b"\n") + (not data.endswith(b"\n")))
    except OSError:
        lines = line
    if line > lines:  # (SyncTeX names lines past the end now and then, e.g. in a table built by macros)
        return 200, {"file": rel, "line": lines, "note": f"SyncTeX said line {line} of {rel}, which has {lines}: its last line instead"}
    column = word_column(path, line, clicked_word(query))
    return 200, {"file": rel, "line": line, **({"column": column} if column is not None else {})}


def synctex_edit(server, req):
    """POST /synctex {file, page, x, y, clean?, word?, ...}: inverse search that opens the source line
    in VS Code (outside shared mode only). Returns (status, text).

    req: file (published PDF name), page (positive integer), and finite x, y in PDF points from the page's top-left;
    clean: true or 1 for a position in the notes-free PDF; the double-clicked word (clicked_word), to open at.
    """
    if config.SHARED:
        return 403, "not in shared mode"
    name, page, x, y = req.get("file"), _strict_int(req.get("page")), req.get("x"), req.get("y")
    if not isinstance(name, str) or page is None or page <= 0 or any(isinstance(v, bool) for v in (x, y)):
        return 400, "expected file, page, x, y"
    try:
        x, y = float(x), float(y)
    except (TypeError, ValueError, OverflowError):
        return 400, "expected file, page, x, y"
    if not (math.isfinite(x) and math.isfinite(y)):
        return 400, "expected file, page, x, y"
    paper_root = server.paper_root
    found = inverse_search(paper_root, name, page, x, y, req.get("clean") in (True, 1, "1"), bib=True,
                           look_up=lambda *spot: cached_input(server, *spot))
    if isinstance(found[0], int):
        return found
    src, line = found
    path, root = paper_file(paper_root, src)
    if path is None:  # (SyncTeX's file comes from the build, which the paper's TeX wrote: it may name any path)
        return 404, f"{os.path.basename(src)} is not one of the paper's files"
    return open_in_vscode(path, line, root, word_column(path, line, clicked_word(req)) or 0)


def paper_file(paper_root, src):
    """(src's path with links resolved, the paper root's) if src, a path as SyncTeX names it (absolute, or relative to
    the paper root), is a file in the paper (files.within and files.plain_rel: no dot file, nothing in build/), else
    (None, the paper root's)."""
    root = os.path.realpath(paper_root)
    path = os.path.realpath(os.path.join(root, src))
    if not within(path, root) or plain_rel(os.path.relpath(path, root)) is None or not os.path.isfile(path):
        return None, root
    return path, root


INVERSE_STEP = 0.5  # (points: inverse search's clicks are looked up at this grain, and each once per build)


def cached_input(server, name, page, x, y, clean):
    """synctex_input for a spot, once per build of the PDF and spot, rounded to INVERSE_STEP (each lookup starts a
    SyncTeX run, often a container, and a viewer double-clicks the same words again): shared_result, keyed on the
    build's SyncTeX file and its version. A lookup that found no source line is made again after 5 s (SyncTeX may have
    timed out, or the image been missing)."""
    if not name.endswith(".pdf") or os.path.basename(name) != name:
        return 400, "bad file"
    if not all(math.isfinite(c / INVERSE_STEP) for c in (x, y)):
        return 400, "expected file, page, x, y"
    x, y = (round(c / INVERSE_STEP) * INVERSE_STEP for c in (x, y))
    synctex_gz = shown_synctex(server.paper_root, name, clean)
    key = ("inverse", synctex_gz, stamp(synctex_gz), page, x, y)
    return shared_result(server, key, lambda: synctex_input(server.paper_root, name, page, x, y, clean),
                         miss_ttl=5, hit=lambda found: not isinstance(found[0], int))


def open_in_editor(pdf):
    """Open the PDF in a VS Code tab once it exists (the first build may still be running)."""
    code = editor_cli()
    if not code:
        return print("=== latex-workbench: not in a VS Code terminal and no LATEX_WORKBENCH_EDITOR; skipping editor tab", flush=True)
    while not os.path.isfile(pdf):
        time.sleep(1)
    subprocess.run([code, "-r", pdf], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
