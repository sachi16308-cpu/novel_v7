import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { getGenres, getGenreStoryCounts, getPublicGenreCovers, resolveAssetUrl } from "../api";
import { usePageMeta } from "../components/PageMeta";
import { canonicalGenre } from "../utils/genre";
import "./GenresPage.css";

const FALLBACK_GENRES = [
  "Romance", "Fantasy", "Thriller", "Mystery", "Sci-Fi", "Young Adult",
  "Horror", "LGBTQ+", "Werewolves", "Adventure", "Drama", "Humor",
  "Poetry", "Short Stories",
];

const GENRE_BLURBS = {
  romance: "Love, longing and the moments that change everything.",
  fantasy: "Magic, myth and worlds just beyond the map.",
  thriller: "Secrets, suspense and one last twist.",
  mystery: "Clues, questions and answers nobody expects.",
  drama: "People, choices and the turning points between them.",
  "sci-fi": "Future worlds, strange technology and the people living with it.",
  horror: "Stories that linger in the dark long after the last page.",
  adventure: "Journeys, danger and the courage to keep going.",
  "lgbtq+": "Love, identity and lives told with honesty and heart.",
  poetry: "Verses that turn a feeling into something you can hold.",
  "short stories": "Quick reads with a complete story and room to think.",
  "young adult": "Coming-of-age stories full of firsts and big feelings.",
  werewolves: "Moonlit packs, instincts and impossible bonds.",
  humor: "Stories made to make you laugh out loud.",
};

function genreKey(name) {
  return String(name || "").trim().toLocaleLowerCase();
}

function coverGradient(name) {
  let hash = 0;
  for (const char of String(name || "genre")) hash = (hash * 31 + char.charCodeAt(0)) % 360;
  return `linear-gradient(155deg, hsl(${hash} 42% 32%), hsl(${(hash + 46) % 360} 48% 16%))`;
}

function StoryCount({ count }) {
  if (!Number.isFinite(count)) return null;
  return (
    <span className="genres-count">
      {count.toLocaleString()} {count === 1 ? "story" : "stories"}
    </span>
  );
}

export default function GenresPage() {
  usePageMeta({
    title: "Browse Genres | Wingsaga",
    description: "Explore every genre on Wingsaga — romance, fantasy, thriller, mystery, sci-fi and more. Find your next read.",
    canonicalPath: "/genres",
  });

  const [genres, setGenres] = useState([]);
  const [counts, setCounts] = useState({});
  const [covers, setCovers] = useState({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [failedCovers, setFailedCovers] = useState(() => new Set());

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");

    Promise.all([
      getGenres().catch(() => ({ items: [] })),
      getGenreStoryCounts().catch(() => ({ items: [] })),
      getPublicGenreCovers().catch(() => ({ items: [] })),
    ]).then(([genreResponse, countResponse, coverResponse]) => {
      if (!active) return;
      const names = Array.isArray(genreResponse?.items) ? genreResponse.items : [];
      const countItems = Array.isArray(countResponse?.items) ? countResponse.items : [];
      const coverItems = Array.isArray(coverResponse?.items) ? coverResponse.items : [];

      const countMap = {};
      for (const item of countItems) {
        const key = genreKey(item?.name);
        if (key) countMap[key] = Number(item.story_count) || 0;
      }
      const coverMap = {};
      for (const item of coverItems) {
        const key = genreKey(item?.name);
        if (key && item?.image_path) coverMap[key] = resolveAssetUrl(item.image_path);
      }

      const seen = new Set();
      const merged = [];
      for (const raw of [...names, ...FALLBACK_GENRES]) {
        const name = canonicalGenre(raw);
        const key = genreKey(name);
        if (!key || key === "stories" || seen.has(key)) continue;
        seen.add(key);
        merged.push({ name, key, count: countMap[key] });
      }
      merged.sort((a, b) => (b.count ?? -1) - (a.count ?? -1) || a.name.localeCompare(b.name));

      setGenres(merged);
      setCounts(countMap);
      setCovers(coverMap);
      if (!names.length && !countItems.length) {
        setError("Genres could not be loaded right now. Showing the standard collection instead.");
      }
    }).finally(() => {
      if (active) setLoading(false);
    });

    return () => { active = false; };
  }, []);

  const totalStories = useMemo(
    () => Object.values(counts).reduce((sum, value) => sum + (Number(value) || 0), 0),
    [counts],
  );

  return (
    <main className="genres-page">
      <section className="genres-hero">
        <div className="genres-hero-inner">
          <span className="genres-kicker">BROWSE THE LIBRARY</span>
          <h1>Find your genre</h1>
          <p>
            Every kind of story lives here — pick a shelf and follow it somewhere new.
            {totalStories > 0 ? ` Explore ${totalStories.toLocaleString()} of them across ${genres.length} genres.` : ""}
          </p>
          <div className="genres-hero-actions">
            <Link className="genres-hero-cta" to="/">Browse the home feed</Link>
            <Link className="genres-hero-link" to="/write">Publish your story</Link>
          </div>
        </div>
      </section>

      <div className="genres-wrap">
        {error ? <p className="genres-notice" role="status">{error}</p> : null}

        {loading ? (
          <div className="genres-grid" aria-label="Loading genres">
            {Array.from({ length: 10 }, (_, index) => (
              <div className="genres-card genres-card--skeleton" key={index} aria-hidden="true">
                <span className="genres-cover" />
                <span className="genres-skeleton-line" />
                <span className="genres-skeleton-line genres-skeleton-line--short" />
              </div>
            ))}
          </div>
        ) : (
          <div className="genres-grid">
            {genres.map((genre) => {
              const showCover = covers[genre.key] && !failedCovers.has(genre.key);
              return (
                <Link
                  key={genre.key}
                  className="genres-card"
                  to={`/genres/${encodeURIComponent(genre.name)}`}
                  aria-label={`${genre.name}${Number.isFinite(genre.count) ? ` — ${genre.count} stories` : ""}`}
                >
                  <span
                    className="genres-cover"
                    style={{ background: coverGradient(genre.key) }}
                    aria-hidden="true"
                  >
                    {showCover ? (
                      <img
                        src={covers[genre.key]}
                        alt=""
                        loading="lazy"
                        decoding="async"
                        onError={() => setFailedCovers((current) => new Set(current).add(genre.key))}
                      />
                    ) : null}
                  </span>
                  <span className="genres-copy">
                    <span className="genres-name">{genre.name}</span>
                    <span className="genres-blurb">
                      {GENRE_BLURBS[genre.key] || `Stories filled with ${genre.name.toLocaleLowerCase()}.`}
                    </span>
                    <StoryCount count={genre.count} />
                  </span>
                </Link>
              );
            })}
          </div>
        )}
      </div>
    </main>
  );
}
