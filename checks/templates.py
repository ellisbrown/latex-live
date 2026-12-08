"""The page badge on a paper of each kind of template (templates_run), in a thread of its own beside the instance checks,
with a paper, a state folder, a port and an instance of its own that builds each of its documents in turn: a plain
article, a single-column venue style (ICLR's) and two two-column ones (ACL's, CVPR's). The venue styles are synthetic
stand-ins written into the scratch paper, not the venues' own files (which TeX Live doesn't have, and which aren't
ours to copy): each has the name of its venue's style file, which is how latex-workbench tells the venue, and a text block of
its template's shape."""

import http.client
import json
import os
import re
import shutil
import subprocess

from .base import ENV, TEMPLATES_PORT, fail, ok, wait_for
from .browser import templates_browser_checks
from .helpers import make_state, start, stop, texlive_image, write_text

WORDS = "quokka narwhal axolotl pangolin tapir gecko walrus yak zebu ibex okapi lemur".split()


def filler(paragraphs, first=0):
    """Paragraphs of words, of a known length."""
    return "\n\n".join(" ".join(WORDS[(i * 5 + j) % 12] for j in range(80)) + "." for i in range(first, first + paragraphs))


def stand_in(name, lengths):
    """A venue style's stand-in: a package of that name that takes any option and sets the text block (lengths: TeX)."""
    return (f"\\NeedsTeXFormat{{LaTeX2e}}\n\\ProvidesPackage{{{name}}}[2027/01/01 a stand-in for latex-workbench's checks]\n"
            f"\\DeclareOption*{{}}\\ProcessOptions\\relax\n{lengths}\n")


STYLES = {
    "iclr2027_conference.sty": stand_in("iclr2027_conference", "\\setlength{\\textwidth}{5.5in}\\setlength{\\textheight}{9in}"
                                        "\\setlength{\\oddsidemargin}{0.5in}\\setlength{\\topmargin}{-0.625in}"),
    "acl.sty": stand_in("acl", "\\setlength{\\textwidth}{6.3in}\\setlength{\\textheight}{9.25in}\\setlength{\\columnsep}{0.25in}"
                        "\\setlength{\\oddsidemargin}{0.1in}\\setlength{\\topmargin}{-0.5in}\n\\@twocolumntrue"),
    "cvpr.sty": stand_in("cvpr", "\\setlength{\\textwidth}{6.875in}\\setlength{\\textheight}{8.875in}"
                         "\\setlength{\\columnsep}{0.3125in}\\setlength{\\oddsidemargin}{-0.1875in}\\setlength{\\topmargin}{-0.5in}"),
}
BIB = """@article{alpha, author={Doe, Jane}, title={Alpha}, journal={J. Alpha}, year={2020}}
@article{beta, author={Roe, Rick}, title={Beta}, journal={J. Beta}, year={2021}}
"""
START = "\\begin{document}\n\\section{Introduction}\nSee \\cite{alpha,beta}.\n"
END = "\\bibliographystyle{plain}\n\\bibliography{refs}\n\\end{document}\n"
THANKS = "\\section*{Acknowledgments}\nWe thank the okapi.\n"
# The documents: each one's text, and what the page badge should find: the venue, its limit, the columns and text width
# (PDF points), and the heading where the main text ends (else the references).
PAPERS = (
    ("article", "\\documentclass{article}\n" + START + filler(14) + "\n" + THANKS + END,
     {"venue": None, "limit": None, "columns": 1, "width": 343.71, "ends": "Acknowledgments"}),
    ("single", "\\documentclass{article}\n\\usepackage{iclr2027_conference}\n" + START + filler(16) +
     "\n\\section*{Ethics Statement}\nNo okapi was harmed.\n" + THANKS + END,
     {"venue": "ICLR", "limit": 9, "columns": 1, "width": 396, "ends": "Ethics"}),
    # (Limitations partway down the left column, the references at the top of the right one, on the same page)
    ("acl", "\\documentclass[11pt]{article}\n\\usepackage[review]{acl}\n" + START + filler(18) + "\n\\clearpage\n" +
     filler(2, 3) + "\n\\section*{Limitations}\nOnly okapis.\n" + THANKS + "\\newpage\n" + END,
     {"venue": "ACL", "limit": 8, "columns": 2, "width": 453.6, "ends": "Limitations"}),
    # (CVPR counts its acknowledgments: the main text runs on to the references)
    ("cvpr", "\\documentclass[10pt,twocolumn,letterpaper]{article}\n\\usepackage[review]{cvpr}\n" + START + filler(12) +
     "\n" + THANKS + END,
     {"venue": "CVPR", "limit": 8, "columns": 2, "width": 495, "ends": None}),
)


def headings(pdf):
    """{word: (page, [xMin, yMin, xMax, yMax])} of the headings' first words in a PDF (pdftotext -bbox), each one's first."""
    out = subprocess.run(["pdftotext", "-bbox", pdf, "-"], capture_output=True, text=True).stdout
    found, page = {}, 0
    for line in out.splitlines():
        page += "<page " in line
        m = re.search(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]*)</word>', line)
        if m and m[5] in ("Acknowledgments", "Ethics", "Limitations", "References"):
            found.setdefault(m[5], (page, [float(v) for v in m.groups()[:4]]))
    return found


def templates_run(tmp):
    """A plain article, an ICLR-style single-column paper and ACL- and CVPR-style two-column ones, built in turn by one
    instance (POST /switch): each one's venue, page limit and statements left out come from its style, its columns and
    text width from the build; and in a browser, its page badge measures the main text to where that venue ends it:
    the article's and ICLR's at their unnumbered statements, ACL's at its Limitations in the left column though the
    references start higher up in the right one, CVPR's at the references, past its acknowledgments."""
    if not shutil.which("pdftotext"):
        return print("skip: no poppler (pdftotext), so the template papers are not checked", flush=True)
    image = texlive_image()[1]
    if not image and not (shutil.which("pdflatex") and shutil.which("bibtex")):
        return print("skip: no TeX Live image and no pdflatex and bibtex, so the template papers are not checked", flush=True)
    paper, state = os.path.join(tmp, "templates", "paper"), os.path.join(tmp, "templates", "state")
    for name, text in (*STYLES.items(), ("refs.bib", BIB), *((f"{doc}.tex", tex) for doc, tex, _ in PAPERS)):
        write_text(paper, name, text)
    token = make_state(state)
    proc = start(paper, PAPERS[0][0], *(() if image else ("--host-tex",)), env={**ENV, "LATEX_WORKBENCH_STATE": state},
                 port=TEMPLATES_PORT)

    def ask(path, body=None):  # (this preview's own port; with the token as the cookie, a POST needs no Origin)
        conn = http.client.HTTPConnection("127.0.0.1", TEMPLATES_PORT + 1, timeout=60)
        try:
            conn.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body),
                         {"Cookie": f"latex_workbench={token}", **({} if body is None else {"Content-Type": "application/json"})})
            r = conn.getresponse()
            data = r.read()
        except OSError:  # (not listening yet)
            return None
        finally:
            conn.close()
        return json.loads(data) if r.status == 200 and r.getheader("Content-Type", "").startswith("application/json") else None

    def built(doc):
        """The status of doc once the preview builds it and has built it, with its layout and references."""
        info = ask(f"/status/{doc}.pdf")
        return info if info and info.get("doc") == f"{doc}.pdf" and info.get("version") and not info.get("building") \
            and info.get("layout") and info.get("refs") and not info.get("refsPending") else None

    def show(doc):
        """Have the preview build doc, and wait until it has."""
        now = wait_for("the template papers' preview", lambda: ask(f"/status/{doc}.pdf"), timeout=60)
        if now.get("doc") != f"{doc}.pdf" and not ask("/switch", {"doc": doc}):
            fail(f"the preview did not switch to {doc}.tex")
        return wait_for(f"{doc}.pdf, built with its references", lambda: built(doc), timeout=240)

    try:
        docs, problems = [], []
        for doc, _, want in PAPERS:
            info = show(doc)
            venue, layout, refs = info.get("venue"), info["layout"], info["refs"]
            got = {"venue": venue and venue["name"], "limit": info.get("pageLimit"), "columns": layout["columns"],
                   "width": layout["width"]}
            if any(got[key] != want[key] for key in ("venue", "limit", "columns")) or abs(got["width"] - want["width"]) > 1:
                problems.append(f"{doc}: {got}, not {want}")
            col = lambda x: 1 if layout["columns"] == 1 or x < layout["left"] + layout["width"] / 2 else 2
            found = {word: (page, col(box[0]), box[1]) for word, (page, box) in headings(os.path.join(paper, f"{doc}.pdf")).items()}
            if want["ends"]:  # (the measure stops 10 points above the heading's baseline: about at its top)
                page, column, top = found.get(want["ends"], (None, None, 0))
                end = {"page": page, "col": column, "top": top, "slack": 3}
            else:  # (the references, where SyncTeX has them; the acknowledgments come before them)
                end = {"page": refs["page"], "col": col(refs["x"]), "top": refs["y"], "slack": 1, "after": found.get("Acknowledgments")}
            if not end["page"] or want["ends"] == "Limitations" and (end["page"], end["col"], col(refs["x"])) != (refs["page"], 1, 2) \
                    or not want["ends"] and not end["after"]:
                problems.append(f"{doc}: the paper has its headings at {found}, its references at {refs} (see PAPERS)")
            docs.append((doc, {**want, **end}))
        if problems:
            fail("the template papers, by the status:\n" + "\n".join(problems))
        ok("a plain article, and ICLR-, ACL- and CVPR-style papers (stand-ins for the venues' styles), get their venue, page"
           " limit, columns and text width")
        templates_browser_checks(f"http://127.0.0.1:{TEMPLATES_PORT + 1}/?t={token}", docs, show)
    finally:
        stop(proc)
