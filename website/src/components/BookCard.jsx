import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { resolveAssetUrl } from "../api";
import ResponsiveCover from "./ResponsiveCover";
import { isGuestSession } from "../utils/guest";
import { canonicalGenre } from "../utils/genre";

function slugifyTitle(value) {
  return String(value || "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 80);
}

function languageLabelOf(book) {
  if (book?.language_label) return String(book.language_label).trim();
  const raw = String(book?.language || "").trim();
  const key = raw.toLowerCase().split(/[-_]/)[0];
  if (["", "en", "eng", "en-us"].includes(key)) return "English";
  if (["si", "sinhala", "sinhalese"].includes(key)) return "Sinhala";
  if (["ta", "tamil"].includes(key)) return "Tamil";
  return raw ? raw.charAt(0).toUpperCase() + raw.slice(1) : "";
}

export default function BookCard({
  book,
  variant = "shelf",
  link = true,
  immersive = false,
  coverOverlay = null,
  cardFooter = null,
  showRating = true,
  showStatus = true,
  inkittStyle = false,
  priority = false,
}) {
  const [failedCover, setFailedCover] = useState("");
  const navigate = useNavigate();
  if (!book) return null;
  const rawCover = book.cover_path || book.coverPath || "";
  const cover = resolveAssetUrl(rawCover);
  const showCoverFallback = !cover || failedCover === cover;
  const ratingValue = Number(book.rating);
  const rating = book.rating != null && Number.isFinite(ratingValue) && ratingValue > 0 ? ratingValue.toFixed(1) : null;
  const tag = canonicalGenre(book.secondary_genre || book.genre || book.primary_genre || "");
  const languageLabel = languageLabelOf(book);
  const reads = Number(book.view_count || book.read_count || book.reads || 0);
  const rawStatus = String(book.publication_status || book.status || book.work_status || book.status_text || "");
  const statusLooksLikeTime = /^(just now|\d+\s*(seconds?|secs?|minutes?|mins?|hours?|days?|weeks?|months?|years?)(\s+ago)?)/i.test(rawStatus.trim());
  const completed = book.is_completed === true || Number(book.is_completed) === 1 || /complete|finished/i.test(rawStatus);
  const status = completed ? "Completed" : !statusLooksLikeTime && /draft|hiatus|ongoing/i.test(rawStatus) ? rawStatus : "Ongoing";
  const slug = slugifyTitle(book.title || "");
  const to = slug ? `/stories/${book.id}/${slug}` : `/stories/${book.id}`;
  const className = `book-card book-card--${variant}${inkittStyle ? " book-card--inkitt" : ""}`;
  const sizes =
    variant === "grid"
      ? "(max-width: 600px) 42vw, (max-width: 1000px) 22vw, 220px"
      : "(max-width: 600px) 38vw, 160px";

  const body = (
    <>
      <div className="book-cover-wrap">
        {!showCoverFallback ? (
          <ResponsiveCover
            src={rawCover}
            className="book-cover"
            alt=""
            loading={priority ? "eager" : "lazy"}
            decoding="async"
            sizes={sizes}
            fetchPriority={priority ? "high" : undefined}
            onError={() => setFailedCover(cover)}
          />
        ) : (
          <div className={`book-cover-fallback${inkittStyle ? " book-cover-fallback--inkitt" : ""}`} aria-hidden="true">
            {inkittStyle ? (
              <span className="book-cover-fallback-letter">{(book.title || "?")[0]}</span>
            ) : (
              <>
                <span className="book-cover-fallback-mark" aria-hidden="true">W</span>
                <strong>{book.title || "Untitled story"}</strong>
                <small>{book.author || "Wingsaga author"}</small>
              </>
            )}
          </div>
        )}
        {showRating ? (
          rating != null && !Number.isNaN(Number(rating)) ? (
            <span className="book-rating-badge" aria-label={`Rating ${rating} out of 5`}>
              <span className="rating-star" aria-hidden="true">★</span>
              <span className="rating-num">{rating}</span>
            </span>
          ) : (
            <span className="book-rating-badge book-rating-badge--new" aria-label="Not yet rated">
              <span className="rating-num">New</span>
            </span>
          )
        ) : null}
        {immersive && tag ? <span className="book-cover-genre-badge">{tag}</span> : null}
        {coverOverlay}
      </div>
      {cardFooter}
      {variant !== "mini" && (
        <div className="book-meta">
          <div className="book-title">{book.title}</div>
          <div className="book-author">by {book.author || "Unknown"}</div>
          <div className="book-card-stats">
            <span aria-label={`${reads.toLocaleString()} ${inkittStyle ? "views" : "reads"}`}>
              <svg className="book-view-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 5C7 5 2.7 8.1 1 12c1.7 3.9 6 7 11 7s9.3-3.1 11-7c-1.7-3.9-6-7-11-7Zm0 11.5A4.5 4.5 0 1 1 16.5 12 4.5 4.5 0 0 1 12 16.5Zm0-2.2A2.3 2.3 0 1 0 9.7 12 2.3 2.3 0 0 0 12 14.3Z" /></svg>
              {reads ? `${reads.toLocaleString()}${inkittStyle ? " views" : ""}` : `0${inkittStyle ? " views" : " reads"}`}
            </span>
          </div>
          <div className="book-card-badges">
            {!immersive && tag ? (
              <Link
                className="book-tag-chip"
                to={`/genres/${encodeURIComponent(tag)}`}
                onClick={(event) => event.stopPropagation()}
              >
                {tag}
              </Link>
            ) : null}
            {languageLabel ? (
              <span className="book-language-chip">{languageLabel}</span>
            ) : null}
            {showStatus ? (
              <span className={`book-status-chip ${completed ? "book-status-chip--completed" : "book-status-chip--ongoing"}`}>
                {status}
              </span>
            ) : null}
          </div>
        </div>
      )}
    </>
  );

  if (!link) {
    return <div className={className}>{body}</div>;
  }
  const goToBook = () => {
    if (isGuestSession()) {
      navigate("/login", { state: { returnTo: to, authMode: "signin" } });
      return;
    }
    navigate(to);
  };

  return (
    <article
      className={className}
      role="link"
      tabIndex={0}
      onClick={goToBook}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          goToBook();
        }
      }}
    >
      {body}
    </article>
  );
}
