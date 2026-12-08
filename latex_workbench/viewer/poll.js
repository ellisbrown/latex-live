// The status poll, and loading each new PDF in place; the notes on/off switch picks which build it shows.

import {
  $, ACCESS_ENDED, cleanFile, docFile, editorShown, file, isDiff, liveStatus, setStatus, SIGNED_OUT, UNREACHABLE,
} from "./page.js";
import { readBody, sendJSON, unreachable } from "./net.js";
import { isCollaborator, loadAuthors, me } from "./role.js";
import { assets, doc, eventBus, leaveDocument, pdfjsLib, showDocument, shownVariant, swapDocument } from "./pdfview.js";
import { resetFind } from "./search.js";
import { rebuildAt, seeBuild, setBuildVersion, setShown, shown } from "./build.js";
import { setGutter } from "./layout.js";
import { area, setArea } from "./pagetext.js";
import { hidePreview } from "./preview.js";
import { marks, showUnresolved } from "./marks.js";
import { ed, sourceEpoch, sourceStatus } from "./editor.js";
import { showForward } from "./links.js";
import { showAccessEnded, showBuild } from "./banner.js";
import { checkPages, cleanShown, measureVariant, measuring, notesShown, renderPages, setResult, setVenue } from "./pages.js";
import { fillSectionPages, renderOutline } from "./outline.js";
import { loadMargin, loadNotes, marginOn, recolorNotes, resetMargin, showMarginButton } from "./notes.js";
import { updateCut } from "./cut.js";
import { baseKind, changesOn, setBaselines, trackDocument, updateChanges, wordsPromise } from "./changes.js";
import { noteHead, refreshTab } from "./sidebar.js";
import { showDiffInfo } from "./compare.js";
import { openDoc } from "./docs.js";
import { noteBuild } from "./logs.js";
import { showPresence } from "./presence.js";
import { registerCommands } from "./palette.js";
import { store, stored } from "./storage.js";

// Which build to show: "notes" (the live build) or "clean" (the notes-free build, when there is one).
let view = stored("view") === "notes" ? "notes" : "clean"; // notes-free unless chosen otherwise

// With/without the inline notes: switches the view to the notes-free build (what would be submitted).
function showNotesButton() {
  const b = $("notesView");
  b.textContent = view === "notes" ? "Notes: on" : "Notes: off";
  b.classList.toggle("on", view === "notes");
  b.title = view === "notes" ? "Showing the inline notes; click to show the notes-free build (what you would submit)"
                             : "Showing the notes-free build; click to show the inline notes";
}
function toggleNotesView() {
  view = view === "notes" ? "clean" : "notes";
  store("view", view);
  showNotesButton();
  poll();
}
$("notesView").onclick = toggleNotesView;
showNotesButton();
registerCommands(() => ($("notesView").hidden ? [] : [
  { title: view === "notes" ? "Notes: off (the notes-free build, as submitted)" : "Notes: on (the notes in the text)", sub: "PDF", icon: "notes",
    run: toggleNotesView }]));

let loading = false;
const baselineAsked = { head: 0, push: 0 }; // (when this tab last asked for each baseline: POST /baseline)
let askingBaselines = false; // (one round of those POSTs at a time: askBaselines)
let forwardSeq = null;

// With LATEX_WORKBENCH_TIMING=1 (info.timing: the server's clock when it answered), log in the console how long a new PDF
// took from its publish to the screen: until this tab's poll got the answer that showed it (on the server's clock), the
// answer's trip, fetching and parsing it, swapping it in, and drawing its first page. at: when, on this machine's clock.
function timeLoad(name, version, info, asked, answered) {
  if (!info.timing) return () => {};
  const waited = Math.round(info.timing.now * 1000 - Number(version) / 1e6);
  const marks = { asked, answered };
  return (mark) => {
    marks[mark] = performance.now();
    if (mark !== "shown") return;
    const drawn = (e) => {
      eventBus.off("pagerendered", drawn);
      const now = performance.now(), ms = (a, b) => Math.round(marks[b] - marks[a]);
      console.log(`latex-workbench timing: ${name}: published→answered ${waited} ms, answer ${ms("asked", "answered")} ms, `
                  + `fetch+parse ${ms("answered", "parsed")} ms, swap ${ms("parsed", "shown")} ms, `
                  + `page ${e.pageNumber} drawn ${Math.round(now - marks.shown)} ms; published→drawn `
                  + `${waited + Math.round(now - marks.answered)} ms; at ${Date.now()}`);
    };
    eventBus.on("pagerendered", drawn);
  };
}

// The main text's extent (the page badge, space hints and section lengths) of the build on screen. Its references'
// start (refs) comes with the status, or a little later (refsPending: the server is looking it up): the PDF shows
// meanwhile, and is measured once a later poll brings them (measureWhenRefs, until then).
let measureWhenRefs = null;
function measureShown(d, variant, version, refs, limit) {
  checkPages(d, refs || null, limit).then((r) => {
    setResult(variant, version, r);
    renderPages(); refreshTab(); fillSectionPages(); updateCut();
  }).catch((e) => console.warn(e));
}

async function load(name, version, variant, info, timed = () => {}) {
  // Fetch and parse the new PDF before swapping, so the old one stays visible meanwhile.
  const next = await pdfjsLib.getDocument({ url: `pdf/${encodeURIComponent(name)}?v=${version}`, ...assets }).promise;
  timed("parsed");
  // Text changes only within one build (the notes-free one differs from the live one everywhere).
  const oldWords = variant === shownVariant && wordsPromise && await wordsPromise.catch(() => null);
  hidePreview();
  // A rebuild of the build on screen goes in place, its margin bubbles kept until the new ones are placed; anything
  // else (the other build, or other pages) replaces the document, with the gutters it will need from the start.
  if (!(variant === shownVariant && await swapDocument(next))) {
    leaveDocument();
    resetMargin();
    if (variant !== "clean") setGutter(false);
    else if (marginOn && !isDiff) setGutter(true, area.columns === 2); // (dropped again if no notes need them)
    showDocument(next, variant);
  }
  timed("shown");
  showMarginButton();
  marks.cut.clear();
  resetFind(); // the find controller starts over with the new document
  $("count").textContent = next.numPages;
  const time = new Date().toLocaleTimeString();
  liveStatus(`✓ ${time.replace(/\s*[AP]M$/i, "")}`, "fresh", `Updated at ${time}`);
  setTimeout(() => $("status").classList.remove("fresh"), 1500);
  trackDocument(next, variant, oldWords);
  wordsPromise.then(showUnresolved).catch((e) => console.warn(e));
  updateChanges();
  renderOutline().catch(() => {});
  if (!isDiff) loadNotes().catch(() => {});
  if (!isDiff) loadAuthors().then(recolorNotes).catch(() => {});
  if (!isDiff && variant === "clean") loadMargin(next).catch((e) => { console.warn(e); setGutter(false); });
  const built = variant === "clean" ? info.clean : info;
  measureWhenRefs = !isDiff && built.refsPending ? { d: next, variant, version } : null;
  if (!isDiff) {
    if (!built.refsPending) measureShown(next, variant, version, built.refs, info.pageLimit);
  } else {
    setResult(variant, version, null);
    renderPages();
    refreshTab();
    updateCut();
  }
}

// One poll at a time, and none waits more than 10 s: a connection that died without closing (one the browser
// kept from before the preview restarted, say) would otherwise hold its request, and every later poll would
// queue behind the few connections the browser opens to this port, which every viewer on it shares.
let polling = false, pollFailed = ""; // (why the last poll failed, which the status line says)
const BUSY = "The preview is busy — retrying…";
// While a new PDF is on its way (a build runs, the notes-free pass after it hasn't published yet, or where the
// references start is being looked up), the owner's viewer polls every HURRY ms instead of the usual four times a
// second, so that it shows the PDF as soon as it is published; coauthors' viewers keep their pace, as there may be
// many. The notes-free pass is waited for at most HURRY_FOR ms after the build (it may have failed).
const HURRY = 50, HURRY_FOR = 30000;
let hurry = false, hurryTimer = null, versionAt = 0, lastVersion = null; // (one hurried poll pending at a time)
// A tab in the background (or a minimized window) polls only every HIDDEN ms, and again as soon as it shows.
const HIDDEN = 5000;
let polledAt = 0;
document.addEventListener("visibilitychange", () => { if (!document.hidden && polledAt) poll(); }); // (once start has polled: who is asking is known)
// A GET builds nothing, so the baselines that the change highlights compare with are asked for with POST /baseline
// once the status says one is waiting for its commit (each at most every 3 s): the one shown, and outside shared mode
// also HEAD's, so that switching to it is quick (and the last push's, when it is HEAD, comes from it). A server older
// than this viewer outside shared mode doesn't say it takes the POST (me.can.baseline): its GET still builds them.
async function askBaselines(info, against) {
  if (askingBaselines || me.can.baseline === false || (!me.shared && !me.can.baseline)) return;
  const kinds = [...new Set([...(me.shared ? [] : ["head"]), ...(against === "head" || against === "push" ? [against] : [])])];
  askingBaselines = true;
  try {
    for (const kind of kinds.sort()) { // (head first, answered before the last push's, which uses it when it is the same commit)
      if (info[kind]?.state !== "waiting" || Date.now() - baselineAsked[kind] <= 3000) continue;
      baselineAsked[kind] = Date.now();
      const got = await sendJSON("baseline", { kind });
      if (kind === "head" && got.ok && got.body.state === "waiting") break; // (not started yet: the last push's then neither)
    }
  } finally {
    askingBaselines = false;
  }
}

export async function poll() {
  if (loading || polling || (document.hidden && Date.now() - polledAt < HIDDEN)) return;
  polling = true;
  polledAt = Date.now();
  hurry = false;
  const epoch = sourceEpoch;
  const asked = performance.now();
  try {
    const query = new URLSearchParams();
    const against = changesOn ? baseKind() : null; // (the server builds a baseline only when asked: askBaselines)
    if (against === "push") query.set("base", against); // (a server older than POST /baseline outside shared mode builds it then)
    if (ed && editorShown()) query.set("open", ed.path); // (and the open source file's version on disk)
    const r = await fetch(`status/${encodeURIComponent(file)}${query.toString() ? `?${query}` : ""}`,
                          { cache: "no-store", signal: AbortSignal.timeout(10000) })
      .catch((e) => { throw ["TimeoutError", "AbortError"].includes(e.name) ? e : new Error(UNREACHABLE); });
    if (r.status === 403) throw new Error(ACCESS_ENDED);
    if (r.status === 429) throw new Error(BUSY); // (too many of this person's requests at once: the next poll asks again)
    if (r.redirected || r.status === 401 || (r.ok && !/json/.test(r.headers.get("Content-Type") || ""))) throw new Error(SIGNED_OUT);
    if (!r.ok) {
      const body = await readBody(r);
      throw new Error(unreachable(r, body) || r.status >= 500 ? UNREACHABLE
                      : r.status === 404 ? "server is older than this viewer: restart the LaTeX build task" : `status ${r.status}`);
    }
    const info = await r.json();
    const answered = performance.now();
    if (info.version !== lastVersion) [lastVersion, versionAt] = [info.version, Date.now()];
    const cleanBehind = !isDiff && view === "clean" && info.clean?.version && BigInt(info.clean.version) < BigInt(info.version || 0)
      && Date.now() - versionAt < HURRY_FOR;
    hurry = !isCollaborator() && !document.hidden && !!(info.building || cleanBehind || info.refsPending || info.clean?.refsPending);
    if (pollFailed) { setStatus(""); liveStatus(""); } // (it answers again: the error is no longer the live state either)
    pollFailed = "";
    sourceStatus(info.source, epoch);
    if (!isDiff) seeBuild(!!info.building, info.build?.ok === false);
    if (!isDiff && info.doc && info.doc !== docFile) return openDoc(info.doc); // the server builds another document now
    if (!isDiff) noteBuild(info);
    showPresence(info.presence);
    if (info.layout) setArea(info.layout);
    setVenue(info.venue);
    showBuild(info.building ? null : info.build, info.building ? null : info.cleanBuild, info.building ? null : info.overwritten);
    showDiffInfo(info.diff);
    $("texImage").hidden = !info.texImage; // builds fall back to the host's TeX; SyncTeX may not work
    $("texImage").title = info.texImage || "";
    $("texImage").textContent = info.texImage?.startsWith("no synctex") ? "⚠ no SyncTeX" : "⚠ TeX image missing";
    const running = info.latexWorkbench || info.latexLive; // (latexLive: a preview from before 0.5.0, still running after an update)
    $("updated").hidden = !running?.updated || isCollaborator(); // (only the owner can restart the preview)
    $("versionInfo").textContent = running ? `latex-workbench ${running.version}` : "";
    if (info.building) liveStatus(isDiff ? "building diff…" : "building…", "busy");
    else if ($("status").className === "busy" && Date.now() - rebuildAt > 4000) liveStatus(info.build?.ok === false ? "build failed" : "", info.build?.ok === false ? "error" : "");
    if (!info.version) return info.building || liveStatus(`waiting for ${file}…`);
    setBuildVersion(info.version);
    setBaselines(info.head || null, info.push || null);
    noteHead(info.head?.sha); // (the History tab follows new commits)
    askBaselines(info, against); // (not waited for: the poll goes on)
    $("notesView").hidden = isDiff || !info.clean?.version;
    // (only a paper with notes has a version without them, or notes for the margin; and only a role that may download them sees them)
    for (const id of ["downloadClean", "downloadReview", "downloadAnnotated"]) $(id).hidden = isDiff || !info.clean?.version || !me.can.download;
    $("downloadArxiv").hidden = isDiff || !me.can.arxiv; // (with notes or without: the owner's)
    $("downloadPdf").textContent = isDiff ? "This comparison" : $("notesView").hidden ? "PDF" : "PDF with notes";
    const clean = !isDiff && view === "clean" && info.clean?.version ? info.clean : null;
    const want = clean ? `clean:${clean.version}` : info.version;
    if (want !== shown) {
      loading = true;
      const [name, version] = clean ? [cleanFile, clean.version] : [file, info.version];
      await load(name, version, clean ? "clean" : "notes", info, timeLoad(name, version, info, asked, answered));
      setShown(want);
    }
    if (measureWhenRefs?.d === doc) { // (its references' start has come since it was loaded)
      const built = measureWhenRefs.variant === "clean" ? info.clean : info;
      if (built?.version === measureWhenRefs.version && !built.refsPending) {
        measureShown(doc, measureWhenRefs.variant, measureWhenRefs.version, built.refs, info.pageLimit);
        measureWhenRefs = null;
      }
    }
    updateChanges();
    if (!isDiff && !measuring) { // the page count of the build that is not on screen
      if (shownVariant === "notes" && info.clean?.version && !info.clean.refsPending && info.clean.version !== cleanShown) measureVariant("clean", info);
      else if (shownVariant === "clean" && !info.refsPending && info.version !== notesShown) measureVariant("notes", info);
    }
    const fwd = info.forward;
    if (fwd && fwd.seq !== forwardSeq) {
      // On first load, only honor a request from the last few seconds (not a stale one).
      const target = shownVariant === "clean" ? fwd.clean : fwd;
      if (target && (forwardSeq !== null || Date.now() / 1000 - fwd.seq < 5)) showForward(target);
      forwardSeq = fwd.seq;
    } else if (forwardSeq === null) {
      forwardSeq = 0;
    }
  } catch (err) {
    const message = ["TimeoutError", "AbortError"].includes(err.name) ? "no answer from the preview" : `${err.message || err}`;
    const said = pollFailed;
    pollFailed = [UNREACHABLE, SIGNED_OUT, BUSY].includes(message) ? message : `${message} (retrying)`;
    if (message === ACCESS_ENDED) showAccessEnded();
    // (said already: it stays on the line, without holding it anew or showing it whole again, so a click dismisses it)
    else if (pollFailed === said) liveStatus(pollFailed, "error");
    else setStatus(pollFailed, "error");
  } finally {
    polling = loading = false;
    if (hurry && !hurryTimer) hurryTimer = setTimeout(() => { hurryTimer = null; poll(); }, HURRY);
  }
}
