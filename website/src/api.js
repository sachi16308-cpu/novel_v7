import { optimizeCoverFile } from "./utils/coverImages";

const configuredApiBaseUrl = (import.meta.env.VITE_API_BASE_URL || "").trim();
const isLoopbackApi = /^https?:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/i.test(
  configuredApiBaseUrl,
);
const useDevelopmentProxy = import.meta.env.DEV && !configuredApiBaseUrl;
const sameOriginSetting = import.meta.env.VITE_USE_SAME_ORIGIN_API;
const useSameOriginApi = sameOriginSetting === "true"
  || (sameOriginSetting !== "false" && (!configuredApiBaseUrl || import.meta.env.PROD));
// Cloudflare quick tunnels expose the local Vite server. Keep API calls same-origin
// so Vite's /api proxy forwards them without a browser CORS preflight.
const isCloudflareTunnel = typeof window !== "undefined"
  && window.location.hostname.toLowerCase().endsWith(".trycloudflare.com");
const API_BASE_URL = useSameOriginApi || isCloudflareTunnel || isLoopbackApi || useDevelopmentProxy
  ? ""
  : configuredApiBaseUrl.replace(/\/+$/, "");

const TOKEN_KEY = "novelhub_web_token";
const COOKIE_SESSION_MARKER = "cookie-session";
const DEVICE_ID_KEY = "novelhub_web_device_id";
let guestLoginPromise = null;
let csrfToken = "";
let csrfRefreshPromise = null;

export { API_BASE_URL };

export function getToken() {
  return localStorage.getItem(TOKEN_KEY) || "";
}

export function setToken(token) {
  if (token) localStorage.setItem(TOKEN_KEY, COOKIE_SESSION_MARKER);
  else clearToken();
}

export function clearToken() {
  localStorage.removeItem(TOKEN_KEY);
  csrfToken = "";
}

export async function migrateLegacySession() {
  const stored = localStorage.getItem(TOKEN_KEY) || "";
  if (!stored || stored === COOKIE_SESSION_MARKER) return;
  try {
    const response = await fetch(`${API_BASE_URL}/api/auth/web/session`, {
      method: "POST",
      credentials: "include",
      headers: {
        Authorization: `Bearer ${stored}`,
        "Content-Type": "application/json",
      },
      body: "{}",
    });
    if (!response.ok) return;
    const result = await response.json();
    if (!result?.cookie_session || !result?.csrf_token) return;
    csrfToken = result.csrf_token;
    localStorage.setItem(TOKEN_KEY, COOKIE_SESSION_MARKER);
  } catch {
    // Keep the legacy session for this offline launch and retry next time.
  }
}

export function refreshCsrfToken() {
  // Several callers can need the token at once (boot + an early shelf action).
  // Share one request so they all receive the same token and cookie.
  if (!csrfRefreshPromise) {
    csrfRefreshPromise = (async () => {
      try {
        const res = await fetch(`${API_BASE_URL}/api/auth/csrf`, { credentials: "include" });
        if (!res.ok) return csrfToken;
        const result = await res.json();
        if (typeof result?.csrf_token === "string") csrfToken = result.csrf_token;
        return csrfToken;
      } catch {
        // A temporary API outage should not prevent the app from opening as a guest.
        return csrfToken;
      }
    })().finally(() => {
      csrfRefreshPromise = null;
    });
  }
  return csrfRefreshPromise;
}

export async function initializeWebSession() {
  await migrateLegacySession();
  await refreshCsrfToken();
}

export function resolveAssetUrl(path) {
  const raw = String(path || "").trim();
  if (!raw) return "";
  if (raw.startsWith("data:") || raw.startsWith("blob:")) return raw;
  if (raw.startsWith("//")) return `${window.location.protocol}${raw}`;

  const normalized = raw.replace(/\\/g, "/");
  if (/^https?:\/\//i.test(normalized)) {
    try {
      const url = new URL(normalized);
      if (["localhost", "127.0.0.1", "0.0.0.0"].includes(url.hostname.toLowerCase())) {
        const localPath = `${url.pathname}${url.search}${url.hash}`;
        return API_BASE_URL ? `${API_BASE_URL}${localPath}` : localPath;
      }
    } catch {
      return normalized;
    }
    return normalized;
  }

  if (normalized.includes("story_card_images/") || normalized.includes("\\uploads\\")) {
    const filename = normalized.split("/").filter(Boolean).pop();
    return filename ? `${API_BASE_URL}/uploads/${encodeURIComponent(filename)}` : "";
  }
  if (normalized.startsWith("uploads/")) return `${API_BASE_URL}/${normalized}`;
  if (normalized.startsWith("/uploads/") || normalized.startsWith("/api/")) {
    return `${API_BASE_URL}${normalized}`;
  }
  if (/^[A-Za-z]:\//.test(normalized) || (!normalized.includes("/") && /\.[a-z0-9]{2,5}$/i.test(normalized))) {
    const filename = normalized.split("/").filter(Boolean).pop();
    return filename ? `${API_BASE_URL}/uploads/${encodeURIComponent(filename)}` : "";
  }
  const publicPath = normalized.startsWith("/") ? normalized : `/${normalized}`;
  return `${API_BASE_URL}${publicPath}`;
}

function buildFetchInit(options = {}) {
  const headers = { ...(options.headers || {}) };
  if (!(options.body instanceof FormData)) {
    headers["Content-Type"] = headers["Content-Type"] || "application/json";
  }
  const storedToken = getToken();
  const token = storedToken === COOKIE_SESSION_MARKER ? "" : storedToken;
  if (token) headers.Authorization = `Bearer ${token}`;
  if (csrfToken && !["GET", "HEAD", "OPTIONS"].includes((options.method || "GET").toUpperCase())) {
    headers["X-CSRF-Token"] = csrfToken;
  }
  return { ...options, credentials: "include", headers };
}

function responseError(status, responseText, headers = null) {
  let msg = `Request failed (${status})`;
  if (responseText) {
    try {
      const data = JSON.parse(responseText);
      const detail = data.detail || data.message;
      if (detail) {
        msg = Array.isArray(detail)
          ? detail.map((item) => item.msg || JSON.stringify(item)).join(", ")
          : (typeof detail === "string" ? detail : JSON.stringify(detail));
      } else {
        msg = responseText;
      }
    } catch {
      msg = responseText;
    }
  } else if (status >= 500) {
    msg = `Server error (${status}). Check the backend logs.`;
  }
  const err = new Error(msg);
  err.status = status;
  err.captchaRequired = headers?.get?.("X-Login-Captcha-Required") === "true";
  return err;
}

async function parseResponse(res) {
  if (res.status === 204) return null;
  const text = await res.text();
  if (!text) return null;
  try {
    const data = JSON.parse(text);
    if (typeof data?.csrf_token === "string") csrfToken = data.csrf_token;
    return data;
  } catch {
    return text;
  }
}

async function request(path, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  const isWrite = !["GET", "HEAD", "OPTIONS"].includes(method);
  // Writes fired before the boot session finished had no CSRF header at all,
  // which the API correctly rejects. Wait for the token instead of failing.
  if (isWrite && !csrfToken) await refreshCsrfToken();

  let res = await fetch(`${API_BASE_URL}${path}`, buildFetchInit(options));
  if (!res.ok) {
    let responseText = "";
    try {
      responseText = await res.text();
    } catch {
      // Keep the status-based error when the response body cannot be read.
    }
    // Another tab (or a reload) can refresh the CSRF cookie first, leaving this
    // tab with the previous token. Refresh once and retry the same write.
    if (res.status === 403 && isWrite && path !== "/api/auth/csrf" && /csrf/i.test(responseText)) {
      await refreshCsrfToken();
      res = await fetch(`${API_BASE_URL}${path}`, buildFetchInit(options));
      if (res.ok) return parseResponse(res);
      try {
        responseText = await res.text();
      } catch {
        responseText = "";
      }
    }
    throw responseError(res.status, responseText, res.headers);
  }
  return parseResponse(res);
}

export function getBootstrap() {
  return request("/api/bootstrap");
}

export function getHomeHeroImages() {
  return request("/api/home-hero-images", { cache: "no-store" });
}

export function getHomeSectionsWithBooks() {
  return request("/api/home-sections/with-books", { cache: "no-store" });
}

export function getPublicLandingStats() {
  return request("/api/public/stats", { cache: "no-store" });
}

export function getPublicReviews(bookIds = []) {
  const ids = (Array.isArray(bookIds) ? bookIds : [])
    .map((id) => Number(id))
    .filter((id) => Number.isFinite(id) && id > 0);
  if (!ids.length) return request("/api/public/reviews");
  const query = new URLSearchParams({ book_ids: [...new Set(ids)].slice(0, 500).join(",") });
  return request(`/api/public/reviews?${query.toString()}`, { cache: "no-store" });
}

export function getContentVersion() {
  return request("/api/content/version", {
    cache: "no-store",
    headers: { "Cache-Control": "no-cache" },
  });
}

export function getRecommendations() {
  return request("/api/recommendations", { cache: "no-store" });
}

export function getStoryRecommendations(bookId) {
  const query = new URLSearchParams({ book_id: String(bookId), limit: "12" });
  return request(`/api/recommendations?${query.toString()}`, { cache: "no-store" });
}

// Country-aware, gradually personalised homepage shelves.
export function getRecommendationSections(limit = 15) {
  return request(`/api/recommendations/sections?limit=${Number(limit) || 15}`, { cache: "no-store" });
}

// Recommendation-ranked home page. Every shelf is full (15 cards, 30 for the
// Recommended For You / New Releases four-pack rows) and no story is repeated.
export function getHomeFeed({ refresh = false } = {}) {
  const query = new URLSearchParams();
  if (refresh) {
    const generationId = globalThis.crypto?.randomUUID?.()
      || `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    query.set("generation_id", generationId);
  }
  const suffix = query.size ? `?${query.toString()}` : "";
  return request(`/api/home/feed${suffix}`, { cache: "no-store" });
}

// First-party anonymous visitor identity, consent and country/language choice.
export function initVisitor(payload = {}) {
  return request("/api/visitor/init", { method: "POST", body: JSON.stringify(payload) });
}

export function getVisitorPreferences() {
  return request("/api/visitor/preferences", { cache: "no-store" });
}

export function updateVisitorPreferences(payload = {}) {
  return request("/api/visitor/preferences", { method: "PUT", body: JSON.stringify(payload) });
}

export function mergeVisitorHistory() {
  return request("/api/visitor/merge", { method: "POST", body: "{}" });
}

export function recordVisitorSearch(term, scope = "title") {
  return request("/api/visitor/search", {
    method: "POST",
    body: JSON.stringify({ term: String(term || "").slice(0, 120), scope: scope || "title" }),
  });
}

function privacyConsentEnabled(key) {
  try {
    const value = JSON.parse(localStorage.getItem("wingsaga_privacy_consent_v1") || "{}");
    return value?.[key] === true;
  } catch {
    return false;
  }
}

export function recordVisitorEvent({ bookId, eventType, chapterNumber = 0, progressPercent = 0, readingSeconds = 0 }) {
  if (!privacyConsentEnabled("personalization")) return Promise.resolve({ ok: true, recorded: false });
  return request("/api/visitor/events", {
    method: "POST",
    body: JSON.stringify({
      book_id: Number(bookId) || 0,
      event_type: eventType || "view",
      chapter_number: Number(chapterNumber) || 0,
      progress_percent: Math.max(0, Math.min(100, Number(progressPercent) || 0)),
      reading_seconds: Math.max(0, Math.min(7200, Math.round(Number(readingSeconds) || 0))),
    }),
  });
}

export function recordRecommendationEvents({ bookIds = [], bookId = 0, eventType = "click", section = "" }) {
  if (!privacyConsentEnabled("analytics")) return Promise.resolve({ ok: true, recorded: false });
  return request("/api/recommendations/event", {
    method: "POST",
    body: JSON.stringify({
      book_id: Number(bookId) || 0,
      book_ids: (Array.isArray(bookIds) ? bookIds : []).map((id) => Number(id) || 0).filter(Boolean),
      event_type: eventType || "click",
      section: section || "",
    }),
  });
}

export function recordReadingEvent({ bookId, eventType, chapterNumber = 0, progressPercent = 0, rating = null, readingSeconds = 0 }) {
  if (!privacyConsentEnabled("personalization")) return Promise.resolve({ ok: true, recorded: false });
  return request("/api/reading-events", {
    method: "POST",
    body: JSON.stringify({
      book_id: Number(bookId) || 0,
      event_type: eventType || "view",
      chapter_number: Number(chapterNumber) || 0,
      progress_percent: Math.max(0, Math.min(100, Number(progressPercent) || 0)),
      rating: rating == null ? null : Number(rating),
      reading_seconds: Math.max(0, Math.min(7200, Math.round(Number(readingSeconds) || 0))),
    }),
  });
}

// Lightweight, non-sensitive guest hints (genre/tag names only) merged into the
// signed-in account so cold-start readers keep their choices after login.
export function savePreferenceSignals({ genres = [], tags = [] } = {}) {
  return request("/api/me/preference-signals", {
    method: "POST",
    body: JSON.stringify({ genres, tags }),
  });
}

export function getSearchHistory(scope = "") {
  const query = scope ? `?scope=${encodeURIComponent(scope)}` : "";
  return request(`/api/me/search-history${query}`);
}

export function saveSearchHistory(term, scope) {
  return request("/api/me/search-history", {
    method: "POST",
    body: JSON.stringify({ term, scope }),
  });
}

export function getMe() {
  return request("/api/me");
}

export function getMyReviews() {
  return request("/api/me/reviews");
}

export function getMyReadingStats() {
  return request("/api/me/reading-stats");
}

export function updateMe(payload) {
  return request("/api/me", { method: "PUT", body: JSON.stringify(payload) });
}

export function getMyPreferences() {
  return request("/api/me/preferences");
}

// Fired whenever account preferences change so already-open pages (the home
// feed in particular) rebuild their shelves with the new signals.
export const PREFERENCES_UPDATED_EVENT = "nh:preferences-updated";

function announcePreferencesUpdated(preferences) {
  if (typeof window === "undefined") return;
  try {
    window.dispatchEvent(new CustomEvent(PREFERENCES_UPDATED_EVENT, { detail: preferences || {} }));
  } catch {
    // Saving still succeeded; a listener miss just means no live refresh.
  }
}

export function updateMyPreferences(payload) {
  return request("/api/me/preferences", { method: "PUT", body: JSON.stringify(payload) })
    .then((preferences) => {
      announcePreferencesUpdated(preferences);
      return preferences;
    });
}

export function deactivateMyAccount(password) {
  return request("/api/me/deactivate", { method: "POST", body: JSON.stringify({ password }) });
}

export function deleteMyAccount(password) {
  return request("/api/me/delete", { method: "POST", body: JSON.stringify({ password }) });
}

export function getNotifications() {
  return request("/api/notifications");
}

export function getAdminNotifications() {
  return request("/api/notifications/admin");
}

export function guestLogin() {
  if (guestLoginPromise) return guestLoginPromise;
  let deviceId = localStorage.getItem(DEVICE_ID_KEY);
  if (!deviceId) {
    deviceId = `web-${crypto.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}`}`;
    localStorage.setItem(DEVICE_ID_KEY, deviceId);
  }
  guestLoginPromise = request("/api/auth/guest", {
    method: "POST",
    headers: { "X-Auth-Mode": "cookie" },
    body: JSON.stringify({ device_id: deviceId }),
  }).finally(() => {
    guestLoginPromise = null;
  });
  return guestLoginPromise;
}

export function revokeCurrentSession() {
  return request("/api/auth/logout", { method: "POST", body: "{}" });
}

export function emailLogin(email, password, display_name = "") {
  return request("/api/auth/email", {
    method: "POST",
    body: JSON.stringify({
      email,
      display_name: display_name || email.split("@")[0],
      password: password || undefined,
    }),
  });
}

export function getBook(id) {
  return request(`/api/books/${id}`);
}

/** Chapters include full content from this list endpoint */
export function getBookChapters(storyId) {
  return request(`/api/write/stories/${storyId}/chapters`);
}

export function recordChapterView(storyId, chapterNumber) {
  return request(`/api/books/${storyId}/chapters/${chapterNumber}/view`, { method: "POST" });
}

export function getWriterAnalytics(period = "30d") {
  const query = new URLSearchParams({ period });
  return request(`/api/write/analytics?${query}`);
}

export async function getChapter(storyId, chapterId) {
  const res = await getBookChapters(storyId);
  const items = res?.items || [];
  const found = items.find((c) => String(c.id) === String(chapterId));
  if (!found) throw new Error("Chapter not found");
  return found;
}

export function getBookReviews(bookId) {
  return request(`/api/books/${bookId}/reviews`);
}

export function postBookReview(bookId, payload) {
  return request(`/api/books/${bookId}/reviews`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getLibrary() {
  return request("/api/library");
}

function emitLibraryEvent(name, detail) {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent(name, { detail }));
  }
}

export async function saveLibraryProgress(payload) {
  const result = await request("/api/library", { method: "POST", body: JSON.stringify(payload) });
  emitLibraryEvent("novelhub:library-progress-changed", payload);
  return result;
}

export function updateLibraryEntry(entryId, payload) {
  return request(`/api/library/${entryId}`, { method: "PUT", body: JSON.stringify(payload) });
}

export function deleteLibraryEntry(entryId) {
  return request(`/api/library/${entryId}`, { method: "DELETE" });
}

export function getReadingLists() {
  return request("/api/reading-lists");
}

export async function addReadingListItem(listId, bookId) {
  const result = await request(`/api/reading-lists/${listId}/items`, {
    method: "POST",
    body: JSON.stringify({ book_id: Number(bookId) }),
  });
  emitLibraryEvent("novelhub:reading-lists-changed", { listId, bookId });
  return result;
}

/** Ensure a default list exists, then add the book */
export async function addToReadingList(bookId) {
  const lists = await getReadingLists();
  const items = lists?.items || lists || [];
  const defaultList = items.find((item) => ["currently reading", "reading list"].includes(String(item?.name || "").trim().toLowerCase()));
  let listId = defaultList?.id;
  if (!listId) {
    const created = await request("/api/reading-lists", {
      method: "POST",
      body: JSON.stringify({ name: "Currently Reading", story_count: 0, sort_order: 0 }),
    });
    listId = created?.id;
  }
  if (!listId) throw new Error("Could not create reading list");
  return addReadingListItem(listId, bookId);
}

export function likeBook(bookId) {
  return request(`/api/books/${bookId}/like`, { method: "POST", body: "{}" });
}

export function unlikeBook(bookId) {
  return request(`/api/books/${bookId}/like`, { method: "DELETE" });
}

export function getBookLike(bookId) {
  return request(`/api/books/${bookId}/like`);
}

/** Toggle like: POST if not liked, DELETE if liked. Pass currentlyLiked when known. */
export async function toggleBookLike(bookId, currentlyLiked = null) {
  if (currentlyLiked === true) {
    return unlikeBook(bookId);
  }
  if (currentlyLiked === false) {
    return likeBook(bookId);
  }
  // Unknown state: try POST; if fails (already liked), DELETE
  try {
    return await likeBook(bookId);
  } catch (e) {
    const msg = String(e.message || e);
    if (/already|409|400|exist/i.test(msg)) {
      return unlikeBook(bookId);
    }
    // fallback: attempt unlike then like
    try {
      await unlikeBook(bookId);
      return { liked: false };
    } catch {
      throw e;
    }
  }
}

export function getMyStories() {
  return request("/api/write/stories");
}

export function searchStories(q, genre, options = {}) {
  const params = new URLSearchParams();
  if (q) params.set("query", q);
  if (genre) params.set("genre", genre);
  if (options.limit) params.set("limit", String(options.limit));
  if (options.offset) params.set("offset", String(options.offset));
  return request(`/api/search?${params.toString()}`, { cache: "no-store" });
}

export function getSearchSuggestions(query, scope = "title") {
  const term = String(query || "").trim();
  if (!term) return Promise.resolve({ items: [] });
  if (scope === "profile") {
    const params = new URLSearchParams({ query: term, limit: "6" });
    return request(`/api/users/search?${params.toString()}`, { cache: "no-store" });
  }
  if (scope === "tag") {
    return getTags(term);
  }
  const params = new URLSearchParams({
    query: term,
    limit: "6",
    suggestions_only: "true",
  });
  return request(`/api/search?${params.toString()}`, { cache: "no-store" });
}

export function searchUsers(query) {
  const params = new URLSearchParams();
  if (query) params.set("query", query);
  return request(`/api/users/search?${params.toString()}`);
}

export function getAuthorBooks(authorId) {
  return request(`/api/users/${authorId}/stories`);
}

export function getUserProfile(userId) {
  return request(`/api/users/${userId}`);
}

export function getUserReadingLists(userId) {
  return request(`/api/users/${userId}/reading-lists`);
}

export function getUserReviews(userId) {
  return request(`/api/users/${userId}/reviews`);
}

export function getTags(query = "") {
  const suffix = query ? `?q=${encodeURIComponent(query)}` : "";
  return request(`/api/tags${suffix}`, { cache: "no-store" }).catch(() => ({ items: [] }));
}

export function getWriterTagSuggestions(query) {
  const params = new URLSearchParams({ q: query });
  return request(`/api/write/tag-options?${params.toString()}`, { cache: "no-store" });
}

export function getGenres() {
  return request("/api/genres", { cache: "no-store" });
}

export function getGenreStoryCounts() {
  return request("/api/genres/counts", { cache: "no-store" });
}

export function getPublicGenreCovers() {
  return request("/api/public/genre-covers", { cache: "no-store" });
}

export function getLibraryHero() {
  return request("/api/library-hero", { cache: "no-store" });
}

export function getGenreBooks(genre) {
  return request(`/api/genres/${encodeURIComponent(genre)}/books`, { cache: "no-store" });
}

export function getTagsForHub() {
  return request("/api/tags", { cache: "no-store" });
}

export async function getWriteStory(storyId) {
  const story = await request(`/api/write/stories/${storyId}`);
  let chapters = [];
  let chaptersError = null;
  try {
    const chRes = await request(`/api/write/stories/${storyId}/chapters`);
    chapters = chRes?.items || chRes?.chapters || (Array.isArray(chRes) ? chRes : []);
  } catch (error) {
    chaptersError = error;
  }
  return {
    ...(story && typeof story === "object" ? story : {}),
    story: story,
    chapters: Array.isArray(chapters) ? chapters : [],
    chaptersError,
  };
}

export function getStoryChapters(storyId) {
  return request(`/api/write/stories/${storyId}/chapters`);
}

export function createStory(payload = {}) {
  // Backend StoryCreateRequest requires: title, author, description, genre
  const body = {
    title: (payload.title || "Untitled Story").trim() || "Untitled Story",
    author: (payload.author || payload.display_name || "Author").trim() || "Author",
    description: payload.description != null ? String(payload.description) : "",
    genre: payload.genre != null ? String(payload.genre).trim() : "",
    cover_path: payload.cover_path || "",
    tags: Array.isArray(payload.tags) ? payload.tags : [],
    content_warnings: payload.content_warnings || "",
    status_text: payload.status_text || "Draft",
    language: payload.language || "English",
    audience: payload.audience || "All Ages",
  };
  return request("/api/write/stories", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function updateStory(storyId, payload) {
  return request(`/api/write/stories/${storyId}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function deleteStory(storyId) {
  return request(`/api/write/stories/${storyId}`, { method: "DELETE" });
}

export function createChapter(storyId, payload = {}) {
  const body = {
    title: (payload.title || "Chapter 1").trim() || "Chapter 1",
    content: payload.content != null ? String(payload.content) : "",
    chapter_number: payload.chapter_number != null ? payload.chapter_number : null,
    notes: payload.notes || "",
    submission_status: payload.submission_status || payload.status_text || "draft",
    scheduled_for: payload.scheduled_for ?? null,
    story_id: payload.story_id != null ? Number(payload.story_id) : Number(storyId),
  };
  return request(`/api/write/stories/${storyId}/chapters`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function updateChapter(chapterId, payload) {
  return request(`/api/write/chapters/${chapterId}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function deleteChapter(chapterId) {
  return request(`/api/write/chapters/${chapterId}`, { method: "DELETE" });
}

export function getStoryChapterRevisions(chapterId) {
  return request(`/api/write/chapters/${chapterId}/revisions`);
}

export function restoreStoryChapterRevision(chapterId, revisionId) {
  return request(`/api/write/chapters/${chapterId}/revisions/${revisionId}/restore`, {
    method: "POST",
    body: "{}",
  });
}

export function reorderStoryChapters(storyId, chapterIds) {
  return request(`/api/write/stories/${storyId}/chapters/reorder`, {
    method: "POST",
    body: JSON.stringify({ chapter_ids: chapterIds }),
  });
}

export function submitAllChapters(storyId, payload = {}) {
  return request(`/api/write/stories/${storyId}/chapters/submit-all`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function friendlyAuthError(error) {
  const message = String(error?.message || error || "");
  const lower = message.toLowerCase();
  if (lower.includes("banned")) return "This account is banned. Contact support if you believe this is a mistake.";
  if (lower.includes("suspended")) return "This account is temporarily suspended. Try again later or contact support.";
  if (lower.includes("deleted")) return "This account has been deleted by an administrator.";
  if (lower.includes("session revoked")) return "Your session was ended (security). Please sign in again.";
  if (lower.includes("not verified") || lower.includes("email not verified")) {
    return "Your email is not verified yet. Enter the verification code we emailed you, then sign in.";
  }
  if (error?.status === 401 || /invalid (email|username) or password/i.test(message)) {
    return "Invalid username/email or password. If you only used Google before, use Continue with Google.";
  }
  return message;
}

async function finishWebCookieSession(result, rememberMe = true) {
  if (result?.cookie_session) return result;
  const token = result?.access_token || result?.token;
  if (!token) throw new Error("The server did not return a session token.");
  const session = await request("/api/auth/web/session", {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "X-Remember-Me": rememberMe ? "true" : "false",
    },
    body: "{}",
  });
  return { ...result, ...session, cookie_session: true };
}

/**
 * Username or email + password, matching the mobile app's login path.
 * Uses /api/auth/login first (blocks unverified, banned, suspended, and
 * restores a deactivated/deletion-pending account) and falls back to the
 * legacy email endpoint, then converts the bearer session to the website's
 * secure httpOnly cookie session.
 */
export async function loginAccount({ identifier, password, rememberMe = true, turnstileToken = "" }) {
  const ident = String(identifier || "").trim();
  if (!ident) throw new Error("Enter username or email.");
  if (!password) throw new Error("Enter your password.");
  let result;
  try {
    result = await request("/api/auth/login", {
      method: "POST",
      headers: { "X-Auth-Mode": "cookie" },
      body: JSON.stringify({
        email: ident,
        username: ident,
        password,
        remember_me: Boolean(rememberMe),
        turnstile_token: turnstileToken,
      }),
    });
  } catch (error) {
    const message = String(error?.message || error).toLowerCase();
    const canFallback = error?.status === 404 || message.includes("404") || message.includes("timeout") || message.includes("timed out");
    if (!canFallback) throw error;
    result = await request("/api/auth/email", {
      method: "POST",
      headers: { "X-Auth-Mode": "cookie" },
      body: JSON.stringify({
        email: ident,
        password,
        mode: "login",
        username: ident,
        remember_me: Boolean(rememberMe),
        turnstile_token: turnstileToken,
      }),
    });
  }
  return finishWebCookieSession(result, rememberMe);
}

export function linkEmailPassword({ email, username, password }) {
  return request("/api/me/link-email", {
    method: "POST",
    body: JSON.stringify({ email, username, password }),
  });
}

export function emailAuth({
  email,
  display_name = "",
  password = "",
  username = "",
  mode = "login",
  remember_me = true,
  turnstile_token = "",
}) {
  return request("/api/auth/email", {
    method: "POST",
    headers: { "X-Auth-Mode": "cookie" },
    body: JSON.stringify({
      email,
      display_name: display_name || username || email.split("@")[0],
      password: password || undefined,
      mode,
      username: username || undefined,
      remember_me: Boolean(remember_me),
      turnstile_token: turnstile_token || undefined,
    }),
  });
}

export function getLoginCaptchaConfig() {
  return request("/api/auth/captcha-config", { cache: "no-store" });
}

export function registerAccount(payload) {
  return request("/api/auth/register", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function verifyEmail({ email, token }) {
  return request("/api/auth/verify-email", {
    method: "POST",
    body: JSON.stringify({ email, token }),
  });
}

export function resendEmailVerification(email) {
  return request("/api/auth/resend-verification", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

export function googleAuth({ id_token, access_token }) {
  return request("/api/auth/web/google", {
    method: "POST",
    headers: { "X-Auth-Mode": "cookie" },
    body: JSON.stringify({ id_token, access_token }),
  });
}

export function followAuthor(authorId) {
  return request(`/api/authors/${authorId}/follow`, { method: "POST", body: "{}" });
}

export function unfollowAuthor(authorId) {
  return request(`/api/authors/${authorId}/follow`, { method: "DELETE" });
}

export function getAuthorFollow(authorId) {
  return request(`/api/authors/${authorId}/follow`);
}

export function setAuthorNotifications(authorId, enabled) {
  return request(`/api/authors/${authorId}/notifications`, {
    method: "PUT",
    body: JSON.stringify({ enabled }),
  });
}

export function getUserWall(userId) {
  return request(`/api/users/${userId}/wall`);
}

export function postUserWall(userId, body) {
  return request(`/api/users/${userId}/wall`, {
    method: "POST",
    body: JSON.stringify({ body }),
  });
}

export function likeWallPost(postId) {
  return request(`/api/wall/${postId}/like`, { method: "POST", body: "{}" });
}

export function commentWallPost(postId, body) {
  return request(`/api/wall/${postId}/comment`, {
    method: "POST",
    body: JSON.stringify({ body }),
  });
}

export function deleteWallPost(postId) {
  return request(`/api/wall/${postId}`, { method: "DELETE" });
}

export function getActivityFeed(userId) {
  return request(`/api/users/${userId}/activity`);
}

export function getUserActivity(userId) {
  return request(`/api/users/${userId}/activity`);
}


export function getChapterComments(bookId, chapterNumber) {
  return request(`/api/books/${bookId}/chapters/${chapterNumber}/comments`);
}

export function postChapterComment(bookId, chapterNumber, { body, paragraph_index }) {
  return request(`/api/books/${bookId}/chapters/${chapterNumber}/comments`, {
    method: "POST",
    body: JSON.stringify({ body, paragraph_index }),
  });
}

export function toggleChapterCommentLike(commentId) {
  return request(`/api/chapter-comments/${commentId}/like`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export function getBookComments(bookId) {
  return request(`/api/books/${bookId}/comments`);
}

export function postBookComment(bookId, body) {
  return request(`/api/books/${bookId}/comments`, {
    method: "POST",
    body: JSON.stringify({ body }),
  });
}

export function getChapterReactions(bookId, chapterNumber) {
  return request(`/api/books/${bookId}/chapters/${chapterNumber}/reactions`).catch(() => ({
    counts: {},
    mine: [],
  }));
}

export function toggleChapterReaction(bookId, chapterNumber, label) {
  return request(`/api/books/${bookId}/chapters/${chapterNumber}/reactions`, {
    method: "POST",
    body: JSON.stringify({ label }),
  });
}


export function getContests() {
  return request("/api/contests");
}

export function getAudiobooks() {
  return request("/api/audiobooks");
}

export function adminListContests() {
  return request("/api/admin/contests");
}

export function adminCreateContest(payload) {
  return request("/api/admin/contests", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function adminDeleteContest(id) {
  return request(`/api/admin/contests/${id}`, { method: "DELETE" });
}

export function getPublicReadingLists() {
  return request("/api/public/reading-lists").catch(() => ({ items: [] }));
}

export function toggleReadingListFollow(listId) {
  return request(`/api/reading-lists/${listId}/follow`, {
    method: "POST",
    body: "{}",
  });
}

export function getReadingListFollow(listId) {
  return request(`/api/reading-lists/${listId}/follow`);
}

export function reportBook(bookId, reason) {
  return request(`/api/books/${bookId}/report`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}

export async function uploadWriteImage(file) {
  const storedToken = getToken();
  const token = storedToken === COOKIE_SESSION_MARKER ? "" : storedToken;
  const form = new FormData();
  form.append(
    "file",
    file.type === "image/webp" && file.size <= 2 * 1024 * 1024 ? file : await optimizeCoverFile(file),
  );
  const headers = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (csrfToken) headers["X-CSRF-Token"] = csrfToken;
  const res = await fetch(`${API_BASE_URL}/api/write/upload-image`, {
    method: "POST",
    credentials: "include",
    headers,
    body: form,
  });
  if (!res.ok) {
    let msg = `Upload failed (${res.status})`;
    try {
      const j = await res.json();
      if (typeof j.detail === "string") msg = j.detail;
      else if (j.message) msg = j.message;
      else if (j.detail) msg = JSON.stringify(j.detail);
    } catch (_) {}
    throw new Error(msg);
  }
  return res.json();
}

export async function uploadProfileImage(file) {
  const storedToken = getToken();
  const token = storedToken === COOKIE_SESSION_MARKER ? "" : storedToken;
  const form = new FormData();
  form.append("file", await optimizeCoverFile(file));
  const headers = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (csrfToken) headers["X-CSRF-Token"] = csrfToken;
  const res = await fetch(`${API_BASE_URL}/api/me/upload-image`, {
    method: "POST",
    credentials: "include",
    headers,
    body: form,
  });
  if (!res.ok) {
    let msg = `Upload failed (${res.status})`;
    try {
      const data = await res.json();
      msg = data.detail || data.message || msg;
    } catch {}
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return res.json();
}


export async function createReadingList({ name, description = "", story_count = 0, cover_path = "", sort_order = 999 }) {
  const result = await request("/api/reading-lists", {
    method: "POST",
    body: JSON.stringify({
      name: (name || "My List").trim() || "My List",
      description: String(description || "").trim(),
      story_count,
      cover_path: cover_path || "",
      sort_order,
    }),
  });
  emitLibraryEvent("novelhub:reading-lists-changed", { listId: result?.id });
  return result;
}

export async function deleteReadingList(listId) {
  const result = await request(`/api/reading-lists/${listId}`, { method: "DELETE" });
  emitLibraryEvent("novelhub:reading-lists-changed", { listId, deleted: true });
  return result;
}

export async function removeReadingListItem(listId, itemId) {
  const result = await request(`/api/reading-lists/${listId}/items/${itemId}`, { method: "DELETE" });
  emitLibraryEvent("novelhub:reading-lists-changed", { listId, itemId, removed: true });
  return result;
}

export function getReadingListDetail(listId) {
  return request(`/api/reading-lists/${listId}`);
}

export function getTagBooks(tagName, sort = "top") {
  const query = new URLSearchParams({ sort });
  return request(`/api/tags/${encodeURIComponent(tagName)}/books?${query}`).catch(() => ({ items: [] }));
}

export function getTagBooksForHub(tagName, sort = "top", { limit = 20, offset = 0 } = {}) {
  const query = new URLSearchParams({ sort, limit: String(limit), offset: String(offset) });
  return request(`/api/tags/${encodeURIComponent(tagName)}/books?${query}`, { cache: "no-store" });
}

export function getTagFollowStateWeb(tagName) {
  return request(`/api/tags/${encodeURIComponent(tagName)}/follow`);
}

export function followTagWeb(tagName) {
  return request(`/api/tags/${encodeURIComponent(tagName)}/follow`, {
    method: "POST",
    body: "{}",
  });
}

export function unfollowTagWeb(tagName) {
  return request(`/api/tags/${encodeURIComponent(tagName)}/follow`, {
    method: "DELETE",
  });
}

export function setTagNotifyWeb(tagName, notify) {
  return request(`/api/tags/${encodeURIComponent(tagName)}/notify`, {
    method: "POST",
    body: JSON.stringify({ notify }),
  });
}

/** Contact Us → backend support_requests (same as Flutter) */
export function createSupportRequest(payload) {
  return request("/api/support/requests", {
    method: "POST",
    body: JSON.stringify({
      email: payload.email,
      first_name: payload.first_name || payload.name || "Reader",
      issue: payload.issue || "general",
      subject: payload.subject || "Website contact",
      description: payload.description || payload.message || "",
      device_type: payload.device_type || "web",
      attachment_path: payload.attachment_path || "",
    }),
  });
}

export function getMySupportRequests() {
  return request("/api/support/requests");
}

export function getChatMessages() {
  return request("/api/chat/messages");
}

export function sendChatMessage(message) {
  return request("/api/chat/messages", {
    method: "POST",
    body: JSON.stringify({ message }),
  });
}
