"""The paper's inline notes: the note macros (the one-argument commands that go through \\todotxt, and those the paper
declares), the notes in the sources, where they landed in the notes-free PDF (for the margin bubbles), and which of
them the PDF shows (for viewers and commenters)."""

import collections
import hashlib
import os
import re

from . import config
from .document import layout
from .files import fls_file, fls_inputs, pdf_path, project_tex_files, shown_synctex
from .latex import blank_comments, brace_group, false_blocks, parsed_file, project_macros, read_tex, tex_order, tex_to_text
from .synctex import page_turns, shown_point, synctex_points


def note_definitions(text, defined=None, start=0, end=None, reached=True):
    """(macro, body) of each one-argument macro that text (comments blanked; from start to end) defines, in order
    (latex_report.NOTE_DEF_RE: \\newcommand and its kin, \\DeclareRobustCommand, document commands of one m argument,
    \\def). With defined (the macros defined so far, which it adds to), only those that take effect in TeX: not a
    \\providecommand or \\ProvideDocumentCommand of one defined already, nor any definition of one in a part not
    reached from the root file (latex.tex_order), which only adds what is still undefined."""
    from . import latex_report  # (here: it reads LATEX_WORKBENCH_BUILD when imported, which main sets)
    for m in latex_report.NOTE_DEF_RE.finditer(text, start, len(text) if end is None else end):
        macro = next(name for name in m.groups() if name)
        if defined is not None:
            if macro in defined and (not reached or re.match(r"\\[Pp]rovide", m.group(0))):
                continue
            defined.add(macro)
        yield macro, brace_group(text, m.end())[0]


def note_label(body):
    """A declared note macro's author label, from its body: the bold "XX:" (\\textbf{XX:}), else the tag before the
    note ([XX: #1], [XX]: #1, XX: #1), or None."""
    label = re.search(r"\\textbf\{\s*([A-Za-z][\w.\- ]{0,30}?)\s*:?\s*\}", body) \
        or re.search(r"(?<![\\A-Za-z])([A-Za-z][\w.\- ]{0,30}?)\s*\]?\s*:\s*(?:\}\s*)?#1", body)
    return label.group(1).strip() if label else None


def note_kinds(texts, declared=()):
    """{note macro: author label} from the macro definitions in texts (comments blanked): the one-argument macros
    whose body goes through \\todotxt (label: the bold "XX:" in it, else the macro's name), and those of declared
    (declared_notes) whatever their body (note_label, else the macro's name)."""
    kinds = {}
    for text in texts:
        for macro, body in note_definitions(text):
            if "\\todotxt" in body:
                label = re.search(r"\\textbf\{([^}:]+):?\}", body)
                kinds[macro] = label.group(1) if label else macro
            elif macro in declared:
                kinds[macro] = note_label(body) or macro
    return kinds


def declared_in(text):
    """The note macros that one file's text declares (latex_report.declared_notes)."""
    from . import latex_report
    return latex_report.declared_notes([text])


def declared_notes(paths):
    """The note macros that the files at paths declare (latex_report.declared_notes), in order, at most
    latex_report.MAX_DECLARED; read again only when a file changes."""
    from . import latex_report
    names = []
    for path in paths:
        try:
            names += [name for name in parsed_file(path, declared_in)[0] if name not in names]
        except OSError:  # (gone since the build read it)
            pass
    return names[:latex_report.MAX_DECLARED]


def direct_notes(texts, declared):
    """The declared note macros (of note_kinds(texts, declared)) whose last definition doesn't go through \\todotxt,
    which shown_tex wraps (those that do record through \\todotxt), with their bodies: {macro: body}."""
    bodies = {}
    for text in texts:
        for macro, body in note_definitions(text):
            if macro in declared:
                bodies[macro] = body
    return {macro: body for macro, body in bodies.items() if "\\todotxt" not in body}


def note_use_re(kinds):
    """A use of a note macro of kinds (not its name in \\NewDocumentCommand\\ab{m}, whose argument spec is no note)."""
    return re.compile(r"(?<!DocumentCommand)(?<!DocumentCommand )\\(%s)\s*(?=\{)(?!\{\s*\+?m\s*\})"
                      % "|".join(sorted(kinds, key=len, reverse=True)))


def blank_notes(text, kinds):
    """text with its notes (uses of the note macros in kinds) blanked (line numbers kept)."""
    for m in reversed(list(note_use_re(kinds).finditer(text)) if kinds else []):
        end = brace_group(text, m.end())[1]
        text = text[:m.start()] + re.sub(r"[^\n]", " ", text[m.start():end]) + text[end:]
    return text


# Put before the document by shared mode's builds (shown_tex), for shown_notes: from \begin{document} on, \todotxt (and
# each declared note macro that doesn't go through it, direct_notes) hands its text on with a record in front of it (in
# a group of its own, which soul's \hl takes as one piece), which writes a line into the log when its page is shipped
# out (a \write that isn't \immediate):
# latex-workbench|shown|<key>|<macro>|<folder>|<file>|<line>|<MD5 of the text without its spaces>. So a note that isn't
# typeset, in \iffalse or a switch that is off, dropped by its macro (\showtodosfalse, a macro redefined to drop its
# argument) or only measured (a box thrown away), records nothing. In what is written to files (moving arguments, a
# running head), the macro is the paper's as it was, and the record vanishes. Only a macro of one argument (a robust
# one: its inner command; a document command of one m argument, from \NewDocumentCommand and the like: its body, which
# the kernel names "\todotxt code") gets the record, \protected if the paper's was, each with its own saved original;
# without one, none of its notes counts. key, new for each run, keeps the paper's text from passing for a record (a
# commenter's note in a box TeX shows in the log, say).
SHOWN_TEX = (r"\makeatletter\protected\long\def\latexworkbench@record#1#2{\edef\latexworkbench@w{\write-1{latex-workbench|shown|<KEY>|#1|"
             r"\ifdefined\CurrentFile\detokenize\expandafter{\CurrentFilePath}|\detokenize\expandafter{\CurrentFile}\else|\fi"
             r"|\the\inputlineno|\pdfmdfivesum{\expandafter\zap@space\detokenize{#2} \@empty}}}\latexworkbench@w}"
             r"\def\latexworkbench@shown{\ifx\protect\@typeset@protect\expandafter\latexworkbench@record\else\expandafter\@gobbletwo\fi}"
             r"\long\def\latexworkbench@call#1#2{\ifx\protect\@typeset@protect\expandafter\@firstoftwo\else\expandafter\@secondoftwo"
             r"\fi{\csname latexworkbench@orig@#1\endcsname{{\latexworkbench@shown{#1}{#2}}#2}}{\csname latexworkbench@orig@#1\endcsname{#2}}}"
             r"\def\latexworkbench@wrap#1#2{\expandafter\let\expandafter\latexworkbench@orig\csname#1\endcsname"
             r"\ifnum\pdfmatch{^(\string\\protected)?(\string\\long)? ?macro:\string##1->}{\meaning\latexworkbench@orig}=1 "
             r"\expandafter\let\csname latexworkbench@orig@#2\endcsname\latexworkbench@orig"
             r"\ifnum\pdfmatch{^\string\\protected}{\meaning\latexworkbench@orig}=1 "
             r"\expandafter\protected\expandafter\long\expandafter\def\csname#1\endcsname##1{\latexworkbench@call{#2}{##1}}"
             r"\else\expandafter\long\expandafter\def\csname#1\endcsname##1{\latexworkbench@call{#2}{##1}}\fi"
             r"\ifdefined\pdfstringdefDisableCommands\pdfstringdefDisableCommands{\let\latexworkbench@shown\@gobbletwo}\fi\fi}"
             r"\def\latexworkbench@try#1{\ifcsname#1\endcsname"
             r"\ifnum\pdfmatch{^macro:->\string\\protect \string\\#1 }{\expandafter\meaning\csname#1\endcsname}=1 \latexworkbench@wrap{#1 }{#1}"
             r"\else\ifnum\pdfmatch{^(\string\\protected )?macro:->\string\\__[a-z]+_start(_optimized: |[a-z_]*:[a-zA-Z]+ "
             r"\string\{ *\string\+? *m *\string\})}{\expandafter\meaning\csname#1\endcsname}=1 "
             r"\ifcsname #1 code\endcsname\latexworkbench@wrap{#1 code}{#1}\fi"
             r"\else\latexworkbench@wrap{#1}{#1}\fi\fi\fi}"
             r"\def\latexworkbench@notes{\ifdefined\pdfmdfivesum\latexworkbench@try{todotxt}<MACROS>\fi}"
             r"\ifdefined\AddToHook\AddToHook{begindocument/end}{\latexworkbench@notes}\else\AtBeginDocument{\latexworkbench@notes}\fi"
             r"\makeatother")


def shown_tex(key, macros=()):
    """SHOWN_TEX with its records keyed key (letters and digits), wrapping \\todotxt and the note macros macros
    (direct_notes: names of letters) too."""
    tries = "".join(rf"\latexworkbench@try{{{m}}}" for m in macros if re.fullmatch(r"[a-zA-Z]+", m) and m != "todotxt")
    return SHOWN_TEX.replace("<KEY>", key).replace("<MACROS>", tries)


def note_records(log, key):
    """The notes a pass typeset, from its log (shown_tex(key)): [(file, line, macro, digest)], file as TeX named it
    (relative to the paper root, or absolute), line where TeX was reading then, macro the one that recorded it
    (\\todotxt, or a declared note macro of direct_notes)."""
    pattern = r"^latex-workbench\|shown\|%s\|([a-zA-Z]+)\|([^|\n]*)\|([^|\n]*)\|(\d+)\|([0-9A-F]{32})$" % re.escape(key)
    return [(os.path.normpath(os.path.join(m.group(2), m.group(3))) if m.group(3) else "", int(m.group(4)), m.group(1),
             m.group(5).lower()) for m in re.finditer(pattern, log or "", re.M)] if key else []


def typeset_digest(tex):
    """The digest SHOWN_TEX records for tex, what a note macro hands \\todotxt (or a declared one its own original), as
    written in the source (comments blanked by blank_comments): as TeX reads it (a blank line is \\par), without its
    spaces."""
    tex = re.sub(r"\n[ \t]*\n\s*", r"\\par ", tex).replace("\x7f", "")
    return hashlib.md5(re.sub(r"[ \t\n\r\f\v]+", "", tex).encode("utf-8")).hexdigest()


# A macro's definition, up to its body's brace: a note in one is typeset where the macro is used.
DEFINITION_RE = re.compile(r"\\(?:(?:(?:re)?newcommand|providecommand|DeclareRobustCommand)\*?\s*\{?\\[a-zA-Z@]+\}?(?:\s*\[\d\])?"
                           r"(?:\s*\[[^\]]*\])?|(?:New|Renew|Provide|Declare)DocumentCommand\s*\{?\\[a-zA-Z@]+\}?\s*\{[^{}]*\}"
                           r"|[gex]?def\s*\\[a-zA-Z@]+[^{%\n]*)\s*(?=\{)")


def source_digests(paper_root, pdf_name):
    """{path: SHA-256} of the build's .tex files (those its last successful pass read)."""
    found = {}
    for path in project_tex_files(paper_root, fls_file(paper_root, pdf_name)):
        try:
            with open(path, "rb") as f:
                found[path] = hashlib.sha256(f.read()).hexdigest()
        except OSError:
            pass
    return found


def recorded_notes(paper_root, pdf_name, records, sources):
    """The notes of the build's files that records (note_records) are of, as {(file, line, macro, tex)} (note
    fields: tex squeezed): notes whose macro hands what a record recorded to the macro that recorded it (\\todotxt,
    or the declared note macro itself). A note is recorded at its last line, or later in an argument read whole (a
    caption), so a record is of the nearest such note above it in its file; failing that (a macro's use), of one in a
    macro's definition elsewhere, one per record. Another record (a list of contents, a running head) shows no note,
    so that a note in a false branch with the text of one shown stays hidden, and a declared macro's record shows only
    notes of that macro (two authors' notes of the same text hash alike). None unless those files are as the pass read
    them (sources: source_digests), as what the notes say (their text, a macro in it, the words around them) may not
    be what the PDF shows otherwise."""
    from . import latex_report
    texts, raw = {}, []
    for path in project_tex_files(paper_root, fls_file(paper_root, pdf_name)):
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            return None
        if not sources or sources.get(path) != hashlib.sha256(data).hexdigest():
            return None
        raw.append(data.decode("utf-8", errors="replace"))
        texts[path] = blank_comments(raw[-1])
    declared = latex_report.declared_notes(raw)[0]
    kinds, direct = note_kinds(texts.values(), declared), direct_notes(texts.values(), declared)
    templates = {}  # (note macro: (the macro that records its notes, what it hands that one, with #1 in it); the last definition)
    for text in texts.values():
        for macro, body in note_definitions(text):
            at = re.search(r"\\todotxt\s*(?=\{)", body)
            if macro in kinds and at:
                templates[macro] = ("todotxt", brace_group(body, at.end())[0])
            elif macro in direct and "\\todotxt" not in body:
                templates[macro] = (macro, "#1")
    by_digest = {}  # ((recording macro, digest): [(note, its last line, whether it is in a macro's definition)])
    for path, text in texts.items() if kinds else ():
        rel = os.path.relpath(path, paper_root)
        defined = [(m.end(), brace_group(text, m.end())[1]) for m in DEFINITION_RE.finditer(text)]
        for m in note_use_re(kinds).finditer(text):
            if m.group(1) not in templates:
                continue
            body, end = brace_group(text, m.end())
            note = (rel, text.count("\n", 0, m.start()) + 1, m.group(1), " ".join(body.replace("\x7f", " ").split()))
            recorder, template = templates[m.group(1)]
            by_digest.setdefault((recorder, typeset_digest(template.replace("#1", body))), []).append(
                (note, text.count("\n", 0, end) + 1, any(start < m.start() < stop for start, stop in defined)))
    shown, elsewhere = set(), []
    for path, line, macro, digest in records:
        path = os.path.relpath(path, paper_root) if os.path.isabs(path) else path
        above = [(last, note) for note, last, _ in by_digest.get((macro, digest), []) if note[0] == path and last <= line]
        if above:
            shown.add(max(above)[1])
        else:
            elsewhere.append((macro, digest))
    for key in elsewhere:
        note = next((note for note, _, in_macro in by_digest.get(key, []) if in_macro and note not in shown), None)
        if note:
            shown.add(note)
    return shown


def shown_notes(server, pdf_name, found):
    """Of the notes found (notes, margin_notes), those that the published PDF shows, for viewers and commenters in
    shared mode: the notes its pass recorded typesetting (shown_tex; shared_build.shared_publish keeps the records
    with what it published), so that notes in a false branch (\\iffalse, a switch that is off), or all of them while
    \\todotxt hides them, stay with the editors, who read the sources anyway. None without records of the PDF on
    show (before the first build of a restarted instance, say), or while a source differs from what its pass read."""
    shared = getattr(server, "shared", None) or {}
    kept = shared.get("shown")
    try:
        st = os.stat(pdf_path(server.paper_root, pdf_name))
    except OSError:
        return []
    if pdf_name != server.default_pdf or not kept or kept["published"] != shared.get("published") \
            or kept["published"] != {"mtime": st.st_mtime_ns, "size": st.st_size}:
        return []
    shown = recorded_notes(server.paper_root, pdf_name, kept["records"], kept["sources"]) or set()
    return [n for n in found if (n.get("file"), n.get("line"), n.get("macro"),
                                 " ".join((n.get("tex") or "").replace("\x7f", " ").split())) in shown]


def notes(paper_root, pdf_name):
    """The inline notes in the build's files, in reading order: [{author, text, file, line, ...}]
    (plus note_fields, for editing them from the viewer).

    Note macros are the one-argument commands whose body goes through \\todotxt (the
    paper's switch for showing them), e.g. \\todo and per-author macros such as \\eb, and those the paper
    declares (declared_notes); the author label is the bold "XX:" in the body (note_kinds).
    """
    files = project_tex_files(paper_root, fls_file(paper_root, pdf_name))
    texts = {path: read_tex(path) for path in files}
    kinds = note_kinds(texts.values(), declared_notes(files))
    if not kinds:
        return []
    macros = project_macros(paper_root, fls_file(paper_root, pdf_name))
    found = []
    for path, text in texts.items():
        for m in note_use_re(kinds).finditer(text):
            body, end = brace_group(text, m.end())
            words = " ".join(tex_to_text(body, macros).split())
            found.append({"author": kinds[m.group(1)], "text": words, "file": os.path.relpath(path, paper_root),
                          "line": text.count("\n", 0, m.start()) + 1, **note_fields(text, m, end)})
    return found


# Where a note's surrounding prose stops: paragraph breaks, environments, list items, headings.
PROSE_BREAK_RE = re.compile(r"\n[ \t]*\n|\\(?:begin|end)\{[^}]*\}|\\item\b|\\\\|"
                            r"\\(?:sub)*section\*?\{[^{}]*\}|\\paragraph\*?\{[^{}]*\}|\\caption\{")
# Rendered unpredictably (math, citations, cross-references): context stops there too.
OPAQUE_RE = re.compile(r"\$[^$]*\$|\\\(.*?\\\)|\\[a-zA-Z]*(?:cite|ref)[a-zA-Z]*\*?(?:\[[^\]]*\])*\{[^}]*\}")


def margin_notes(paper_root, pdf_name):
    """The inline notes placed in the notes-free PDF, for the viewer's margin bubbles:
    [{author, text, file, line, points: [[page, x, y], ...], side, before, after, ...}] (plus note_fields).

    points are where the note's source line (or, if that line typeset nothing without its
    notes, the nearest line of the same paragraph) landed; side says which of those it is
    ("line", "before", "after"). before/after are the few typeset words around the note, which
    the viewer finds in the page text to put the note's caret between two words.
    """
    synctex_gz = shown_synctex(paper_root, pdf_name, clean=True)
    fls = fls_file(paper_root, pdf_name)
    if not os.path.exists(synctex_gz):
        return []
    points, turns = synctex_points(synctex_gz), page_turns(synctex_gz)
    texts = {path: read_tex(path) for path in project_tex_files(paper_root, fls)}
    kinds = note_kinds(texts.values(), declared_notes(texts))
    if not kinds:
        return []
    macros = project_macros(paper_root, fls)
    use = note_use_re(kinds)

    area = layout(paper_root, pdf_name) or {"left": 72, "top": 72, "bottom": 720}  # (1in margins until a build says)

    def at(path, line):
        """The line's points in the text area, without columns: the page frame, header, and
        line numbers are shipped out while some line is current; the left-margin glue repeats on
        each line of a paragraph (at one place across, as the lines run: a turned page's rotated
        block runs down the page as stored)."""
        found = [p for p in points.get((path, line), [])
                 if p[1] >= area["left"] - 0.5 and area["top"] - 0.5 <= p[2] <= area["bottom"] + 0.5]
        def across(p):
            turn = turns.get(p[0])
            return p[0], shown_point(turn, p[1], p[2])[0] if turn and turn["blocks"] else p[1]
        column = collections.Counter(across(p) for p in found)
        return [p for p in found if column[across(p)] < 5] or None

    def prose(tex, keep):
        """Typeset words of tex without notes, cut at its last (keep="end") or first opaque part."""
        while m := use.search(tex):
            tex = tex[:m.start()] + tex[brace_group(tex, m.end())[1]:]
        tex = OPAQUE_RE.sub(" \ue000 ", re.sub(r"\\label\{[^}]*\}|\x7f", "", tex))
        words = " ".join(tex_to_text(tex, macros, typeset=True).split())
        return words.rsplit("\ue000", 1)[-1].strip() if keep == "end" else words.split("\ue000", 1)[0].strip()

    found = []
    for path, text in texts.items():
        try:
            with open(path, errors="replace") as f:
                raw = f.read().split("\n")
        except OSError:  # (gone since the build read it)
            continue
        # A commented-out line is not a paragraph break (\x7f keeps it from reading as blank), and
        # notes in \iffalse blocks are not typeset.
        text = "\n".join("\x7f" if r.lstrip().startswith("%") else t for r, t in zip(raw, text.split("\n")))
        for s, e in reversed(false_blocks(text)):
            text = text[:s] + re.sub(r"[^\n]", " ", text[s:e]) + text[e:]
        for m in use.finditer(text):
            body, end = brace_group(text, m.end())
            line = text.count("\n", 0, m.start()) + 1
            head = text[max(0, m.start() - 400):m.start()]
            cut = [b for b in PROSE_BREAK_RE.finditer(head)][-1:]
            head = head[cut[0].end() if cut else 0:]
            if cut and re.fullmatch(r"\\end\{(?:figure|table)\*?\}", cut[0].group()) and not prose(head, "end"):
                # a note right after a float: anchor it to the end of the float's caption
                float_end = m.start() - len(head)
                begin = max(text.rfind("\\begin{figure", 0, float_end), text.rfind("\\begin{table", 0, float_end))
                caption = text.rfind("\\caption{", max(begin, 0), float_end)
                if begin >= 0 and caption >= 0:
                    head = brace_group(text, caption + len("\\caption{") - 1)[0]
            tail = text[end:end + 400]
            tail = tail[:next((b.start() for b in PROSE_BREAK_RE.finditer(tail)), len(tail))]
            before, after = " ".join(prose(head, "end").split()[-6:]), " ".join(prose(tail, "start").split()[:6])
            # The note's line, else the nearest line of its paragraph that typeset something, else
            # ("near") any line close by: a caption's words are tagged with a line after it.
            last = text.count("\n", 0, end) + 1
            where, side = at(path, line), "line"
            for start, step, name in ((line - 1, -1, "before"), (last + 1, 1, "after")):
                n = start
                while not where and 0 < n <= len(raw) and raw[n - 1].strip() and abs(n - line) <= 8:
                    where, side = at(path, n), name
                    n += step
            for n in sorted(range(max(1, line - 30), last + 31), key=lambda n: (abs(n - line), n < line)):
                if where:
                    break
                where, side = at(path, n), "near"
            if not where:
                continue
            found.append({"author": kinds[m.group(1)], "text": " ".join(tex_to_text(body, macros).split()),
                          "file": os.path.relpath(path, paper_root), "line": line,
                          "points": spread(dict.fromkeys(where), turns), "side": side,
                          "before": before, "after": after, **note_fields(text, m, end)})
    return found


def spread(points, turns):
    """What the viewer reads of a note's points (margin_notes; viewer/notes.js anchorNote): its pages, the lines it
    spans on each (y on the page as shown, as the viewer turns it), the first point on each page, and the first and
    last points. So, in order, the first point of each page and y as shown, and the last point: a few per line of
    the paragraph rather than one per word and space."""
    points, seen, kept = list(points), set(), []
    for i, p in enumerate(points):
        line = (p[0], shown_point(turns.get(p[0]), p[1], p[2])[1])
        if line not in seen or i == len(points) - 1:
            seen.add(line)
            kept.append(list(p))
    return kept


NOTE_ESCAPES = {"\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "%": r"\%", "&": r"\&", "#": r"\#", "_": r"\_",
                "$": r"\$", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}


def escape_note(text):
    """Plain text as a note macro's argument: one line, TeX's special characters escaped."""
    return "".join(NOTE_ESCAPES.get(c, c) for c in " ".join(text.split()))


def plain_note(tex):
    """The plain text that escape_note turns into tex, or None if tex has other TeX in it."""
    out, i = [], 0
    while i < len(tex):
        if tex[i] == "\\":
            c = next((c for c, e in NOTE_ESCAPES.items() if tex.startswith(e, i)), None)
            if c is None:
                return None
            out.append(c)
            i += len(NOTE_ESCAPES[c])
        elif tex[i] in NOTE_ESCAPES:
            return None
        else:
            out.append(tex[i])
            i += 1
    return " ".join("".join(out).split())


def note_fields(text, m, end):
    """What the viewer needs to edit or delete the note macro use m (body up to end) in text."""
    body = text[m.end() + 1:end - 1]
    return {"macro": m.group(1), "tex": " ".join(body.split()), "plain": plain_note(body),
            "protected": bool(config.PROTECTED_RE and config.PROTECTED_RE.search(text[m.start():end]))}


def paper_note_kinds(paper_root, pdf_name):
    """{note macro: author label} of the document's note macros (note_kinds), from the files its last
    successful build read."""
    files = project_tex_files(paper_root, fls_file(paper_root, pdf_name))
    return note_kinds((read_tex(p) for p in files), declared_notes(files))

def note_authors(paper_root, pdf_name):
    """[{macro, author, color}]: the note macros the viewer can write, from their definitions, with the color each
    one's definition sets as CSS (css_color), or None."""
    kinds = paper_note_kinds(paper_root, pdf_name)
    colors, defined = note_colors(paper_root, pdf_name, set(kinds)), defined_colors(paper_root, pdf_name)
    return [{"macro": macro, "author": author, "color": css_color(*colors[macro], defined) if macro in colors else None}
            for macro, author in kinds.items()]


# What makes a one-argument macro look like a note (note_hint): a tag before its argument, set apart from it ([XX: #1],
# XX: #1, \textbf{XX:} #1, not a label's prefix as in \ref{sec:#1}), or a color and a name that says note.
NOTE_TAG_RE = re.compile(r"(?<![\\A-Za-z])[A-Za-z][\w.\- ]{0,30}?\s*\]?\s*:(?:\s+|\s*\}\s*)#1")
NOTE_NAME_RE = re.compile(r"(?i)todo|note|notes|fixme|comment|xxx|tbd")


def note_hint(paper_root, pdf_name):
    """For the Notes tab (editors): {suggest, ignored}. suggest, while the paper has no note macros: the comment line
    that would declare the one-argument macros it defines that look like notes (NOTE_TAG_RE, NOTE_NAME_RE), else "";
    they are never taken for notes unasked (a macro that colors entries of a table looks the same). ignored: what its
    declarations name that is no note macro: words that aren't a macro's name, and macros it doesn't define with one
    argument."""
    from . import latex_report
    files = project_tex_files(paper_root, fls_file(paper_root, pdf_name))
    texts, names, rejected = [read_tex(p) for p in files], [], []
    for path in files:
        try:
            found, words = parsed_file(path, declared_in)
        except OSError:  # (gone since the build read it)
            continue
        names += [name for name in found if name not in names]
        rejected += words
    kinds = note_kinds(texts, names)
    suggest = ""
    if not kinds:
        bodies = {macro: body for text in texts for macro, body in note_definitions(text)}
        tagged = lambda body: NOTE_TAG_RE.search(body) and not re.search(r"\\(?:[a-zA-Z]*ref|label)(?![a-zA-Z])", body)
        looks = [macro for macro, body in bodies.items() if macro != "todotxt" and (
            tagged(body) or NOTE_NAME_RE.fullmatch(macro) and re.search(r"\\(?:text)?color(?![a-zA-Z])", body))]
        suggest = "% latex-workbench: notes " + " ".join(f"\\{macro}" for macro in looks[:latex_report.MAX_DECLARED]) if looks else ""
    return {"suggest": suggest, "ignored": [*rejected[:20], *(f"\\{name}" for name in names if name not in kinds)][:40]}


TODO_COLOR_RE = re.compile(r"\\todo\s*\[([^\]]*)\]")
TODO_OPT_COLOR_RE = re.compile(r"(?:^|,)\s*(?:background)?color\s*=\s*([^,\]]+)")


def note_colors(paper_root, pdf_name, macros):
    """{note macro: (model, color)}: the color its last definition sets (\\color, \\textcolor, or
    todonotes' color=/backgroundcolor= option), e.g. ("", "Emerald") or ("rgb", "0.1,0.5,0.2"), for its number and wire;
    in the order TeX reads the definitions (latex.tex_order), and a \\providecommand only when nothing defined the
    macro before it."""
    found, defined = {}, set()
    paths = project_tex_files(paper_root, fls_file(paper_root, pdf_name))
    for text, start, end, reached in tex_order(paper_root, paths, read_tex):
        for macro, body in note_definitions(text, defined, start, end, reached):
            if macro not in macros:
                continue
            if color := re.search(r"\\(?:text)?color\s*(?:\[([^\]]*)\])?\s*\{([^{}]*)\}", body):
                found[macro] = (color.group(1) or "", color.group(2))
            elif todo := TODO_COLOR_RE.search(body):
                if opt := TODO_OPT_COLOR_RE.search(todo.group(1)):
                    found[macro] = ("", opt.group(1).strip().strip("{}"))
    return found


def cmyk_to_rgb(c, m, y, k):
    """DeviceCMYK to sRGB [0..1] using PDF.js's DeviceCmykCS polynomial so CSS note colors match the PDF."""
    r = (255 + c * (-4.387332384609988 * c + 54.48615194189176 * m + 18.82290502165302 * y + 212.25662451639585 * k - 285.2331026137004)
         + m * (1.7149763477362134 * m - 5.6096736904047315 * y - 17.873870861415444 * k - 5.497006427196366)
         + y * (-2.5217340131683033 * y - 21.248923337353073 * k + 17.5119270841813)
         + k * (-21.86122147463605 * k - 189.48180835922747))
    g = (255 + c * (8.841041422036149 * c + 60.118027045597366 * m + 6.871425592049007 * y + 31.159100130055922 * k - 79.2970844816548)
         + m * (-15.310361306967817 * m + 17.575251261109482 * y + 131.35250912493976 * k - 190.9453302588951)
         + y * (4.444339102852739 * y + 9.8632861493405 * k - 24.86741582555878)
         + k * (-20.737325471181034 * k - 187.80453709719578))
    b = (255 + c * (0.8842522430003296 * c + 8.078677503112928 * m + 30.89978309703729 * y - 0.23883238689178934 * k - 14.183576799673286)
         + m * (10.49593273432072 * m + 63.02378494754052 * y + 50.606957656360734 * k - 112.23884253719248)
         + y * (0.03296041114873217 * y + 115.60384449646641 * k - 193.58209356861505)
         + k * (-22.33816807309886 * k - 180.12613974708367))
    return [max(0.0, min(1.0, v / 255.0)) for v in (r, g, b)]


# xcolor's base colors, which it always defines.
XCOLOR_BASE = dict(pair.split(":") for pair in """
red:ff0000 green:00ff00 blue:0000ff brown:bf8040 lime:bfff00 orange:ff8000 pink:ffbfbf purple:bf0040 teal:008080
violet:800080 cyan:00b9f2 magenta:fb3199 yellow:ffeb3d olive:808000 black:000000 darkgray:404040 gray:808080
lightgray:bfbfbf white:ffffff""".split())
# The names its dvipsnames option defines, from their CMYK via cmyk_to_rgb (matching PDF.js).
DVIPS_NAMES = dict(pair.split(":") for pair in """
GreenYellow:e1e57b Yellow:ffeb3d Goldenrod:ffdb57 Dandelion:ffb94c Apricot:ffb882 Peach:ff9358 Melon:ff9d7b
YellowOrange:ff9f2b Orange:ff7c37 BurntOrange:ff8e27 Bittersweet:d04c17 RedOrange:ff5c31 Mahogany:b4321e
Maroon:ba3132 BrickRed:c43119 Red:ff2e17 OrangeRed:ff2e58 RubineRed:fd3088 WildStrawberry:ff3769 Salmon:ff908a
CarnationPink:fc81bc Magenta:fb3199 VioletRed:fc5aab Rhodamine:fc58aa Mulberry:a83e9e RedViolet:a82c72
Fuchsia:833794 Lavender:fda0cc Thistle:de84bf Orchid:ac72b9 DarkOrchid:9e508f Purple:8f45a3 Plum:872996
Violet:3d3c9f RoyalPurple:48399e BlueViolet:2d3497 Periwinkle:6a7abf CadetBlue:63729d CornflowerBlue:48bbe8
MidnightBlue:006896 NavyBlue:086fbd RoyalBlue:0073c0 Blue:102694 Cerulean:00ade7 Cyan:00b9f2 ProcessBlue:00bbf2
SkyBlue:50cfe2 Turquoise:10bed2 TealBlue:11b8b8 Aquamarine:1cbfc1 BlueGreen:14bcbc Emerald:00b1a0
JungleGreen:00b19d SeaGreen:47c4a0 Green:00ab4f ForestGreen:129f57 PineGreen:058d74 LimeGreen:88c946
YellowGreen:92d074 SpringGreen:c4dc6e OliveGreen:3f7e31 RawSienna:9e3c0e Sepia:5d1601 Brown:772206 Tan:e19d75
Gray:9b9c9f Black:2c2e35 White:ffffff""".split())
# Some of the names its svgnames option defines: those dvipsnames doesn't name too.
SVG_COLORS = dict(pair.split(":") for pair in """
Crimson:dc143c DarkBlue:00008b SteelBlue:4682b4 DarkGreen:006400 DarkRed:8b0000 DarkOrange:ff8c00
DodgerBlue:1e90ff MediumBlue:0000cd FireBrick:b22222 Indigo:4b0082 SlateBlue:6a5acd DeepPink:ff1493
Chocolate:d2691e Sienna:a0522d Gold:ffd700 Coral:ff7f50 Tomato:ff6347 DarkCyan:008b8b DarkMagenta:8b008b
DarkViolet:9400d3 DeepSkyBlue:00bfff LightSeaGreen:20b2aa MediumSeaGreen:3cb371 SaddleBrown:8b4513 Peru:cd853f
MediumPurple:9370db HotPink:ff69b4 DimGray:696969 SlateGray:708090 DarkSlateBlue:483d8b DarkSlateGray:2f4f4f
IndianRed:cd5c5c RosyBrown:bc8f8f RebeccaPurple:663399 Navy:000080 Teal:008080 Olive:808000 Silver:c0c0c0""".split())
# The names css_color knows, whether or not the paper loads the option that defines them.
XCOLOR_NAMES = {**XCOLOR_BASE, **DVIPS_NAMES, **SVG_COLORS}
# Every name the svgnames option defines (svgnam.def), for defined_colors.
SVG_NAMES = frozenset("""
AliceBlue AntiqueWhite Aqua Aquamarine Azure Beige Bisque Black BlanchedAlmond Blue BlueViolet Brown BurlyWood
CadetBlue Chartreuse Chocolate Coral CornflowerBlue Cornsilk Crimson Cyan DarkBlue DarkCyan DarkGoldenrod
DarkGray DarkGreen DarkGrey DarkKhaki DarkMagenta DarkOliveGreen DarkOrange DarkOrchid DarkRed DarkSalmon
DarkSeaGreen DarkSlateBlue DarkSlateGray DarkSlateGrey DarkTurquoise DarkViolet DeepPink DeepSkyBlue DimGray
DimGrey DodgerBlue FireBrick FloralWhite ForestGreen Fuchsia Gainsboro GhostWhite Gold Goldenrod Gray Green
GreenYellow Grey Honeydew HotPink IndianRed Indigo Ivory Khaki Lavender LavenderBlush LawnGreen LemonChiffon
LightBlue LightCoral LightCyan LightGoldenrod LightGoldenrodYellow LightGray LightGreen LightGrey LightPink
LightSalmon LightSeaGreen LightSkyBlue LightSlateBlue LightSlateGray LightSlateGrey LightSteelBlue LightYellow
Lime LimeGreen Linen Magenta Maroon MediumAquamarine MediumBlue MediumOrchid MediumPurple MediumSeaGreen
MediumSlateBlue MediumSpringGreen MediumTurquoise MediumVioletRed MidnightBlue MintCream MistyRose Moccasin
NavajoWhite Navy NavyBlue OldLace Olive OliveDrab Orange OrangeRed Orchid PaleGoldenrod PaleGreen PaleTurquoise
PaleVioletRed PapayaWhip PeachPuff Peru Pink Plum PowderBlue Purple Red RosyBrown RoyalBlue SaddleBrown Salmon
SandyBrown SeaGreen Seashell Sienna Silver SkyBlue SlateBlue SlateGray SlateGrey Snow SpringGreen SteelBlue Tan
Teal Thistle Tomato Turquoise Violet VioletRed Wheat White WhiteSmoke Yellow YellowGreen""".split())
# The file that defines each set of names, which xcolor reads only when the paper asks for its option, and its names.
NAME_FILES = {"dvipsnam.def": frozenset(DVIPS_NAMES), "svgnam.def": SVG_NAMES}
DEFINECOLOR_RE = re.compile(r"\\(define|provide)color\s*\{([^{}]+)\}\s*\{([^{}]+)\}\s*\{([^{}]+)\}")


def defined_colors(paper_root, pdf_name):
    """{name: (model, spec)} of the colors the paper defines, for css_color: the last \\definecolor of each name (of
    xcolor's own too), else its first \\providecolor, of a name not defined already: xcolor's base colors, and the
    names of each NAME_FILES file the build read (the dvipsnames and svgnames options')."""
    fls = fls_file(paper_root, pdf_name)
    read = {os.path.basename(p) for p in fls_inputs(fls)}
    predefined = set(XCOLOR_BASE).union(*(names for file, names in NAME_FILES.items() if file in read))
    found, provided = {}, {}
    for path in project_tex_files(paper_root, fls):
        for m in DEFINECOLOR_RE.finditer(read_tex(path)):
            name, color = m.group(2).strip(), (m.group(3).strip(), m.group(4).strip())
            if not color[0]:  # (a definition names its model)
                continue
            if m.group(1) == "define":
                found[name] = color
            elif name not in predefined:
                provided.setdefault(name, color)
    return {**provided, **found}


def css_color(model, spec, defined=None, depth=0, seen=frozenset()):
    """A color as xcolor gives it, "#rrggbb", or None for one this doesn't know: a model's values (rgb, RGB, HTML, gray,
    cmyk, cmy), or a name (xcolor's base colors, the dvipsnames, the paper's own: defined, from defined_colors) or a
    mix of names, red!50 or blue!60!black (xcolor's: each percentage of the color so far, the rest of the next)."""
    def named(name):
        if defined and name in defined and name not in seen:  # (seen: the names being resolved, which mean xcolor's own)
            found = depth < 4 and css_color(*defined[name], defined, depth + 1, seen | {name})
            return found and [int(found[k:k + 2], 16) / 255 for k in (1, 3, 5)]
        return [int(XCOLOR_NAMES[name][k:k + 2], 16) / 255 for k in (0, 2, 4)] if name in XCOLOR_NAMES else None
    try:
        if model == "HTML":
            rgb = [int(spec.strip()[k:k + 2], 16) / 255 for k in (0, 2, 4)] if re.fullmatch(r"\s*[0-9A-Fa-f]{6}\s*", spec) else None
        elif model:
            v = [float(x) for x in spec.split(",")]
            if not all(0 <= x <= (255 if model == "RGB" else 1) for x in v):  # (also not nan)
                return None
            rgb = {"rgb": v, "RGB": [x / 255 for x in v], "gray": v * 3, "cmy": [1 - x for x in v],
                   "cmyk": cmyk_to_rgb(*v) if len(v) == 4 else None}.get(model)
        else:
            parts = spec.replace(" ", "").split("!")
            if len(parts) > 9:  # (a mix of five colors at most: each may be the paper's own, a mix too)
                return None
            rgb = named(parts[0])
            for i in range(1, len(parts), 2):
                share = float(parts[i])
                if not 0 <= share <= 100:  # (also not nan)
                    return None
                other = named(parts[i + 1] if i + 1 < len(parts) else "white")
                rgb = rgb and other and [a * share / 100 + b * (1 - share / 100) for a, b in zip(rgb, other)]
    except ValueError:
        return None
    if not rgb or len(rgb) != 3 or not all(0 <= x <= 1 for x in rgb):
        return None
    return "#" + "".join(f"{round(x * 255):02x}" for x in rgb)
