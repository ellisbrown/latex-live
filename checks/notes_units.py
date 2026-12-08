"""The unit checks of the note styles beyond \\todotxt's: the definitions that make a note macro (note_definition_checks),
the macros a paper declares in a comment and what the notes views make of them, the Notes tab's hint, and the
notes-free build's blanking (declared_checks); fallback definitions of note macros and colors, which TeX ignores
for what is defined already (fallback_checks); which of their notes viewers see in shared mode, as recorded by
shown_tex, with the host's pdflatex (declared_shown_checks); and todonotes, in the TeX Live image (todonotes_checks)."""

import hashlib
import os
import re
import shutil
import subprocess
import tempfile

from .base import PACKAGE, fail, ok
from .helpers import fake_server, put, texlive_image


# A paper in the \todotxt style and with declared note macros, in a file of their own (macros.tex), of each
# definition form; the line numbers matter (DECLARED_SHOWN).
DECLARED_PAPER = r"""\documentclass{article}
\usepackage{xcolor,xparse,hyperref}
\newif\ifshowtodos \showtodostrue
\newcommand{\todotxt}[1]{\ifshowtodos\textcolor{red}{#1}\fi}
\newcommand{\eb}[1]{\todotxt{[EB: #1]}}\input{macros}
\begin{document}
\section{Start \ab{in a title}}
Words here, on a scratch paper. \ab{shown ab} \eb{shown eb}
\cd{fix
} \iffalse\ab{fix}\fi
\ef{a document command} and \gh{a def} and \TODO{switched off}
\iffalse\cd{hidden cd}\fi \ij{robust}
\end{document}
"""
DECLARED_MACROS = r"""% latex-workbench: notes \ab \cd \ef, \gh \TODO \ij \nope \x1 \ab}\input{x}
\newcommand{\ab}[1]{\textcolor{blue}{[AB: #1]}}
\newcommand{\cd}[1]{\textcolor{teal}{[CD: #1]}}
\NewDocumentCommand{\ef}{m}{{\color{purple}[EF]: #1}}
\long\def\gh#1{\textbf{GH:} #1}
\newcommand{\TODO}[1]{\textbf{\color{red}[TODO: #1]}}
\renewcommand{\TODO}[1]{}
\DeclareRobustCommand{\ij}[1]{\textcolor{olive}{IJ: #1}}
\newcommand{\nope}[2]{#2}
"""
# (macro that records it, line, what it hands that macro): the notes the PDF shows. \ab{fix}, in \iffalse on the line
# where \cd{fix} ends, hashes as \cd's does; \TODO's kill switch drops its argument.
DECLARED_SHOWN = {("ab", 7, "in a title"), ("ab", 8, "shown ab"), ("todotxt", 8, "[EB: shown eb]"), ("cd", 10, "fix"),
                  ("ef", 11, "a document command"), ("gh", 11, "a def"), ("ij", 12, "robust")}


def digest(text):
    return hashlib.md5(re.sub(r"\s+", "", text).encode()).hexdigest()


def note_definition_checks():
    """The definitions of one argument that make a note macro (latex_report.NOTE_DEF_RE, notes.note_definitions):
    \\newcommand and its kin, \\DeclareRobustCommand, \\def and \\gdef with #1 right before the body, document commands
    of one m argument; not two arguments, an optional one, a delimited or second parameter, \\edef. A use of a note macro
    is not its name in \\NewDocumentCommand\\ab{m}."""
    from latex_workbench import notes
    want = {r"\newcommand{\aa}[1]{A}": "aa", r"\renewcommand*{\ab}[1]{A}": "ab", r"\providecommand\ac[1]{A}": "ac",
            r"\newcommand { \ad } [1] {A}": "ad", r"\DeclareRobustCommand{\ae}[1]{A}": "ae", r"\def\af#1{A}": "af",
            r"\long\def\ag#1{A}": "ag", r"\gdef\ah#1{A}": "ah", r"\protected\def \ai#1{A}": "ai",
            r"\def\an #1{A}": "an",
            r"\NewDocumentCommand{\aj}{m}{A}": "aj", r"\RenewDocumentCommand\ak{ +m }{A}": "ak",
            r"\ProvideDocumentCommand{\al}{m}{A}": "al", r"\DeclareDocumentCommand{\am}{+m}{A}": "am"}
    for text, name in want.items():
        found = list(notes.note_definitions(text))
        if found != [(name, "A")]:
            fail(f"{text} defines the one-argument macro \\{name}, but note_definitions found {found}")
    for text in (r"\newcommand{\ba}[2]{A}", r"\newcommand{\bb}[1][x]{A}", r"\newcommand{\bc}{A}", r"\def\bd#1#2{A}",
                 r"\def\be#1.{A}", r"\def\bf#1 {A}", r"\edef\bg#1{A}", r"\NewDocumentCommand{\bh}{O{x}m}{A}",
                 r"\NewDocumentCommand{\bi}{mm}{A}", r"\NewDocumentCommand{\bj}{s m}{A}", r"\newcommand{\b1}[1]{A}"):
        if list(notes.note_definitions(text)):
            fail(f"{text} is no one-argument macro, but note_definitions found {list(notes.note_definitions(text))}")
    uses = [m.group(1) for m in notes.note_use_re({"ab": "AB"}).finditer("\\NewDocumentCommand\\ab{m}{x} \\ab{note} \\ab {two}"
                                                                        "\\RenewDocumentCommand\n\t\\ab{ +m }{x}")]
    if uses != ["ab", "ab"]:
        fail(f"note_use_re takes \\NewDocumentCommand\\ab{{m}}'s argument spec for a note, or misses a use: {uses}")
    ok("a note macro is one of one argument: \\newcommand and its kin, \\DeclareRobustCommand, \\def with #1 right before"
       " its body, a document command of one m argument (not two, optional, delimited)")


def declared_checks():
    """The note macros a paper declares ("% latex-workbench: notes \\ab \\cd"; not "% latex-live: notes ...", its form
    before 0.5.0), in any file it reads: names of letters only,
    at most MAX_DECLARED (the rest, and other words, are rejected); those it defines with one argument are note macros,
    labelled by their bold or tagged "XX:", beside \\todotxt's (whose labels stay as they were); the notes-free build
    blanks them (only them, by name) and todonotes' boxes, and has_notes counts them, but not todonotes alone. The Notes
    tab's hint suggests the declaration for note-like macros of a paper without note macros (not a macro that only
    colors), and names what a declaration names that is no note macro."""
    from latex_workbench import latex_report
    from latex_workbench import config, notes
    names, rejected = latex_report.declared_notes([DECLARED_MACROS, "%latex-workbench: notes \\TODO\n  %  latex-workbench:notes \\kl % \\mn\n"
                                                   "\\section{x} % latex-workbench: notes \\op\n% latex-workbench: notesx \\qr\n"
                                                   "% latex-live: notes \\st\n% latex-livex: notes \\uv\n"])
    if names != ["ab", "cd", "ef", "gh", "TODO", "ij", "nope", "kl"] or rejected != ["\\x1", "\\ab}\\input{x}"]:
        fail(f"declared_notes: {names}, rejected {rejected}")
    many = latex_report.declared_notes(["% latex-workbench: notes " + " ".join(f"\\m{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(70))
                                        + " \\todotxt"])
    if len(many[0]) != latex_report.MAX_DECLARED or len(many[1]) != 7 or "\\todotxt" not in many[1]:
        fail(f"declared_notes past MAX_DECLARED, or of \\todotxt: {len(many[0])} names, rejected {many[1]}")
    texts = [DECLARED_PAPER, DECLARED_MACROS]
    off = latex_report.notes_off(texts)
    blanked = re.findall(r"\\ifdefined\\([a-zA-Z]+)\\long\\def\\\1##1\{\}\\fi", off)
    if not off.startswith(latex_report.NOTES_OFF) or "\\PassOptionsToPackage{disable}{todonotes}" not in latex_report.NOTES_OFF \
            or blanked != ["ab", "cd", "ef", "gh", "TODO", "ij"] or "nope" in off or "input" in off:
        fail(f"notes_off of a paper with declared note macros: {off}")
    todonotes = "\\documentclass{article}\\usepackage{todonotes}\n\\begin{document}\\todo{x}\\end{document}\n"
    if latex_report.notes_off([todonotes]) != latex_report.NOTES_OFF:
        fail("notes_off of a paper with todonotes only adds to NOTES_OFF")
    with tempfile.TemporaryDirectory(prefix="latex-workbench-check-") as root:
        for name, text in (("main.tex", DECLARED_PAPER), ("macros.tex", DECLARED_MACROS), ("only.tex", todonotes),
                           ("plain.tex", "\\newcommand{\\ab}[1]{\\textcolor{blue}{[AB: #1]}}\n")):
            put(os.path.join(root, name), text)
        paths = lambda *names: [os.path.join(root, n) for n in names]
        if not latex_report.has_notes(paths("main.tex", "macros.tex")) or latex_report.has_notes(paths("only.tex")) \
                or latex_report.has_notes(paths("plain.tex")) or not latex_report.has_notes(paths("macros.tex")):
            fail("has_notes counts todonotes alone, or an undeclared color macro, or misses declared note macros")
        put(os.path.join(root, config.BUILD, "main-live.fls"), f"PWD {root}\nINPUT main.tex\nINPUT macros.tex\n")
        kinds = notes.paper_note_kinds(root, "main.pdf")
        if kinds != {"eb": "eb", "ab": "AB", "cd": "CD", "ef": "EF", "gh": "GH", "TODO": "TODO", "ij": "IJ"}:
            fail(f"the note macros of a paper that declares some: {kinds}")
        found = [(n["macro"], n["text"]) for n in notes.notes(root, "main.pdf")]
        if found != [("ab", "in a title"), ("ab", "shown ab"), ("eb", "shown eb"), ("cd", "fix"), ("ab", "fix"),
                     ("ef", "a document command"), ("gh", "a def"), ("TODO", "switched off"), ("cd", "hidden cd"), ("ij", "robust")]:
            fail(f"the notes of a paper with declared note macros: {found}")
        colors = {a["macro"]: a["color"] for a in notes.note_authors(root, "main.pdf")}
        if colors.get("ab") != "#0000ff" or colors.get("cd") != "#008080" or colors.get("gh") is not None:
            fail(f"the declared note macros' colors: {colors}")
        if notes.note_hint(root, "main.pdf") != {"suggest": "", "ignored": ["\\x1", "\\ab}\\input{x}", "\\nope"]}:
            fail(f"the Notes tab's hint for a paper with note macros: {notes.note_hint(root, 'main.pdf')}")
        put(os.path.join(root, "main.tex"), "\\documentclass{article}\n\\newcommand{\\ab}[1]{\\textcolor{blue}{[AB: #1]}}\n"
            "\\newcommand{\\cd}[1]{{\\color{red} [CD]: #1}}\\newcommand{\\blue}[1]{\\textcolor{blue}{#1}}\n"
            "\\newcommand{\\TODO}[1]{\\textbf{\\color{red}[TODO: #1]}}\\newcommand{\\note}[1]{\\textcolor{red}{#1}}\n"
            "\\newcommand{\\figref}[1]{Fig.~\\ref{fig:#1}}\\newcommand{\\secref}[1]{Sec.: \\ref{#1}}\\newcommand{\\ef}[1]{{\\bfseries EF: #1}}\n"
            "\\begin{document}\\ab{one}\\blue{1.5}\\end{document}\n")
        put(os.path.join(root, config.BUILD, "main-live.fls"), f"PWD {root}\nINPUT main.tex\n")
        hint = notes.note_hint(root, "main.pdf")
        if hint != {"suggest": "% latex-workbench: notes \\ab \\cd \\TODO \\note \\ef", "ignored": []} or notes.notes(root, "main.pdf"):
            fail(f"the Notes tab's hint for a paper with note-like macros and no note macros: {hint}")
    ok("declared note macros (letters only, at most 64) count as notes beside \\todotxt's, labelled from their tags; the"
       " notes-free build blanks them and todonotes' boxes; the Notes tab's hint suggests the declaration for note-like"
       " macros, never for one that only colors, and names declarations that make no note macro")


def fallback_checks():
    """A fallback definition counts only where nothing is defined already, as in TeX: a \\providecommand of a note
    macro defined before it, with a color or none, leaves it as it was (notes.note_colors, reading the definitions in
    TeX's order through \\input, and those of a file not reached that way only for what is still undefined), and so
    does a \\providecolor of a name xcolor defines (notes.defined_colors): its base colors always, the dvipsnames and
    svgnames only when the build read the file of their option (notes.NAME_FILES); one of a name the paper doesn't
    load is the paper's own."""
    from latex_workbench import config, notes
    with tempfile.TemporaryDirectory(prefix="latex-workbench-check-") as root:
        put(os.path.join(root, "main.tex"),
            "\\documentclass{article}\\usepackage{xcolor}\\newcommand{\\todotxt}[1]{#1}\\input{macros}\n"
            "\\newcommand{\\ab}[1]{\\todotxt{\\textcolor{red}{[AB: #1]}}}\\providecommand{\\ab}[1]{\\todotxt{\\textcolor{blue}{#1}}}\n"
            "\\newcommand{\\cd}[1]{\\todotxt{[CD: #1]}}\\providecommand{\\cd}[1]{\\todotxt{\\textcolor{blue}{#1}}}\n"
            "\\providecommand{\\ef}[1]{\\todotxt{\\textcolor{teal}{#1}}}\\renewcommand{\\gh}[1]{\\todotxt{\\textcolor{Emerald}{#1}}}\n"
            "\\providecolor{Crimson}{RGB}{10,200,30}\\providecolor{Emerald}{HTML}{0A0B0C}\\providecolor{Orange}{RGB}{1,2,3}\n"
            "\\providecolor{red}{RGB}{0,0,0}\\newcommand{\\ij}[1]{\\todotxt{\\textcolor{Crimson}{#1}}}\n"
            "\\NewDocumentCommand{\\kl}{m}{\\todotxt{\\textcolor{red}{#1}}}\\ProvideDocumentCommand{\\kl}{m}{\\todotxt{\\textcolor{blue}{#1}}}\n"
            "\\providecommand{\\mn}[1]{\\todotxt{\\textcolor{red}{#1}}}\\renewcommand{\\op}[1]{\\todotxt{\\textcolor{teal}{#1}}}\n")
        put(os.path.join(root, "macros.tex"), "\\providecommand{\\gh}[1]{\\todotxt{\\textcolor{blue}{#1}}}\n"
            "\\providecommand{\\mn}[1]{\\todotxt{\\textcolor{blue}{#1}}}\\newcommand{\\op}[1]{\\todotxt{\\textcolor{red}{#1}}}\n")
        put(os.path.join(root, "extra.tex"), "\\newcommand{\\op}[1]{\\todotxt{\\textcolor{red}{#1}}}"
            "\\newcommand{\\qr}[1]{\\todotxt{\\textcolor{blue}{#1}}}\n")  # (read, but not through \\input)
        fls = os.path.join(root, config.BUILD, "main-live.fls")
        svg, dvips = "INPUT /texlive/tex/latex/xcolor/svgnam.def\n", "INPUT /texlive/tex/latex/graphics/dvipsnam.def\n"
        for loaded, want_defined, want_colors in (
                ("", {"Crimson", "Emerald", "Orange"}, {"gh": "#0a0b0c", "ij": "#0ac81e"}),
                (svg, {"Emerald"}, {"gh": "#0a0b0c", "ij": "#dc143c"}),
                (dvips, {"Crimson"}, {"gh": "#00b1a0", "ij": "#0ac81e"}),
                (svg + dvips, set(), {"gh": "#00b1a0", "ij": "#dc143c"})):
            put(fls, f"PWD {root}\nINPUT main.tex\n{loaded}INPUT macros.tex\nINPUT extra.tex\n")
            defined = set(notes.defined_colors(root, "main.pdf"))
            colors = {a["macro"]: a["color"] for a in notes.note_authors(root, "main.pdf")}
            if defined != want_defined or colors != {"ab": "#ff0000", "cd": None, "ef": "#008080", "kl": "#ff0000", "mn": "#0000ff",
                                                     "op": "#008080", "qr": "#0000ff", **want_colors}:
                fail(f"fallback definitions with {loaded.split() or 'no name files'} read: the paper's colors are"
                     f" {sorted(defined)}, the note macros' {colors}")
    ok("a \\providecommand of a note macro defined already (in TeX's order through \\input) leaves its color (or none),"
       " and a \\providecolor counts only for a name xcolor doesn't define: not its base colors, nor the dvipsnames or"
       " svgnames when the paper loads them")


def declared_shown_checks():
    """Which notes of declared note macros viewers see in shared mode (notes.shown_notes): only those whose record
    names the note's own macro, so that a hidden \\ab{fix} in \\iffalse beside a typeset \\cd{fix} (the same digest)
    stays hidden; with the host's pdflatex, shown_tex records just DECLARED_SHOWN (one robust macro, a document command,
    a \\def; none for a kill switch, \\iffalse, or a macro of two arguments) and changes neither the PDF's text nor the
    .aux, and the notes-free build drops every note."""
    from latex_workbench import latex_report
    from latex_workbench import config, notes
    with tempfile.TemporaryDirectory(prefix="latex-workbench-check-") as tmp:
        root = os.path.join(tmp, "paper")
        put(os.path.join(root, "main.tex"), DECLARED_PAPER)
        put(os.path.join(root, "macros.tex"), DECLARED_MACROS)
        put(os.path.join(root, config.BUILD, "main-live.fls"), f"PWD {root}\nINPUT main.tex\nINPUT macros.tex\n")
        put(os.path.join(root, "main.pdf"), "%PDF-1.4\n")
        st = os.stat(os.path.join(root, "main.pdf"))
        published = {"mtime": st.st_mtime_ns, "size": st.st_size}
        sources = notes.source_digests(root, "main.pdf")
        found = notes.notes(root, "main.pdf")

        def seen(records):
            server = fake_server(root, shared={"published": published, "shown": {"published": published, "records": records,
                                                                                 "sources": sources}})
            return {(n["macro"], n["text"]) for n in notes.shown_notes(server, "main.pdf", found)}
        want = {("ab", "in a title"), ("ab", "shown ab"), ("eb", "shown eb"), ("cd", "fix"), ("ef", "a document command"),
                ("gh", "a def"), ("ij", "robust")}
        records = [("main.tex", line, macro, digest(text)) for macro, line, text in DECLARED_SHOWN]
        if seen(records) != want:
            fail(f"viewers would see {sorted(seen(records))}, not the notes the PDF shows: {sorted(want)}")
        if seen([("main.tex", 10, "cd", digest("fix"))]) != {("cd", "fix")}:
            fail(f"a record of \\cd{{fix}} shows the hidden \\ab{{fix}} in \\iffalse on its line: {seen([('main.tex', 10, 'cd', digest('fix'))])}")
        if seen([("main.tex", 10, "todotxt", digest("fix")), ("main.tex", 10, "TODO", digest("switched off"))]):
            fail("a record of another macro (\\todotxt), or of a declared macro before its note, shows a note")
        if not shutil.which("pdflatex"):
            print("skip: no pdflatex here, so shown_tex is not run with declared note macros", flush=True)
            return
        build = os.path.join(root, config.BUILD)
        raw = [DECLARED_PAPER, DECLARED_MACROS]
        direct = notes.direct_notes([latex_report.TEX_COMMENT_RE.sub("", t) for t in raw], latex_report.declared_notes(raw)[0])
        if sorted(direct) != ["TODO", "ab", "cd", "ef", "gh", "ij"]:
            fail(f"the declared note macros that shown_tex wraps (not those that go through \\todotxt): {sorted(direct)}")
        logs = {}
        for job, pre in (("main-live", notes.shown_tex("k3y", direct)), ("main-plain", ""), ("main-off", latex_report.notes_off(raw))):
            for _ in range(2):
                subprocess.run(["pdflatex", "-interaction=batchmode", f"-output-directory={build}", f"-jobname={job}",
                                f"{pre}\\input{{main}}"], cwd=root, env={**os.environ, "max_print_line": "10000"},
                               capture_output=True, timeout=120)
            with open(os.path.join(build, f"{job}.log"), errors="replace") as f:
                logs[job] = f.read()
            if not os.path.isfile(os.path.join(build, f"{job}.pdf")):
                fail(f"the build {job} of a paper with declared note macros made no PDF: {logs[job][-1500:]}")
        records = notes.note_records(logs["main-live"], "k3y")
        texts = {digest(text): text for _, _, text in DECLARED_SHOWN}
        got = {(macro, line, texts.get(d, d)) for _, line, macro, d in records}
        if got != DECLARED_SHOWN or seen(records) != want:
            fail(f"shown_tex with declared note macros recorded {sorted(got)}, not {sorted(DECLARED_SHOWN)}; viewers would see"
                 f" {sorted(seen(records))}")
        with open(os.path.join(build, "main-live.aux")) as a, open(os.path.join(build, "main-plain.aux")) as b:
            if a.read() != b.read():
                fail("shown_tex changes the .aux of a paper with declared note macros")
        if shutil.which("pdftotext"):
            text = {job: subprocess.run(["pdftotext", os.path.join(build, f"{job}.pdf"), "-"], capture_output=True, text=True).stdout
                    for job in ("main-live", "main-plain", "main-off")}
            if text["main-live"] != text["main-plain"]:
                fail("shown_tex changes the PDF's text of a paper with declared note macros")
            if re.search(r"AB:|EB:|CD:|EF\]|GH:|IJ:|TODO", text["main-off"]) or "Words here" not in text["main-off"]:
                fail(f"the notes-free build of a paper with declared note macros: {text['main-off'][:300]!r}")
    ok("viewers see a declared note macro's notes only from records of that macro (a hidden \\ab{fix} beside a typeset"
       " \\cd{fix} stays hidden); shown_tex records each form's typeset notes, none behind a kill switch or \\iffalse, and"
       " changes nothing else; the notes-free build drops them all")


# A paper with todonotes: a per-author wrapper of \todo, declared, in the margin and inline, a bare \todo and
# \missingfigure, and a \todotxt note; <OPTIONS>: the package's.
TODONOTES_PAPER = r"""\documentclass{article}
\usepackage{xcolor}
\usepackage<OPTIONS>{todonotes}
\newcommand{\todotxt}[1]{\textcolor{red}{#1}}
\newcommand{\eb}[1]{\todotxt{[EB: #1]}}
% latex-workbench: notes \todoAB \todoABi
\newcommand{\todoAB}[1]{\todo[color=green!40]{AB: #1}}
\newcommand{\todoABi}[1]{\todo[inline,color=green!40]{AB: #1}}
\begin{document}
Words of a paragraph with a margin note. \todoAB{in the margin}
\todoABi{inline one}
\todo{a bare todo} \eb{an eb note} \missingfigure{a lost figure}
\end{document}
"""


def todonotes_checks():
    """todonotes, in the TeX Live image (the notes-free build's and shared mode's TeX): a declared one-argument wrapper of
    \\todo builds under shown_tex and records its notes, in the margin and inline (its record goes into TikZ's node),
    and none with todonotes' disable option; the notes-free build drops todonotes' boxes, \\missingfigure and the
    \\todotxt note, and keeps the text."""
    from latex_workbench import latex_report
    from latex_workbench import config, notes
    image, pulled = texlive_image()
    if not pulled:
        print(f"skip: no {image} here, so todonotes is not checked", flush=True)
        return
    with tempfile.TemporaryDirectory(prefix="latex-workbench-check-") as root:
        build = os.path.join(root, config.BUILD)
        os.makedirs(build)

        def run(job, options, pre):
            paper = TODONOTES_PAPER.replace("<OPTIONS>", options)
            put(os.path.join(root, "main.tex"), paper)
            subprocess.run([os.path.join(PACKAGE, "tex-exec"), image, root, "pdflatex", "-interaction=batchmode",
                            f"-output-directory={build}", f"-jobname={job}", f"{pre}\\input{{main}}"], cwd=root,
                           env={**os.environ, "max_print_line": "10000"}, capture_output=True, timeout=300)
            with open(os.path.join(build, f"{job}.log"), errors="replace") as f:
                log = f.read()
            if "File `todonotes.sty' not found" in log:
                return None, None
            if not os.path.isfile(os.path.join(build, f"{job}.pdf")) or "Emergency stop" in log or re.search(r"^! ", log, re.M):
                fail(f"the todonotes paper ({job}) doesn't build: {log[-1500:]}")
            return paper, log
        paper, _ = run("main-plain", "", "")
        if paper is None:
            return print(f"skip: {image} has no todonotes, so todonotes is not checked", flush=True)
        direct = notes.direct_notes([latex_report.TEX_COMMENT_RE.sub("", paper)], latex_report.declared_notes([paper])[0])
        if sorted(direct) != ["todoAB", "todoABi"]:
            fail(f"the todonotes paper's declared note macros: {sorted(direct)}")
        _, log = run("main-live", "", notes.shown_tex("k3y", direct))
        got = {(macro, line, d) for _, line, macro, d in notes.note_records(log, "k3y")}
        want = {("todoAB", 10, digest("in the margin")), ("todoABi", 11, digest("inline one")), ("todotxt", 12, digest("[EB: an eb note]"))}
        if got != want:
            fail(f"shown_tex with a declared wrapper of todonotes' \\todo recorded {sorted(got)}, not {sorted(want)}")
        _, log = run("main-disabled", "[disable]", notes.shown_tex("k3y", direct))
        if {macro for _, _, macro, _ in notes.note_records(log, "k3y")} != {"todotxt"}:
            fail(f"shown_tex with todonotes disabled recorded its notes: {notes.note_records(log, 'k3y')}")
        run("main-off", "", latex_report.notes_off([paper]))
        if shutil.which("pdftotext"):
            text = [subprocess.run(["pdftotext", os.path.join(build, f"{job}.pdf"), "-"], capture_output=True, text=True).stdout
                    for job in ("main-plain", "main-off")]
            if not re.search(r"bare todo", text[0]) or re.search(r"bare todo|in the margin|inline one|EB:|lost figure|Missing figure",
                                                                text[1]) or "Words of a paragraph" not in text[1]:
                fail(f"the notes-free build of a paper with todonotes keeps its boxes or notes: {text[1][:300]!r}")
    ok("todonotes (in the TeX Live image): a declared wrapper of \\todo records its notes under shown_tex, in the margin"
       " and inline, none when todonotes is disabled; the notes-free build drops its boxes and \\missingfigure")


def notes_checks():
    """The note styles' checks, in order."""
    for check in (note_definition_checks, declared_checks, fallback_checks, declared_shown_checks, todonotes_checks):
        check()
