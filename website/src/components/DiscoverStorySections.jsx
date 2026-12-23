import { Fragment } from "react";
import ArrowCarousel from "./ArrowCarousel";
import BookCard from "./BookCard";
import StoryCardPack from "./StoryCardPack";
import useMediaQuery from "../utils/useMediaQuery";

function renderableBooks(section) {
  const seen = new Set();
  const books = Array.isArray(section?.books)
    ? section.books
    : Array.isArray(section?.items)
      ? section.items
      : [];
  return books.filter((book) => {
    const id = String(book?.id ?? "");
    const title = String(book?.title || "").trim();
    if (!id || id === "0" || !title || seen.has(id)) return false;
    seen.add(id);
    return true;
  });
}

export default function DiscoverStorySections({
  recommendationSections = [],
  excludeKeys = [],
  onSectionClick,
  interleaveAfterKey = "",
  interleave = null,
}) {
  // On phones, four-pack (bento) rows such as Recommended For You and New
  // Releases switch to the same single-cover story card rail as other rows.
  const isMobile = useMediaQuery("(max-width: 767px)");
  const excluded = new Set(
    excludeKeys.map((key) => String(key || "").trim().toLowerCase()),
  );
  const sections = (Array.isArray(recommendationSections) ? recommendationSections : [])
    .filter((section) => section?.key && !excluded.has(String(section.key).toLowerCase()))
    .map((section) => ({
      key: String(section.key),
      title: String(section.title || section.key),
      // Backend marks Recommended For You and New Releases as four-pack rows;
      // every other rail uses Inkitt-style single covers.
      four_pack: Boolean(section.four_pack),
      books: renderableBooks(section),
    }))
    .filter((section) => section.books.length > 0);

  if (!sections.length) return null;

  const interleaveTarget = String(interleaveAfterKey || "").toLowerCase();
  let interleaved = !interleave || !interleaveTarget;

  return (
    <div className="discover-story-sections" aria-label="Home story collections">
      {sections.map((section) => {
        const showInterleaveHere = !interleaved && String(section.key).toLowerCase() === interleaveTarget;
        if (showInterleaveHere) interleaved = true;
        const bentoPack = section.four_pack === true && !isMobile;
        const items = bentoPack
          ? Array.from(
            { length: Math.ceil(section.books.length / 5) },
            (_, packIndex) => section.books.slice(packIndex * 5, packIndex * 5 + 5),
          )
          : section.books;
        return (
          <Fragment key={section.key}>
            <section
              className={`discover-story-rail discover-story-rail--${bentoPack ? "bento" : "single-cards"}`}
              aria-label={section.title}
              data-recommendation-section-key={section.key}
              onClickCapture={(event) => onSectionClick?.(section.key, event)}
            >
              <h2>{section.title}</h2>
              <ArrowCarousel
                className={`discover-story-track${bentoPack ? " discover-story-track--bento" : ""}`}
                itemClassName={`home-story-card-slot discover-story-item${bentoPack ? " discover-story-item--bento" : " home-story-card-slot--inkitt"}`}
                label={`${section.title} stories`}
                edgeGlow={bentoPack}
                stepByItem={!bentoPack}
                carouselClassName={bentoPack ? "" : "arrow-carousel--inkitt-stories"}
                deferUntilVisible
                deferHeight={bentoPack ? 340 : 260}
              >
                {bentoPack ? items.map((pack, packIndex) => (
                  <StoryCardPack
                    key={`${pack[0]?.id || section.title}-${packIndex}`}
                    books={pack}
                    layout="bento"
                    label={`${section.title}, group ${packIndex + 1}`}
                  />
                )) : items.map((book) => (
                  <BookCard key={book.id} book={book} variant="shelf" inkittStyle />
                ))}
              </ArrowCarousel>
            </section>
            {showInterleaveHere ? interleave : null}
          </Fragment>
        );
      })}
      {!interleaved ? interleave : null}
    </div>
  );
}
