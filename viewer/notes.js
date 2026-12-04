// The notes: listed in the sidebar, and as bubbles in the margin of the notes-free view.

import { $, cleanFile, el, file, hubBase, isDiff, setTabCount } from "./page.js";
import { authors, canOpenFile, editorAllowed, opensAt, setWho, who } from "./role.js";
import { doc, eventBus, pageFrame, shownVariant, viewer } from "./pdfview.js";
import { GUTTER, gutters, onGutters, setGutter } from "./layout.js";
import { columnAt, columnMid, norm, textLines } from "./pagetext.js";
import { openSource, showSource } from "./links.js";
import { noteTools } from "./comments.js";
import { setNoteMacros } from "./cm.js";
import { getJSON } from "./net.js";

// Notes (\todo and per-author note macros) from live.py, in reading order. Click one to see
// it in the PDF; click its file:line to open it in the editor.
// Each note macro's color is the one the paper's definition of it sets (/authors), or a hue from the author's label.
// Chips and margin-bubble tags use a soft tint of that color with high-contrast ink of the same hue (darkened on
// light surfaces, lightened on dark surfaces, >= 5:1 in both), while thin accents (bubble borders, wires, carets,
// editor underlines) keep the rich mid-tone color (tamed only when nearly white or black).
const luminance = (rgb) => rgb.map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
  .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
const contrast = (a, b) => { const la = luminance(a), lb = luminance(b); return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05); };
const blend = (fg, bg, alpha) => fg.map((v, i) => v * alpha + bg[i] * (1 - alpha));
const hexOf = (rgb) => `#${rgb.map((v) => Math.max(0, Math.min(255, Math.round(v * 255))).toString(16).padStart(2, "0")).join("")}`;
function hslToHex(h, s, l) {
  const f = (n) => {
    const k = (n + h / 30) % 12, a = s * Math.min(l, 1 - l);
    return l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1));
  };
  return hexOf([f(0), f(8), f(4)]);
}
function makePalette(hex) {
  const rgb = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  let acc = rgb;
  if (luminance(acc) > 0.55) { // (very light/neon colors like yellow or lime stay visible on white)
    let t = 0;
    while (t < 0.7 && luminance(acc.map((v) => v * (1 - t))) > 0.42) t += 0.02;
    acc = acc.map((v) => v * (1 - t));
  } else if (luminance(acc) < 0.02) { // (pure black stays visible as a border/wire in dark theme)
    let t = 0;
    while (t < 0.6 && luminance(acc.map((v) => v + (1 - v) * t)) < 0.04) t += 0.02;
    acc = acc.map((v) => v + (1 - v) * t);
  }
  const lightBgs = [[1, 1, 1], [0xf4 / 255, 0xf4 / 255, 0xf6 / 255]].map((bg) => blend(acc, bg, 0.14));
  let lt = 0;
  while (lt < 1 && lightBgs.some((bg) => contrast(acc.map((v) => v * (1 - lt)), bg) < 5.0)) lt += 0.02;
  const darkBgs = [[0x1b / 255, 0x1b / 255, 0x1f / 255], [0x22 / 255, 0x22 / 255, 0x27 / 255]].map((bg) => blend(acc, bg, 0.18));
  let dt = 0;
  while (dt < 1 && darkBgs.some((bg) => contrast(acc.map((v) => v + (1 - v) * dt), bg) < 5.0)) dt += 0.02;
  return {
    accent: hexOf(acc),
    lightInk: hexOf(acc.map((v) => v * (1 - Math.min(1, lt)))),
    darkInk: hexOf(acc.map((v) => v + (1 - v) * Math.min(1, dt))),
  };
}
const palettes = new Map();
function notePalette(macro, author) {
  const color = authors.find((a) => a.macro === macro)?.color;
  const key = typeof color === "string" && /^#[0-9a-f]{6}$/i.test(color)
    ? color.toLowerCase()
    : hslToHex(([...author].reduce((h, c) => h * 31 + c.charCodeAt(0), 7) % 360 + 360) % 360, 0.62, 0.45);
  if (!palettes.has(key)) palettes.set(key, makePalette(key));
  return palettes.get(key);
}
function applyChip(node, pal) {
  node.style.setProperty("--chip", pal.accent);
  node.style.setProperty("--chip-ink-light", pal.lightInk);
  node.style.setProperty("--chip-ink-dark", pal.darkInk);
}
let colorsShown = "";
// Once /authors has come (after the notes, say): the notes again in their macros' colors, if those changed.
export function recolorNotes() {
  const key = JSON.stringify(authors.map((a) => [a.macro, a.color]));
  if (key === colorsShown) return;
  colorsShown = key;
  renderNotes();
  drawAllMargins();
  if (editorAllowed()) markNotes();
}
const hiddenAuthors = new Set(JSON.parse(localStorage.getItem(`latex-live:${hubBase}hiddenAuthors`) || "[]"));
let noteList = [];
// For editors (/notehint): the comment line that would make the paper's note-like macros note macros, while it has
// none, and what its declarations name that is no note macro.
let noteHint = null;
// A list of notes that live.py sends (getJSON); a failure throws, which keeps what is shown (the callers carry on).
async function listOf(path) {
  const got = await getJSON(path);
  if (!got.ok || !Array.isArray(got.body)) throw new Error(got.error || "not a list of notes");
  return got.body;
}
let notesSeq = 0;
export async function loadNotes() {
  const seq = ++notesSeq;
  const [list, hint] = await Promise.all([
    listOf(`notes/${encodeURIComponent(file)}`),
    editorAllowed() ? getJSON(`notehint/${encodeURIComponent(file)}`) : null,
  ]);
  if (seq !== notesSeq) return; // (a newer reload overtook this one)
  noteList = list;
  setTabCount("notes", noteList.length);
  if (hint) noteHint = hint.ok && hint.body && typeof hint.body === "object" ? hint.body : null;
  renderNotes();
  if (editorAllowed()) markNotes();
}
// The note macros, marked in the source pane in their authors' colors: those of the notes, and those the paper defines.
function markNotes() {
  const macros = new Map([...authors, ...noteList].filter((n) => n.macro).map((n) => [n.macro, n.author]));
  setNoteMacros([...macros].map(([macro, author]) => ({ macro, author, color: notePalette(macro, author).accent })));
}
function renderNotes() {
  const panel = $("notes");
  const scroll = panel.scrollTop;
  const counts = {}, macros = {};
  for (const n of noteList) { counts[n.author] = (counts[n.author] || 0) + 1; macros[n.author] ??= n.macro; }
  const filters = el("div", { className: "filters" });
  for (const [author, count] of Object.entries(counts)) {
    const chip = el("span", { className: `chip${hiddenAuthors.has(author) ? " off" : ""}`, textContent: `${author} ${count}`,
                              title: "Show or hide this author's notes" });
    applyChip(chip, notePalette(macros[author], author));
    chip.onclick = () => {
      hiddenAuthors.has(author) ? hiddenAuthors.delete(author) : hiddenAuthors.add(author);
      localStorage.setItem(`latex-live:${hubBase}hiddenAuthors`, JSON.stringify([...hiddenAuthors]));
      renderNotes();
      drawAllMargins();
    };
    filters.append(chip);
  }
  const items = noteList.filter((n) => !hiddenAuthors.has(n.author)).map((n) => {
    const who = el("span", { className: "chip who", textContent: n.author });
    applyChip(who, notePalette(n.macro, n.author));
    const where = opensAt(el("span", { className: "where", textContent: `${n.file.replace(/^.*\//, "")}:${n.line}` }), `${n.file}:${n.line}`);
    where.onclick = (e) => { e.stopPropagation(); openSource(n.file, n.line); };
    const row = el("div", { className: "note", title: "Show in the PDF" }, who, ...(canOpenFile(n.file) ? [where] : []),
                   el("div", { className: "text", textContent: n.text || "(empty)" }));
    const tools = noteTools(n);
    if (tools) who.after(tools);
    row.onclick = () => showSource(n.file, n.line);
    return row;
  });
  const hints = [];
  if (!noteList.length && typeof noteHint?.suggest === "string" && noteHint.suggest)
    hints.push(el("div", { className: "hint" },
                  "This paper defines macros that look like notes. To list them here, add this line to its preamble:",
                  el("code", { textContent: noteHint.suggest })));
  if (Array.isArray(noteHint?.ignored) && noteHint.ignored.length)
    hints.push(el("div", { className: "hint" }, "Not note macros (no one-argument definition, or not a name): ",
                  el("code", { textContent: noteHint.ignored.map(String).join(" ") })));
  const empty = el("div", { className: "empty", textContent: "No inline notes in the source." });
  panel.replaceChildren(...(noteList.length ? [filters, ...items] : [empty]), ...hints);
  panel.scrollTop = scroll;
}

// Margin notes: in the notes-free view, each note as a bubble in a gutter right of its page (with
// two columns, a left-column note's in a gutter left of it), wired to a caret where it sits in the
// text. live.py (/margin) gives, per note, where its source line landed (SyncTeX) and the typeset
// words around it; those words, found in the page text, put the caret between two words. Hover a
// bubble or caret to follow the wire; click to open the source. Where the PDF's pane is too narrow for the gutters
// (layout.js), a left column's bubbles go right of the page, or the notes show only their carets (hover one to read
// its note).
export let marginOn = localStorage.getItem("latex-live:margin") !== "0";
let marginAnchors = new Map(); // page -> [{note, x, top, left}] (points from the top-left of the page as shown, baseline)
export function resetMargin() { marginAnchors = new Map(); } // (a new document: loadMargin anchors its notes)
const leftOfPage = (a) => a.left; // a note in the left column
const bubblesShown = () => gutters.right || gutters.left;

// The gutters the notes need: right, and left too for notes in a left column.
function fitGutters() {
  const all = [...marginAnchors.values()].flat();
  setGutter(marginOn && all.some((a) => !leftOfPage(a)), marginOn && all.some(leftOfPage));
}
export function showMarginButton() {
  const b = $("marginBtn");
  b.hidden = isDiff || shownVariant !== "clean";
  b.classList.toggle("on", marginOn);
  b.title = !marginOn ? "Show the notes as bubbles in the margin, wired to where they sit"
          : bubblesShown() || !marginAnchors.size ? "Showing the notes as bubbles in the margin; click to hide them"
          : "No room for the bubbles beside the page at this width: hover a note's caret to read it (click to hide them)";
}
onGutters(() => { showMarginButton(); drawAllMargins(); });
$("marginBtn").onclick = () => {
  marginOn = !marginOn;
  localStorage.setItem("latex-live:margin", marginOn ? "1" : "0");
  showMarginButton();
  fitGutters();
  drawAllMargins();
};

export async function loadMargin(d) {
  const notes = await listOf(`margin/${encodeURIComponent(cleanFile)}`);
  const anchors = new Map();
  for (const n of notes) {
    const a = await anchorNote(d, n);
    const { area: shown } = await textLines(d, a.page);
    if (d !== doc) return; // a newer build arrived meanwhile
    if (!anchors.has(a.page)) anchors.set(a.page, []);
    anchors.get(a.page).push({ note: n, ...a, left: columnMid(shown) !== null && columnAt(a.x, shown) === 1 });
  }
  marginAnchors = anchors;
  fitGutters();
  showMarginButton();
  drawAllMargins();
}

// Where a note's caret goes: right after its preceding words (or before its following ones) in
// the page text near where SyncTeX put its line, else on the whole page; failing both, at the end
// (or start) of that line. (On the page as shown: its points, from the server, are turned with a turned page.)
async function anchorNote(d, note) {
  const frames = new Map();
  for (const p of new Set(note.points.map((p) => p[0]))) frames.set(p, pageFrame(await d.getPage(p)));
  const n = { ...note, points: note.points.map(([p, x, y]) => [p, ...frames.get(p).point(x, y)]) };
  const pages = [...frames.keys()];
  if (n.side !== "after") pages.reverse(); // a note after its line's text: the last page it reaches
  const before = norm(n.before.normalize("NFKC")), after = norm(n.after.normalize("NFKC"));
  const trailing = n.before.trimEnd().match(/[^\p{L}\p{N}\s]*$/u)[0].length; // the caret goes after "word)." too
  // Longest context first; shorter keys only near the note's own lines, where a short match is unlikely to be wrong.
  for (const [len, bands] of [[30, [true, false]], [14, [true]]]) {
    const b = before.slice(-len), a = after.slice(0, len);
    for (const band of bands) {
      // A float's caption can land a page away from where SyncTeX puts a note next to it.
      const spill = [Math.min(...pages) - 1, Math.max(...pages) + 1].filter((p) => p >= 1 && p <= d.numPages);
      for (const page of band ? pages : len === 30 ? [...pages, ...spill] : []) {
        const ys = n.points.filter((p) => p[0] === page).map((p) => p[2]);
        const { lines: all, area: shown } = await textLines(d, page);
        const col = columnAt((n.points.find((p) => p[0] === page) || n.points[0])[1], shown);
        const lines = all.filter((l) => !l.col || l.col === col || !band); // (with two columns: the note's own)
        const near = band ? lines.filter((l) => l.top > Math.min(...ys) - 14 && l.top < Math.max(...ys) + 14) : lines;
        let text = "";
        const at = []; // per character of text: [x0, x1, top]
        for (const l of near) {
          for (const p of l.parts) {
            const chars = [...p.str];
            chars.forEach((c, i) => {
              const x0 = p.x + p.w * i / chars.length, x1 = p.x + p.w * (i + 1) / chars.length, keys = norm(c.normalize("NFKC"));
              for (const k of keys) { text += k; at.push([x0, x1, l.top, []]); }
              if (!keys && c.trim() && at.at(-1)?.[2] === l.top) at.at(-1)[3].push(x1); // punctuation right after it
            });
          }
        }
        let i;
        if (b.length >= 6 && (i = text.lastIndexOf(b)) >= 0) {
          const [, x1, top, punct] = at[i + b.length - 1];
          return { page, x: (trailing ? punct[trailing - 1] ?? punct.at(-1) ?? x1 : x1) + 1, top };
        }
        if (a.length >= 6 && (i = text.indexOf(a)) >= 0) {
          const [x0, , top] = at[i];
          return { page, x: x0 - 1.5, top };
        }
        if (band || !pages.includes(page)) continue;
        // The context runs across a page break: the page ends with the start of the text after the note,
        // or starts with the end of the text before it.
        for (let k = Math.min(a.length, text.length); k >= 8; k--) {
          if (text.endsWith(a.slice(0, k))) { const [x0, , top] = at[text.length - k]; return { page, x: x0 - 1.5, top }; }
        }
        for (let k = Math.min(b.length, text.length); k >= 8; k--) {
          if (text.startsWith(b.slice(-k))) { const [, x1, top] = at[k - 1]; return { page, x: x1 + 1, top }; }
        }
      }
    }
  }
  const p = n.side === "after" || n.side === "near" ? n.points[0] : n.points.at(-1);
  const { lines, area: shown } = await textLines(d, p[0]);
  const line = lines.find((l) => Math.abs(l.top - p[2]) < 2 && (!l.col || l.col === columnAt(p[1], shown)));
  const x = !line ? p[1] : n.side === "after" || n.side === "near" ? line.left - 1.5 : n.side === "before" ? line.right + 1 : p[1];
  return { page: p[0], x, top: p[2] };
}

const SVG = "http://www.w3.org/2000/svg";
function drawMargin(pageNumber) {
  const pageView = viewer.getPageView(pageNumber - 1);
  if (!pageView?.div || !pageView.pdfPage) return;
  pageView.div.querySelector(".ll-margin")?.remove();
  const list = (marginOn && shownVariant === "clean" && marginAnchors.get(pageNumber) || [])
    .filter((a) => !hiddenAuthors.has(a.note.author));
  if (!list.length) return;
  const cw = pageView.div.clientWidth, ch = pageView.div.clientHeight, s = cw / pageFrame(pageView.pdfPage).W;
  const layer = el("div", { className: "ll-margin" }), bubbles = bubblesShown();
  const svg = document.createElementNS(SVG, "svg"); // (wires to a left gutter overflow it)
  svg.setAttribute("width", cw + GUTTER);
  svg.setAttribute("height", ch);
  if (bubbles) layer.append(svg);
  pageView.div.append(layer);
  const items = list.map((a) => {
    const n = a.note, pal = notePalette(n.macro, n.author), left = leftOfPage(a) && gutters.left;
    const bubble = el("div", { className: `ll-bubble${left ? " left" : ""}`, title: `${n.file}:${n.line}` },
                      el("div", { className: "text" }, el("b", { textContent: n.author }), n.text || "(empty)"));
    if (canOpenFile(n.file)) opensAt(bubble, `${n.file}:${n.line}`);
    bubble.style[left ? "borderRightColor" : "borderLeftColor"] = pal.accent;
    applyChip(bubble.querySelector("b"), pal);
    const tools = noteTools(n);
    if (tools) bubble.prepend(tools);
    const caret = el("div", { className: "caret", title: `${n.author}: ${n.text}` });
    const x = a.x * s, y = a.top * s;
    Object.assign(caret.style, { left: `${x}px`, top: `${y - 8.5 * s}px`, height: `${11 * s}px`, background: pal.accent });
    const path = document.createElementNS(SVG, "path");
    path.setAttribute("stroke", pal.accent);
    svg.append(path);
    layer.append(caret);
    if (bubbles) layer.append(bubble);
    const hot = (on) => { for (const e of [bubble, caret, path]) e.classList.toggle("hot", on); };
    for (const e of [bubble, caret]) {
      e.onmouseenter = () => hot(true);
      e.onmouseleave = () => hot(false);
      e.onclick = (ev) => { ev.stopPropagation(); if (canOpenFile(n.file)) openSource(n.file, n.line); };
    }
    return { bubble, path, x, y, s, left };
  }).sort((a, b) => a.y - b.y || a.x - b.x);
  if (!bubbles) return;
  // In each gutter, stack the bubbles in reading order, each as close to its line as the ones
  // above allow; pull them up from the page bottom if they run past it; then undo any overlap that left.
  for (const side of [items.filter((it) => !it.left), items.filter((it) => it.left)]) {
    let y = 0;
    for (const it of side) { it.h = it.bubble.offsetHeight; it.top = Math.max(it.y - 12, y); y = it.top + it.h + 4; }
    let limit = ch;
    for (const it of [...side].reverse()) { it.top = Math.max(0, Math.min(it.top, limit - it.h)); limit = it.top - 4; }
    y = 0;
    for (const it of side) { it.top = Math.max(it.top, y); y = it.top + it.h + 4; }
  }
  for (const it of items) {
    it.bubble.style.top = `${it.top}px`;
    const base = it.y + 2.5 * it.s, by = it.top + Math.min(12, it.h / 2);
    it.path.setAttribute("d", it.left ? `M${it.x},${base} H0 C-10,${base} -6,${by} -16,${by}`
                                      : `M${it.x},${base} H${cw} C${cw + 10},${base} ${cw + 6},${by} ${cw + 16},${by}`);
  }
}
const drawAllMargins = () => { for (let n = 1; n <= (doc?.numPages || 0); n++) drawMargin(n); };
eventBus.on("pagerendered", (e) => drawMargin(e.pageNumber));

$("whoPick").onchange = (e) => {
  setWho(e.target.value);
  localStorage.setItem(`latex-live:${hubBase}who`, who);
  renderNotes();
  drawAllMargins();
};
