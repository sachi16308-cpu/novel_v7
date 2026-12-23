import { Link } from "react-router-dom";
import ArrowCarousel from "./ArrowCarousel";
import BookCard from "./BookCard";
import StoryCardPack from "./StoryCardPack";
import useMediaQuery from "../utils/useMediaQuery";

/** Responsive story grid with an optional horizontal carousel. */
export default function TrendingGrid({ title = "Trending Stories", subtitle = "", books = [], seeAllTo = "/", carousel = false, fourPack = false, ranked = false, onRefresh, refreshing = false, deferUntilVisible = false }) {
  // Phones use single story cards for four-pack rows (Recommended For You,
  // New Releases) to match the other shelves. Tablets and desktop keep packs.
  const isMobile = useMediaQuery("(max-width: 767px)");
  if (!books.length && !onRefresh) return null;
  const recommended = /recommended for you/i.test(title);
  const newRelease = /new releases?/i.test(title);
  const fourPackCards = carousel && fourPack && !isMobile;
  const inkittCards = carousel && (isMobile || (!newRelease && !fourPackCards));
  // The attachment's New Releases appearance: a five-cover mosaic pack (one
  // large cover plus four small ones) inside a horizontal slider.
  const fourPacks = fourPackCards
    ? Array.from({ length: Math.floor(books.length / 5) }, (_, index) => books.slice(index * 5, index * 5 + 5))
    : [];

  return (
    <section className={`trending-section full-bleed${carousel ? " trending-section--carousel" : ""}${recommended ? " trending-section--recommended" : ""}${newRelease ? " trending-section--new-release" : ""}${inkittCards ? " trending-section--inkitt-cards" : ""}${fourPackCards ? " trending-section--four-pack" : ""}${ranked ? " trending-section--ranked" : ""}`}>
      <div className="full-bleed-inner">
        <div className="trending-header">
          <div className="trending-heading-copy"><h2 className="trending-title">{title}</h2>{subtitle ? <p className="trending-subtitle">{subtitle}</p> : null}</div>
          <div className="trending-header-actions">
            {onRefresh ? <button type="button" className="trending-refresh" onClick={onRefresh} disabled={refreshing} aria-busy={refreshing}><span aria-hidden="true">↻</span>{refreshing ? "Refreshing…" : "Refresh"}</button> : null}
            {seeAllTo ? <Link to={seeAllTo} className="trending-see-all">See all</Link> : null}
          </div>
        </div>
        {books.length ? (
          fourPacks.length ? (
            <div className={fourPackCards && newRelease ? "discover-story-rail--bento" : undefined}>
            <ArrowCarousel
              className={recommended ? "recommended-bento-track" : "discover-story-track discover-story-track--bento"}
              itemClassName={recommended ? "recommended-bento-item" : "discover-story-item--bento"}
              label={`${title} story packs`}
              previousLabel={`Previous ${title} story packs`}
              nextLabel={`Next ${title} story packs`}
              edgeGlow
              deferUntilVisible={deferUntilVisible}
              deferHeight={340}
            >
              {fourPacks.map((pack, index) => (
                <StoryCardPack
                  key={pack[0]?.id || `${title}-${index}`}
                  books={pack}
                  layout="bento"
                  label={`${title} group ${index + 1}`}
                />
              ))}
            </ArrowCarousel>
            </div>
          ) : carousel ? (
            <ArrowCarousel
              className={`trending-grid trending-grid--carousel${ranked ? " trending-grid--ranked" : ""}`}
              itemClassName={`trending-cell home-story-card-slot${inkittCards ? " home-story-card-slot--inkitt" : ""}`}
              label={title}
              edgeGlow={!inkittCards && !fourPackCards}
              stepByItem={inkittCards || fourPackCards}
              carouselClassName={fourPackCards ? "arrow-carousel--four-pack" : inkittCards ? "arrow-carousel--inkitt-stories" : ""}
              deferUntilVisible={deferUntilVisible}
            >
              {books.map((book) => <BookCard key={book.id} book={book} variant="shelf" inkittStyle={inkittCards} />)}
            </ArrowCarousel>
          ) : (
            <div className="trending-grid">
              {books.map((book) => (
                <div key={book.id} className="trending-cell home-story-card-slot">
                  <BookCard book={book} variant="shelf" />
                </div>
              ))}
            </div>
          )
        ) : <p className="trending-empty">No stories to show yet. Refresh to check again.</p>}
      </div>
    </section>
  );
}
