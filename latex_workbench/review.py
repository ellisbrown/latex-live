"""The review copy (/review): the exact build without notes, its pages unchanged on wider pages,
with each note typeset in a gutter beside its column (left of the page for a left column), numbered at
its spot in the text and wired to it. For coauthors who don't run latex-workbench. Beside it, the same pages
at their own size with each note as a PDF comment at its spot (annotated), to read and reply to in a PDF
reader."""

import errno
import io
import json
import os
import re
import shutil
import subprocess
import threading
import time

from . import config
from .document import layout
from .export import exact_export, links_in, waiting_for_build
from .files import (
    build_folder, copy_output, create_output, fls_file, job_file, mtime, open_output, pdf_path, project_tex_files, read_output,
    too_big)
from .latex import blank_comments, brace_group, false_blocks, first_error, project_macros, read_tex
from .notes import declared_notes, direct_notes, escape_note, note_colors, note_definitions, note_kinds, note_use_re
from .review_anchors import BP, note_source, review_anchors, squeeze, synctex_pages
from .review_layout import comments_tex, review_geometry, review_layout, review_tex
from .synctex import page_rotations, shown_point, shown_size
from .tools import failure, image_pulled, run_tool, tex_argv


# Where the notes go comes from a probe: the last pass of the export again, with the same inputs,
# where \todotxt (and each declared note macro that doesn't go through it: notes.direct_notes) records the spot of
# each note it typesets (\pdfsavepos, written at shipout) instead of nothing (todonotes' boxes are off, as in the
# export; a declared macro that wraps todonotes' \todo shows its note as plain text in the gutter). So that TeX finds the same line breaks, glue and margin kerning, the spaces, kerns and
# penalties before a note in a paragraph come off and go back after the record (in math, a record
# changes no spacing). A record counts only where its line (the innermost hbox) is typeset exactly as
# in the export, by their SyncTeX; other notes, and notes between paragraphs, are placed from the
# export's SyncTeX by source line instead. A note the probe never meets isn't typeset (it is in a
# conditional that is off, say) and is left out. After the last page, the probe also typesets every
# note as the paper shows it (its macros, colors, references), at two sizes, each on a page of its
# own, which the review copy places in the gutters as they are.
REVIEW_PROBE = r"""% latex-workbench: the review copy's probe (build_review in latex_workbench/review.py), read before the document.
\ifdefined\ReadonlyShipoutCounter\else\endinput\fi
\makeatletter
\def\latexworkbench@log#1{\immediate\write-1{latex-workbench|#1}}
\def\latexworkbench@here{\ifdefined\CurrentFile\CurrentFilePath/\CurrentFile\fi|\the\inputlineno}
\def\latexworkbench@strip{\let\latexworkbench@next\relax
  \ifnum\lastnodetype=11 \edef\latexworkbench@tail{\hskip\the\lastskip\relax\unexpanded\expandafter{\latexworkbench@tail}}%
    \unskip\let\latexworkbench@next\latexworkbench@strip\fi
  \ifnum\lastnodetype=12 \edef\latexworkbench@tail{\kern\the\lastkern\relax\unexpanded\expandafter{\latexworkbench@tail}}%
    \unkern\let\latexworkbench@next\latexworkbench@strip\fi
  \ifnum\lastnodetype=13 \edef\latexworkbench@tail{\penalty\the\lastpenalty\relax\unexpanded\expandafter{\latexworkbench@tail}}%
    \unpenalty\let\latexworkbench@next\latexworkbench@strip\fi
  \latexworkbench@next}
% A note's spot (page, position), written at shipout.
\long\def\latexworkbench@record#1{\pdfsavepos\edef\latexworkbench@write{\write-1{latex-workbench|pos|\latexworkbench@here
  |\noexpand\the\ReadonlyShipoutCounter|\noexpand\the\pdflastxpos|\noexpand\the\pdflastypos|\detokenize{#1}}}%
  \latexworkbench@write}
% In a paragraph, the spaces, kerns and penalties before the note go back after the record, so the
% lines break where they did (elsewhere nothing breaks, and they stay before it, as in a cell's template).
% A record stops \ignorespaces (or TeX's look for an optional space), which in the export goes on past
% the vanished note, so the record skips the spaces after it where that is likely: after rigid or
% infinite glue (a template's, or \@esphack's after \label) and at the start of a paragraph (after a
% display), not after a word's space.
\protected\long\def\latexworkbench@mark#1{\begingroup\def\latexworkbench@tail{}\def\latexworkbench@then{}%
  \ifhmode
    \ifnum\lastnodetype<\z@\ifinner\else\def\latexworkbench@then{\ignorespaces}\fi\fi
    \ifnum\lastnodetype=11
      \ifnum\gluestretchorder\lastskip>\z@\def\latexworkbench@then{\ignorespaces}\fi
      \ifdim\gluestretch\lastskip=\z@\ifdim\glueshrink\lastskip=\z@\def\latexworkbench@then{\ignorespaces}\fi\fi
    \fi
    \ifinner\else\latexworkbench@strip\fi
  \fi
  \latexworkbench@record{#1}\latexworkbench@tail\expandafter\endgroup\latexworkbench@then}
\protected\long\def\latexworkbench@seen#1{\latexworkbench@log{seen|\latexworkbench@here|\detokenize{#1}}}
% At the start of a cell, whose template has begun (in a p column, in vertical mode); in the export,
% the look ahead for \omit skipped the spaces after the note.
\protected\long\def\latexworkbench@cell#1{\ifvmode\latexworkbench@seen{#1}\else\latexworkbench@record{#1}\expandafter\ignorespaces\fi}
% Typesetting, not writing to a file or a mark. Where an alignment looks ahead for \noalign or \omit,
% the probe must not start a row or a cell that the export doesn't: between rows, the note is logged
% from a \noalign of its own; at the start of a cell, from a protected macro, which starts the cell
% there, as the note's text does in the build with notes (so \omit can't follow it in a paper that
% builds).
\long\def\latexworkbench@todotxt#1{\ifx\protect\@typeset@protect
  \ifvmode\ifnum\currentgrouptype=6 \noalign{\latexworkbench@seen{#1}}\else\latexworkbench@seen{#1}\fi
  \else\ifnum\ifnum\currentgrouptype=6 \lastnodetype\else0\fi<0 \latexworkbench@cell{#1}\else\latexworkbench@mark{#1}\fi\fi\fi}
\ifcsname tex_shipout:D\endcsname\expandafter\let\expandafter\latexworkbench@shipout\csname tex_shipout:D\endcsname
\else\let\latexworkbench@shipout\shipout\fi
\newbox\latexworkbench@box \newdimen\latexworkbench@wide \newcount\latexworkbench@page
\def\latexworkbench@lines{\let\latexworkbench@next\relax
  \ifnum\lastnodetype=11 \unskip\let\latexworkbench@next\latexworkbench@lines\fi
  \ifnum\lastnodetype=12 \unkern\let\latexworkbench@next\latexworkbench@lines\fi
  \ifnum\lastnodetype=13 \unpenalty\let\latexworkbench@next\latexworkbench@lines\fi
  \ifx\latexworkbench@next\relax\setbox\tw@\lastbox\ifvoid\tw@\else
    \ifhbox\tw@\setbox\tw@\hbox{\unhbox\tw@}\fi
    \ifdim\wd\tw@>\latexworkbench@wide\global\latexworkbench@wide\wd\tw@\fi\let\latexworkbench@next\latexworkbench@lines\fi\fi
  \latexworkbench@next}
\long\def\latexworkbench@size#1#2#3#4{%
  \setbox\latexworkbench@box\vtop{\hsize=<WIDTH>bp\relax\linewidth\hsize\columnwidth\hsize\textwidth\hsize
    \normalfont#3\relax\raggedright\parindent\z@\parskip\z@\leftskip\z@\everypar{}%
    \ifdefined\nolinenumbers\nolinenumbers\fi\leavevmode#4\par}%
  \global\latexworkbench@wide\z@\setbox\z@\vbox{\unvcopy\latexworkbench@box\latexworkbench@lines}%
  \global\advance\latexworkbench@page\@ne
  \latexworkbench@log{snippet|#1|#2|\the\latexworkbench@page|\the\latexworkbench@wide|\the\ht\latexworkbench@box|\the\dp\latexworkbench@box}%
  \ifdim\latexworkbench@wide<\wd\latexworkbench@box\global\latexworkbench@wide\wd\latexworkbench@box\fi
  \begingroup\pdfpagewidth\latexworkbench@wide\pdfpageheight\dimexpr\ht\latexworkbench@box+\dp\latexworkbench@box+1sp\relax
  \pdfhorigin\z@\pdfvorigin\z@\latexworkbench@shipout\box\latexworkbench@box\endgroup}
% \latexworkbenchcite{key}{label}: a citation only in notes, which the export's bibliography leaves out.
\def\latexworkbench@cite#1#2{\global\expandafter\def\csname b@\detokenize{#1}\ifdefined\@extra@binfo\@extra@binfo\fi\endcsname{#2}}
\long\def\latexworkbench@snippet#1#2{\latexworkbench@size{#1}0\footnotesize{#2}\latexworkbench@size{#1}1\scriptsize{#2}}
\def\latexworkbench@color#1#2#3{\ifdefined\convertcolorspec\begingroup
  \ifx\relax#2\relax\extractcolorspecs{#3}\latexworkbench@m\latexworkbench@s\else\def\latexworkbench@m{#2}\def\latexworkbench@s{#3}\fi
  \convertcolorspec\latexworkbench@m\latexworkbench@s{rgb}\latexworkbench@rgb\latexworkbench@log{color|#1|\latexworkbench@rgb}\endgroup\fi}
\def\latexworkbench@notes{\begingroup
  \latexworkbench@log{pages|\the\ReadonlyShipoutCounter}\global\latexworkbench@page\ReadonlyShipoutCounter
  \long\def\todotxt##1{##1}\ifdefined\showtodostrue\showtodostrue\fi<RESTORE>
  \@ifpackageloaded{todonotes}{\renewcommand\todo[2][]{##2}}{}% (off in the probe: a wrapper's note as plain text)
  \let\latexworkbenchsnippet\latexworkbench@snippet\let\latexworkbenchcolor\latexworkbench@color\let\latexworkbenchcite\latexworkbench@cite
  \input{<NOTES>}\endgroup}
\AddToHook{enddocument/afterlastpage}{\latexworkbench@notes}
\AtBeginDocument{\ifdefined\todotxt\let\todotxt\latexworkbench@todotxt\fi\ifdefined\showtodosfalse\showtodosfalse\fi<REPLACE>
  \ifdefined\xspaceaddexceptions\xspaceaddexceptions{\latexworkbench@mark}\fi}% (\xspace looks past a note it expands to nothing)
\makeatother
"""


def start_review(server):
    """/review: the review copy of the current build (build_review), for downloading as
    build/<doc>-review.pdf. Built once per build of the document; until then, its state."""
    pdf = server.default_pdf
    if not os.path.isfile(pdf_path(server.paper_root, pdf)):
        return 409, {"state": "failed", "msg": f"{pdf} has not built yet"}
    with server.download_lock:  # (from however many viewers at once: one build)
        r = server.review
        if waiting := waiting_for_build(server, pdf, r):
            return 200, waiting
        source = str(mtime(pdf_path(server.paper_root, pdf)))
        if r.get("pdf") == pdf and (r.get("state") == "running" or r.get("source") == source):  # (a failure too, until the next build)
            return 200, r
        server.review = {"pdf": pdf, "source": source, "state": "running", "step": "the exact build without notes",
                         "time": time.strftime("%H:%M:%S"), "msg": ""}
        threading.Thread(target=build_review, args=(server, pdf, source), daemon=True).start()
        return 200, server.review


def build_review(server, pdf, source):
    """build/<doc>-review.pdf (see REVIEW_PROBE), built in build/review/<doc>/: the exact export,
    the probe (one pdflatex pass), the layout of the gutters, and a document that places the
    export's pages and the typeset notes with TikZ (one more pass, in .copy/ there: a folder that
    holds only that document and the two PDFs it places). The layout also goes to <doc>-review.json
    there. Then build/<doc>-annotated.pdf, a document there that places the export's pages at their
    own size with the notes as PDF comments (comments_tex: one more pass). Published whole or not at all."""
    root, doc = server.paper_root, pdf[:-4]
    out = os.path.join(root, config.BUILD, "review", doc)
    job = f"{doc}-export"  # (the probe repeats the export's last pass, \jobname included)

    def step(text):
        with server.download_lock:  # (not over a newer review's state: start_review)
            if server.review.get("pdf") == pdf and server.review.get("source") == source:
                server.review = {**server.review, "step": text}

    def keep(export):  # the export's PDF and SyncTeX, and the inputs of its last pass, for the probe
        build_folder(root, os.path.join("review", doc))  # (again after the export's containers, as before each write here)
        for src, name in ((os.path.join(root, config.BUILD, f"{job}.pdf"), "export.pdf"),
                          (os.path.join(export, f"{job}.synctex.gz"), "export.synctex.gz")):
            if not copy_output(src, os.path.join(out, name)):
                raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), src)
        shutil.copytree(os.path.join(export, "inputs"), out, dirs_exist_ok=True, ignore=links_in)

    with server.review_lock:  # (one at a time: they share build/review/<doc>/)
        try:
            if config.SHARED and not image_pulled():  # (said plainly, rather than as a pdflatex failure with no log)
                raise RuntimeError(f"{config.IMAGE_MISSING}; until then there is no copy with notes in the margin"
                                   " (never the host's TeX here)")
            notes = review_notes(root, pdf)
            if not notes:
                raise RuntimeError("the paper has no notes to show (resolved ones and protected markers don't count)")
            build_folder(root, os.path.join("review", doc), fresh=True)  # (never through a link in build/)
            exact_export(server, pdf, keep)
            step("placing the notes")
            area = layout(root, pdf) or {"W": 612, "H": 792, "left": 72, "top": 72, "bottom": 720, "width": 468, "columns": 1}
            geo = review_geometry(area)
            probe = run_probe(server, out, job, doc, notes, geo)
            placed = review_anchors(root, out, notes, probe, area)
            if not placed:
                raise RuntimeError("none of the notes is typeset (are they all in parts the document leaves out?)")
            pages = len(synctex_pages(os.path.join(out, "export.synctex.gz")))
            # (a turned page, such as a landscape one, is placed as it is shown, as \includegraphics shows it)
            turns = page_rotations(os.path.join(out, "export.pdf"))
            for n in placed:
                n["x"], n["y"] = (round(c, 2) for c in shown_point(turns.get(n["page"]), n["x"], n["y"]))
            plan = review_layout(placed, probe, geo, pages, project_macros(root, fls_file(root, pdf)),
                                 {page: shown_size(turn) for page, turn in turns.items()})
            step("typesetting the review copy")
            build_folder(root, os.path.join("review", doc))
            with create_output(os.path.join(out, f"{doc}-review.json")) as f:
                f.write(json.dumps(plan, indent=1).encode())
            # (TeX takes packages from its working folder first, and the paper's TeX writes into out: the last pass
            # runs in a folder made only now, with a name that starts with a dot, which no TeX run of the paper's can
            # write into either, as openout_any=p refuses it)
            copy = os.path.join(out, ".copy")
            os.makedirs(copy)
            for name in ("export.pdf", "probe.pdf"):
                if os.path.exists(os.path.join(out, name)):
                    os.replace(os.path.join(out, name), os.path.join(copy, name))

            def typeset(job, source, pages, what):
                build_folder(root, os.path.join("review", doc, ".copy"))
                with create_output(os.path.join(copy, f"{job}.tex")) as f:
                    f.write(source.encode("utf-8"))
                code, _ = run_tool(tex_argv(server, "pdflatex", "-interaction=batchmode", "-halt-on-error", f"{job}.tex"), copy,
                                   kind="review")
                if code is None:
                    raise subprocess.TimeoutExpired("pdflatex", 600)
                log = read_output(root, os.path.join(copy, f"{job}.log")) or ""
                written = re.search(r"Output written on .*?\((\d+) pages?", log.replace("\n", ""))
                if code != 0 or not written or int(written.group(1)) != pages:
                    raise RuntimeError(f"{what} didn't build ({first_error(log) or f'see {os.path.relpath(copy, root)}/{job}.log'})")
            colors = probe.get("colors", {})
            typeset(f"{doc}-review", review_tex(plan, geo, colors), plan["pages"], "the review copy")
            typeset(f"{doc}-annotated", comments_tex(plan, colors, time.strftime("%Y%m%d%H%M%S")), plan["paper"],
                    "the copy with the notes as comments")
            os.replace(os.path.join(copy, f"{doc}-annotated.pdf"), os.path.join(root, config.BUILD, f"{doc}-annotated.pdf"))
            os.replace(os.path.join(copy, f"{doc}-review.pdf"), os.path.join(root, config.BUILD, f"{doc}-review.pdf"))
            state = {"state": "done", "version": str(mtime(os.path.join(root, config.BUILD, f"{doc}-review.pdf"))),
                     "notes": len(plan["notes"]), "approximate": sum(n["how"] != "exact" for n in plan["notes"]),
                     "continued": sum(n["top"] is None for n in plan["notes"])}
        except Exception as e:  # (shown in the viewer)
            state = {"state": "failed", "msg": failure(server, e)}
    with server.download_lock:  # (not over a newer review's state: start_review)
        if server.review.get("pdf") == pdf and server.review.get("source") == source:
            server.review = {**server.review, **state}


def review_notes(paper_root, pdf_name):
    """The notes the review copy shows, in source order: [{id, macro, author, file, line, col, last,
    call, body, typeset}]: not resolved notes (commented out), notes in \\iffalse blocks, notes inside
    another note (they show in it), or LATEX_WORKBENCH_PROTECTED markers. call is the note as written and
    body its argument, as Latin-1 (the file's bytes as they are); typeset is what its macro hands to
    \\todotxt (a declared one that doesn't go through it: its argument), squeezed (to tell apart notes of two
    authors with the same text), or None."""
    files = project_tex_files(paper_root, fls_file(paper_root, pdf_name))
    texts, declared = [read_tex(p) for p in files], declared_notes(files)
    kinds, direct = note_kinds(texts, declared), direct_notes(texts, declared)
    if not kinds:
        return []
    templates = {}  # (note macro: what it hands \todotxt, or a declared one its own original, with #1 in it)
    for text in texts:
        for macro, body in note_definitions(text):
            at = re.search(r"\\todotxt\s*(?=\{)", body)
            if at:
                templates[macro] = brace_group(body, at.end())[0]
            elif macro in direct:
                templates[macro] = "#1"
    use, found = note_use_re(kinds), []
    for path in files:
        try:
            with open(path, "rb") as f:
                raw = f.read().decode("latin-1")
        except OSError:
            continue
        text = blank_comments(raw)
        for start, end in false_blocks(text):
            text = text[:start] + re.sub(r"[^\n]", " ", text[start:end]) + text[end:]
        inside = 0
        for m in use.finditer(text):
            if m.start() < inside:
                continue
            inside = end = brace_group(text, m.end())[1]
            if config.PROTECTED_RE and config.PROTECTED_RE.search(text[m.start():end]):
                continue
            body = raw[m.end() + 1:end - 1]
            template = templates.get(m.group(1))
            found.append({"id": len(found) + 1, "macro": m.group(1), "author": kinds[m.group(1)],
                          "file": os.path.relpath(path, paper_root), "line": text.count("\n", 0, m.start()) + 1,
                          "col": m.start() - text.rfind("\n", 0, m.start()) - 1, "last": text.count("\n", 0, end) + 1,
                          "call": raw[m.start():end], "body": body,
                          "typeset": squeeze(note_source(template.replace("#1", body))) if template is not None else None})
    return found


def run_probe(server, out, job, doc, notes, geo):
    """The probe pass (REVIEW_PROBE) in out/, from the inputs of the export's last pass. Returns what
    its log records: {pages, pos: [[file, line, page, x, y, tex]], seen: [[file, line, tex]],
    snippets: {id: {size: [page, width, height, depth]}}, colors: {macro: [r, g, b]}}, with x, y in
    points from the page's top left, and sizes in points (width: of the widest line, which may be less
    than the page's, or more than the width set); {} if it didn't get as far as the notes. Raises
    RuntimeError for a log past OUTPUT_LIMIT."""
    rel = os.path.relpath(out, server.paper_root)
    with create_output(os.path.join(out, "probe.tex")) as f:  # (never through a link in build/)
        files = project_tex_files(server.paper_root, fls_file(server.paper_root, f"{doc}.pdf"))
        direct = direct_notes([read_tex(p) for p in files], declared_notes(files))  # (letters only: latex_report.declared_notes)
        f.write(REVIEW_PROBE.replace("<WIDTH>", f"{geo['snippet']:.2f}").replace("<NOTES>", f"{rel}/notes").replace(
            "<REPLACE>", "".join(rf"\ifdefined\{m}\let\latexworkbench@orig@{m}\{m}\let\{m}\latexworkbench@todotxt\fi" for m in direct)).replace(
            "<RESTORE>", "".join(rf"\ifdefined\latexworkbench@orig@{m}\let\{m}\latexworkbench@orig@{m}\fi" for m in direct)).encode())
    with io.TextIOWrapper(create_output(os.path.join(out, "notes.tex")), encoding="latin-1") as f:
        for macro, (model, spec) in note_colors(server.paper_root, f"{doc}.pdf", {n["macro"] for n in notes}).items():
            f.write(f"\\latexworkbenchcolor{{{macro}}}{{{model}}}{{{spec}}}\n")
        for key, label in note_citations(server.paper_root, f"{doc}.pdf", os.path.join(out, f"{job}.bbl"), notes).items():
            f.write(f"\\latexworkbenchcite{{{key}}}{{{label}}}\n")
        for n in notes:
            f.write(f"\\latexworkbenchsnippet{{{n['id']}}}{{{n['call']}}}\n")
    code, _ = run_tool(tex_argv(server, "pdflatex", "-interaction=batchmode", "-file-line-error", "-synctex=1",
                                f"-output-directory={out}", f"-jobname={job}",
                                f"\\PassOptionsToPackage{{disable}}{{todonotes}}\\input{{{rel}/probe}}\\input{{{doc}}}"),
                       server.paper_root, kind="probe", env={**os.environ, "max_print_line": "1000000"})
    if code is None:
        return {}
    probe = {"pos": [], "seen": [], "snippets": {}, "colors": {}, "synctex": os.path.join(out, f"{job}.synctex.gz")}
    log = os.path.join(out, f"{job}.log")
    f = open_output(log)  # (in shared mode, never through a link)
    if f is None:
        return {}
    with f:
        if os.fstat(f.fileno()).st_size > config.OUTPUT_LIMIT:
            raise RuntimeError(too_big(os.path.relpath(log, server.paper_root), config.OUTPUT_LIMIT))
        try:  # (only its records, and the line that says how many pages it wrote)
            lines = [line.decode("latin-1").rstrip("\r\n") for line in f if line.startswith((b"latex-workbench|", b"Output written on "))]
        except OSError:
            return {}
    for line in lines:
        if not line.startswith("latex-workbench|"):
            continue
        kind, *fields = line[len("latex-workbench|"):].split("|")
        try:
            if kind == "pos":
                path, ln, page, x, y = fields[:5]
                probe["pos"].append([os.path.normpath(path.lstrip("/")), int(ln), int(page), int(x) / 65536 * BP,
                                     geo["H"] - int(y) / 65536 * BP, "|".join(fields[5:])])
            elif kind == "seen":
                probe["seen"].append([os.path.normpath(fields[0].lstrip("/")), int(fields[1]), "|".join(fields[2:])])
            elif kind == "snippet":
                size = [float(v[:-2]) * BP for v in fields[3:6]]
                probe["snippets"].setdefault(int(fields[0]), {})[int(fields[1])] = [int(fields[2]), *size]
            elif kind == "color":
                probe["colors"][fields[0]] = [round(float(v), 4) for v in fields[1].split(",")]
            elif kind == "pages":
                probe["pages"] = int(fields[0])
        except (ValueError, IndexError):
            continue
    if "pages" not in probe:  # (it stopped before the notes: nothing it recorded can be trusted to be complete)
        return {}
    written = next(filter(None, (re.match(r"Output written on .*?\((\d+) pages?", line) for line in lines)), None)
    probe["pdf"] = os.path.isfile(os.path.join(out, f"{job}.pdf")) and bool(written) and int(written.group(1)) == (
        probe["pages"] + sum(len(s) for s in probe["snippets"].values()))
    if probe["pdf"]:
        os.replace(os.path.join(out, f"{job}.pdf"), os.path.join(out, "probe.pdf"))
    return probe


CITE_RE = re.compile(r"\\[a-zA-Z]*cite[a-zA-Z]*\*?\s*(?:\[[^\]]*\]\s*){0,2}\{([^{}]*)\}")
BIBITEM_RE = re.compile(r"\\bibitem\s*(?:\[(?:[^\[\]]|\[[^\]]*\])*\])?\s*\{([^{}]*)\}")


def note_citations(paper_root, pdf_name, bbl, notes):
    """{key: label} for the citations in notes that the export's bibliography (bbl) leaves out, being
    cited only in notes: the label they have in the build with notes, as natbib's authors and year
    (their number, or a numeric label, would point to another entry of the export's bibliography),
    else their key. As Latin-1, like the notes."""
    bibliography = read_output(paper_root, bbl, "latin-1")
    if bibliography is None:  # (no bibliography from BibTeX: \bibitem in the document, notes or not)
        return {}
    listed = set(BIBITEM_RE.findall(bibliography))
    keys = {k.strip() for n in notes for m in CITE_RE.finditer(n["body"]) for k in m.group(1).split(",")} - listed - {""}
    aux = read_output(paper_root, job_file(paper_root, pdf_name, ".aux"), "latin-1") or ""
    labels = {}
    for m in re.finditer(r"\\bibcite\{([^{}]*)\}(?=\{)", aux):
        labels[m.group(1)] = brace_group(aux, m.end())[0]
    found = {}
    for key in sorted(keys):
        label, name = labels.get(key, ""), escape_note(key)
        if label.startswith("{") and brace_group(label, 0)[1] < len(label):  # (natbib: {number}{year}{{authors}}{{full}})
            found[key] = "{" + name + "}" + label[brace_group(label, 0)[1]:]
        else:
            found[key] = label if label and not label.strip().isdigit() else name
    return found

