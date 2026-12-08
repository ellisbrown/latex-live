// The look: the light or dark theme, the tint of its surfaces (Graphite, Paper, Sage, Mist), and whether the PDF's
// colors are inverted (for reading it dark, in either theme). Remembered across sessions, followed by every open
// window of the viewer, and told to whatever draws in the theme's colors itself (onThemeChange: the source pane).

import { store, stored } from "./storage.js";

export const TINTS = [
  { id: "graphite", label: "Graphite", swatch: "#e5e5e8", darkSwatch: "#202024" },
  { id: "paper", label: "Paper", swatch: "#f0ebe1", darkSwatch: "#25211c" },
  { id: "sage", label: "Sage", swatch: "#e6ece4", darkSwatch: "#1c231e" },
  { id: "mist", label: "Mist", swatch: "#e5ebf2", darkSwatch: "#1a2029" },
];

export let theme, tint, pdfInvert;
// The look as remembered. Before themes, "dark" both darkened the chrome and inverted the PDF: a browser that had
// it on starts with both (and from then on, the two are apart).
function readLook() {
  const saved = stored("theme"), oldDark = !!stored("dark");
  theme = saved === "dark" || saved === "light" ? saved : oldDark ? "dark" : "light";
  const savedTint = stored("tint");
  tint = TINTS.some((t) => t.id === savedTint) ? savedTint : "graphite";
  const invert = stored("pdfInvert");
  pdfInvert = invert === null ? oldDark : invert === "1";
}

const listeners = new Set();
export const onThemeChange = (fn) => listeners.add(fn);
function applyLook() {
  document.documentElement.dataset.theme = theme;
  document.documentElement.dataset.tint = tint;
  document.body.classList.toggle("pdf-invert", pdfInvert);
  for (const fn of listeners) fn({ theme, tint, pdfInvert });
}

export function setTheme(next) {
  theme = next === "dark" ? "dark" : "light";
  store("theme", theme);
  applyLook();
}
export function setTint(next) {
  if (!TINTS.some((t) => t.id === next)) return;
  tint = next;
  store("tint", tint);
  applyLook();
}
export function setPdfInvert(on) {
  pdfInvert = !!on;
  store("pdfInvert", pdfInvert ? "1" : "0");
  applyLook();
}

// (another window of the viewer, e.g. a pop-out, changed the look)
window.addEventListener("storage", (e) => {
  if (!["latex-workbench:theme", "latex-workbench:tint", "latex-workbench:pdfInvert"].includes(e.key)) return;
  readLook();
  applyLook();
});

readLook();
applyLook();
