// What this browser remembers for the viewer: keys named latex-workbench:* in localStorage (and in sessionStorage, for
// one tab), read and written through stored, store and unstore here. Imports nothing.

export const PREFIX = "latex-workbench:";

// Whether this browser remembered anything for the viewer before this page loaded.
export const remembered = (() => {
  try {
    return Array.from({ length: localStorage.length }, (_, i) => localStorage.key(i)).some((k) => k?.startsWith(PREFIX));
  } catch {
    return false; // (storage refused, e.g. by the browser's settings)
  }
})();

// What is remembered under name (without the prefix); null for nothing.
export const stored = (name, storage = localStorage) => storage.getItem(PREFIX + name);

export const store = (name, value, storage = localStorage) => storage.setItem(PREFIX + name, value);

export const unstore = (name, storage = localStorage) => storage.removeItem(PREFIX + name);
