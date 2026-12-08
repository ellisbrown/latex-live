// What this browser remembers for the viewer: keys named latex-workbench:* in localStorage (and in sessionStorage, for
// one tab), read and written through stored, store and unstore here. Before 0.5.0 they were named latex-live:*: on its
// first load in a browser, the viewer copies each of those whose new name has nothing yet (once), and leaves them for an
// older viewer, which may still be open; stored reads a key's new name first and falls back to its old one. Unsaved
// edits are not copied: drafts.js reads them under either name. Imports nothing.

export const PREFIX = "latex-workbench:", OLD_PREFIX = "latex-live:";
const MIGRATED = `${PREFIX}migrated`;
const REMOVED = "\u0000removed"; // (what unstore leaves under the new name while the old one has a value: stored reads none)

// The names in storage, read whole before any is written (writing while counting would skip some).
function names(storage) {
  try {
    return Array.from({ length: storage.length }, (_, i) => storage.key(i)).filter((k) => k !== null);
  } catch {
    return []; // (storage refused, e.g. by the browser's settings)
  }
}

// Whether this browser remembered anything for the viewer before this page loaded, under either name.
export const remembered = names(localStorage).some((k) => k.startsWith(PREFIX) || k.startsWith(OLD_PREFIX));

function migrate(storage) {
  try {
    if (storage.getItem(MIGRATED)) return;
    for (const key of names(storage)) {
      if (!key.startsWith(OLD_PREFIX) || key.includes("unsaved:")) continue;
      const name = PREFIX + key.slice(OLD_PREFIX.length);
      if (storage.getItem(name) === null) storage.setItem(name, storage.getItem(key));
    }
    storage.setItem(MIGRATED, "1");
  } catch {
    // (storage full or refused: stored still finds what wasn't copied under its old name; the next load tries again)
  }
}
migrate(localStorage);
migrate(sessionStorage);

// What is remembered under name (without the prefix): under latex-workbench:name, else under latex-live:name (written
// by an older viewer); null for neither, or once unstore removed it.
export function stored(name, storage = localStorage) {
  const value = storage.getItem(PREFIX + name);
  return value === REMOVED ? null : value !== null ? value : storage.getItem(OLD_PREFIX + name);
}

export const store = (name, value, storage = localStorage) => storage.setItem(PREFIX + name, value);

// Forget name, leaving its old name's value (if any) for an older viewer, but not for stored.
export function unstore(name, storage = localStorage) {
  if (storage.getItem(OLD_PREFIX + name) !== null) storage.setItem(PREFIX + name, REMOVED);
  else storage.removeItem(PREFIX + name);
}
