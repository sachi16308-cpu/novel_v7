import { useEffect, useMemo, useState } from "react";
import { listAdminChapters } from "./api";

function asArray(value) {
  return Array.isArray(value) ? value : [];
}

function imagePath(image) {
  if (!image) return "";
  if (typeof image === "string") return image;
  return image.path || image.image_path || image.cover_path || image.url || "";
}

function statusLabel(status) {
  const value = String(status || "draft").toLowerCase();
  if (value.includes("publish")) return "Published";
  if (value.includes("ongoing")) return "Ongoing";
  if (value.includes("complete")) return "Completed";
  if (value.includes("review") || value.includes("pending")) return "In review";
  return "Draft";
}

export default function BookModal({ book, storyImages = [], onClose, onSave, onUpload, coverUrl }) {
  const [form, setForm] = useState(() => ({ ...book, chapters: [] }));
  const [existingChapters, setExistingChapters] = useState([]);
  const [loadingChapters, setLoadingChapters] = useState(Boolean(book.id));
  const [chaptersError, setChaptersError] = useState("");
  const [uploading, setUploading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const set = (key, value) => setForm((current) => ({ ...current, [key]: value }));

  useEffect(() => {
    function onEscape(event) {
      if (event.key === "Escape" && !saving) onClose();
    }
    document.addEventListener("keydown", onEscape);
    return () => document.removeEventListener("keydown", onEscape);
  }, [onClose, saving]);

  useEffect(() => {
    if (!book.id) {
      setLoadingChapters(false);
      return undefined;
    }
    let cancelled = false;
    setLoadingChapters(true);
    listAdminChapters(book.id)
      .then((result) => {
        if (!cancelled) setExistingChapters(asArray(result?.items));
      })
      .catch((loadError) => {
        if (!cancelled) setChaptersError(String(loadError?.message || loadError));
      })
      .finally(() => {
        if (!cancelled) setLoadingChapters(false);
      });
    return () => {
      cancelled = true;
    };
  }, [book.id]);

  const nextChapterNumber = useMemo(() => {
    const highest = existingChapters.reduce(
      (max, chapter) => Math.max(max, Number(chapter.chapter_number) || 0),
      0
    );
    return highest + 1;
  }, [existingChapters]);

  const newChapters = asArray(form.chapters);
  const coverPreview = form.cover_path ? coverUrl(form.cover_path) : "";
  const availableImages = useMemo(
    () => [...new Set(asArray(storyImages).map(imagePath).filter(Boolean))].slice(0, 40),
    [storyImages]
  );

  const missingForPublish = [
    !String(form.title || "").trim() ? "a title" : "",
    !String(form.description || "").trim() ? "a summary" : "",
    !String(form.genre || "").trim() ? "a genre" : "",
  ].filter(Boolean);

  function updateNewChapter(index, patch) {
    setForm((current) => {
      const chapters = [...(current.chapters || [])];
      chapters[index] = { ...chapters[index], ...patch };
      return { ...current, chapters };
    });
  }

  function addChapter() {
    setForm((current) => ({
      ...current,
      chapters: [
        ...(current.chapters || []),
        {
          title: "",
          content: "",
          chapter_number: nextChapterNumber + (current.chapters || []).length,
          submission_status: "draft",
        },
      ],
    }));
  }

  function removeNewChapter(index) {
    setForm((current) => ({
      ...current,
      chapters: (current.chapters || []).filter((_, itemIndex) => itemIndex !== index),
    }));
  }

  async function pickCover(file) {
    if (!file) return;
    setError("");
    setUploading(true);
    try {
      const path = await onUpload(file);
      if (!path) throw new Error("The upload did not return an image path.");
      set("cover_path", path);
    } catch (uploadError) {
      setError(String(uploadError?.message || uploadError));
    } finally {
      setUploading(false);
    }
  }

  async function submit() {
    if (!String(form.title || "").trim()) {
      setError("Add a story title before saving.");
      return;
    }
    if (!String(form.author || "").trim()) {
      setError("Add an author name before saving.");
      return;
    }
    setError("");
    setSaving(true);
    try {
      await onSave(
        {
          ...form,
          status_text: book.id ? form.status_text : "Draft",
          chapters: newChapters.map((chapter, index) => ({
            ...chapter,
            chapter_number: Number(chapter.chapter_number) || nextChapterNumber + index,
          })),
        },
        book.id
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="modal-backdrop" onClick={() => (saving ? null : onClose())}>
      <div className="modal studio-editor-modal" onClick={(event) => event.stopPropagation()}>
        <header className="studio-editor-head">
          <div>
            <span className="studio-eyebrow">{book.id ? `Story #${book.id}` : "New story"}</span>
            <h2>{book.id ? form.title || "Untitled story" : "Create a novel"}</h2>
            <span className={`badge ${book.id ? "badge-blue" : "badge-orange"}`}>
              {book.id ? statusLabel(form.status_text) : "Starts as a draft"}
            </span>
          </div>
          <button type="button" className="studio-modal-close" onClick={onClose} aria-label="Close editor" disabled={saving}>
            ×
          </button>
        </header>

        {error ? <div className="error-banner" role="alert">{error}</div> : null}

        <div className="studio-editor-grid">
          <section className="studio-editor-main">
            <div className="field">
              <label htmlFor="story-title">Story title *</label>
              <input
                id="story-title"
                value={form.title || ""}
                onChange={(event) => set("title", event.target.value)}
                placeholder="The name readers will see"
                required
              />
            </div>
            <div className="form-grid">
              <div className="field">
                <label htmlFor="story-author">Author *</label>
                <input
                  id="story-author"
                  value={form.author || ""}
                  onChange={(event) => set("author", event.target.value)}
                  placeholder="Author name"
                  required
                />
              </div>
              <div className="field">
                <label htmlFor="story-genre">Genre</label>
                <input
                  id="story-genre"
                  value={form.genre || ""}
                  onChange={(event) => set("genre", event.target.value)}
                  placeholder="Fantasy, Romance…"
                />
              </div>
              <div className="field">
                <label htmlFor="story-section">Home section</label>
                <select
                  id="story-section"
                  value={form.section_name || "recently_updated"}
                  onChange={(event) => set("section_name", event.target.value)}
                >
                  {["recently_updated", "recently_completed", "featured", "trending", "new_releases", "popular", "discover", "editor_picks", "weekend_binge", "romance", "fantasy", "custom"].map((section) => (
                    <option key={section} value={section}>{section.replaceAll("_", " ")}</option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor="story-rating">Rating</label>
                <input
                  id="story-rating"
                  type="number"
                  min="0"
                  max="5"
                  step="0.1"
                  value={form.rating ?? 0}
                  onChange={(event) => set("rating", Number(event.target.value))}
                />
              </div>
            </div>
            <div className="field">
              <label htmlFor="story-description">Summary</label>
              <textarea
                id="story-description"
                rows={5}
                value={form.description || ""}
                onChange={(event) => set("description", event.target.value)}
                placeholder="What is this story about?"
              />
            </div>
          </section>

          <aside className="studio-editor-side">
            <span className="studio-panel-eyebrow">Cover art</span>
            <div className="studio-cover-editor">
              {coverPreview ? (
                <img src={coverPreview} alt="Story cover preview" />
              ) : (
                <div className="studio-cover-placeholder">
                  <strong>{(form.title || "W").slice(0, 1)}</strong>
                  <span>No cover yet</span>
                </div>
              )}
            </div>
            <div className="field">
              <label htmlFor="story-cover">Cover image path</label>
              <input
                id="story-cover"
                value={form.cover_path || ""}
                onChange={(event) => set("cover_path", event.target.value)}
                placeholder="/uploads/cover.jpg"
              />
            </div>
            <label className="studio-upload">
              <input
                type="file"
                accept="image/jpeg,image/png,image/webp"
                onChange={(event) => {
                  void pickCover(event.target.files?.[0]);
                  event.target.value = "";
                }}
                disabled={uploading || saving}
              />
              {uploading ? "Uploading cover…" : "Upload cover"}
            </label>
            {availableImages.length ? (
              <label className="studio-image-pick">
                <span>Or reuse a catalog image</span>
                <select value="" onChange={(event) => event.target.value && set("cover_path", event.target.value)}>
                  <option value="">Choose an image…</option>
                  {availableImages.map((path) => (
                    <option key={path} value={path}>{path.split("/").pop()}</option>
                  ))}
                </select>
              </label>
            ) : null}
            <p className="studio-hint">
              A cover is optional for drafts. Add one before publishing the story to readers.
            </p>
          </aside>
        </div>

        <section className="studio-chapters">
          <div className="studio-chapters-head">
            <div>
              <span className="studio-panel-eyebrow">Story chapters</span>
              <h3>{existingChapters.length} saved · {newChapters.length} new</h3>
            </div>
            <button type="button" className="btn btn-sm" onClick={addChapter}>＋ Add chapter</button>
          </div>

          {chaptersError ? <div className="error-banner">{chaptersError}</div> : null}
          {loadingChapters ? <p className="meta">Loading saved chapters…</p> : null}

          {existingChapters.length ? (
            <ul className="studio-chapter-saved">
              {existingChapters.map((chapter) => (
                <li key={chapter.id}>
                  <span className="studio-chapter-number">{chapter.chapter_number}</span>
                  <div>
                    <strong>{chapter.title || `Chapter ${chapter.chapter_number}`}</strong>
                    <small>{String(chapter.content || "").length.toLocaleString()} characters</small>
                  </div>
                  <span className={`badge ${String(chapter.submission_status || "").includes("publish") || String(chapter.submission_status || "").includes("ongoing") ? "badge-green" : "badge-orange"}`}>
                    {statusLabel(chapter.submission_status)}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            !loadingChapters && (
              <p className="studio-hint">
                {book.id ? "This story has no chapters yet. Add the first one above." : "Add the first chapter now, or save the story and add chapters later."}
              </p>
            )
          )}

          {newChapters.map((chapter, index) => (
            <div className="studio-new-chapter" key={index}>
              <div className="studio-new-chapter-head">
                <span className="studio-chapter-number">{chapter.chapter_number}</span>
                <strong>New chapter</strong>
                <select
                  aria-label="Chapter save status"
                  value={chapter.submission_status || "draft"}
                  onChange={(event) => updateNewChapter(index, { submission_status: event.target.value })}
                >
                  <option value="draft">Save as draft</option>
                  <option value="published">Publish</option>
                </select>
                <button type="button" className="studio-remove-chapter" onClick={() => removeNewChapter(index)}>
                  Remove
                </button>
              </div>
              <div className="field">
                <label>Chapter title</label>
                <input
                  value={chapter.title || ""}
                  onChange={(event) => updateNewChapter(index, { title: event.target.value })}
                  placeholder={`Chapter ${chapter.chapter_number}`}
                />
              </div>
              <div className="field">
                <label>Chapter text</label>
                <textarea
                  rows={5}
                  value={chapter.content || ""}
                  onChange={(event) => updateNewChapter(index, { content: event.target.value })}
                  placeholder="Paste or write the chapter here…"
                />
              </div>
            </div>
          ))}

          {missingForPublish.length ? (
            <p className="studio-publish-hint">
              To publish a chapter, add {missingForPublish.join(", ").replace(/, ([^,]*)$/, " and $1")}.
            </p>
          ) : null}
        </section>

        <footer className="modal-actions studio-modal-actions">
          <button type="button" className="btn" onClick={onClose} disabled={saving}>Cancel</button>
          <button type="button" className="btn btn-primary" onClick={submit} disabled={saving || uploading}>
            {saving ? "Saving…" : uploading ? "Uploading…" : book.id ? "Save changes" : "Create story"}
          </button>
        </footer>
      </div>
    </div>
  );
}
