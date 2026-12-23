const STORAGE_KEY = "wingsaga_recent_books";
const COOKIE_KEY = "wingsaga_recent_books";
const MAX_TRACKED = 20;
const COOKIE_MAX_AGE_SECONDS = 60 * 60 * 24 * 180;

function normalizeIds(values) {
  const seen = new Set();
  const ids = [];
  for (const value of values) {
    const id = Number(value);
    if (!Number.isFinite(id) || id <= 0) continue;
    const key = String(id);
    if (seen.has(key)) continue;
    seen.add(key);
    ids.push(key);
  }
  return ids;
}

function readCookieIds() {
  if (typeof document === "undefined") return [];
  const match = document.cookie
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith(`${COOKIE_KEY}=`));
  if (!match) return [];
  return match.slice(COOKIE_KEY.length + 1).split(/[,.|-]/).filter(Boolean);
}

function readStoredIds() {
  try {
    const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]");
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function writeTrackedIds(ids) {
  const list = normalizeIds(ids).slice(0, MAX_TRACKED);
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(list));
  } catch {
    // Storage can be unavailable in private mode; the cookie still carries the signal.
  }
  if (typeof document !== "undefined") {
    document.cookie = `${COOKIE_KEY}=${list.join(".")}; path=/; max-age=${COOKIE_MAX_AGE_SECONDS}; SameSite=Lax`;
  }
  return list;
}

/** Remember a story the reader opened. Newest ids come first. */
export function trackViewedBook(bookId) {
  const id = Number(bookId);
  if (!Number.isFinite(id) || id <= 0) return;
  writeTrackedIds([id, ...readStoredIds(), ...readCookieIds()]);
}

/** Recently viewed story ids, newest first (cookie + localStorage). */
export function readTrackedBookIds() {
  return normalizeIds([...readCookieIds(), ...readStoredIds()]).slice(0, MAX_TRACKED);
}
