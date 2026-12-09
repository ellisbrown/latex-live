// The look: the theme (Auto, which follows the system's light or dark appearance, or Light or Dark whatever the
// system's), the tint of its surfaces (Graphite, Paper, Sage, Mist), and whether the PDF's colors are inverted (for
// reading it dark), which each theme remembers for itself: on in the dark theme and off in the light one, until
// changed. Remembered across sessions, followed by every open window of the viewer, and told to whatever draws in the
// theme's colors itself (onThemeChange: the source pane). viewer.html loads this module ahead of the others and holds
// the first paint until it has run (where the browser can: else viewer.css follows the system's appearance until then),
// so it imports only storage.js.

import { PREFIX, store, stored } from "./storage.js";

export const TINTS = [
  { id: "graphite", label: "Graphite", swatch: "#e5e5e8", darkSwatch: "#202024" },
  { id: "paper", label: "Paper", swatch: "#f0ebe1", darkSwatch: "#25211c" },
  { id: "sage", label: "Sage", swatch: "#e6ece4", darkSwatch: "#1c231e" },
  { id: "mist", label: "Mist", swatch: "#e5ebf2", darkSwatch: "#1a2029" },
];
// The theme's choices, for the ⋯ menu, the top bar and the palette.
export const THEMES = [
  { id: "auto", label: "Auto", icon: "system", title: "Follow the system's light or dark appearance, as it changes" },
  { id: "light", label: "Light", icon: "sun", title: "The light theme, whatever the system's appearance" },
  { id: "dark", label: "Dark", icon: "moon", title: "The dark theme, whatever the system's appearance" },
];

// themeChoice: "auto", "light" or "dark", as chosen; theme: the one shown, "light" or "dark" (for Auto, the system's);
// pdfInvert: whether the PDF's colors are inverted in the theme shown.
export let themeChoice, theme, tint, pdfInvert;
let invertIn; // ({light, dark}: whether each theme inverts the PDF's colors)
const systemDark = matchMedia("(prefers-color-scheme: dark)");
export const systemTheme = () => (systemDark.matches ? "dark" : "light");
const INVERT_KEYS = { light: "pdfInvertLight", dark: "pdfInvertDark" };

// The look as remembered. Before themes, "dark" both darkened the chrome and inverted the PDF: a browser that had it
// on starts with both. Before each theme had its own, one setting (pdfInvert) inverted the PDF in either theme: each
// theme keeps it until it is changed there.
function readLook() {
  const saved = stored("theme"), oldDark = !!stored("dark");
  themeChoice = THEMES.some((t) => t.id === saved) ? saved : oldDark ? "dark" : "auto";
  const savedTint = stored("tint");
  tint = TINTS.some((t) => t.id === savedTint) ? savedTint : "graphite";
  const either = stored("pdfInvert") ?? (oldDark ? "1" : null);
  const inverts = (t, otherwise) => (stored(INVERT_KEYS[t]) ?? either ?? otherwise) === "1";
  invertIn = { light: inverts("light", "0"), dark: inverts("dark", "1") };
}

const listeners = new Set();
export const onThemeChange = (fn) => listeners.add(fn);
function applyLook() {
  theme = themeChoice === "auto" ? systemTheme() : themeChoice;
  pdfInvert = invertIn[theme];
  document.documentElement.dataset.theme = theme;
  document.documentElement.dataset.tint = tint;
  document.body.classList.toggle("pdf-invert", pdfInvert);
  for (const fn of listeners) fn({ theme, themeChoice, tint, pdfInvert });
}

export function chooseTheme(choice) {
  if (!THEMES.some((t) => t.id === choice)) return;
  themeChoice = choice;
  store("theme", choice);
  applyLook();
}
export function setTint(next) {
  if (!TINTS.some((t) => t.id === next)) return;
  tint = next;
  store("tint", tint);
  applyLook();
}
// Invert the PDF's colors, or not, in the theme shown (the other theme keeps its own setting).
export function setPdfInvert(on) {
  invertIn[theme] = !!on;
  store(INVERT_KEYS[theme], on ? "1" : "0");
  applyLook();
}

// (another window of the viewer, e.g. a pop-out, changed the look)
const LOOK_KEYS = ["theme", "tint", "pdfInvert", ...Object.values(INVERT_KEYS)].map((name) => PREFIX + name);
window.addEventListener("storage", (e) => {
  if (!LOOK_KEYS.includes(e.key)) return;
  readLook();
  applyLook();
});
// (the system's appearance changed: Auto follows it, and the top bar's button says what it would do now)
systemDark.addEventListener("change", applyLook);

readLook();
applyLook();
