"""Explicit staged recommendation pipeline ("discovery theory" layer).

``reco_engine`` already computes a ranking; this module names the stages and
sources of the product's discovery model so the backend can prove which stage a
reader is in and which recommendation source produced each story.

The staged model implemented here
---------------------------------
1. **First visit / regional discovery** - IP country, a language policy and the
   globally popular English catalogue seed the page. (``first_visit``)
2. **Behaviour tracking** - searches, story views, reading duration, chapters,
   library saves, likes and completions are collected even before the feed can
   personalise. (``behaviour``)
3. **Basic personalisation** - the reader's genre, hashtag and language
   affinities reorder the shelves. (``basic``)
4. **Machine learning** - once enough readers and interactions exist the
   LightFM model (internal service and the nightly in-database job) is trained
   and its scores lead the ranking. (``machine_learning``)
5. **Advanced recommendations** - similar readers, similar stories and the
   learned click model refine the homepage. (``advanced``)

Multiple recommendation sources
-------------------------------
``lightfm``, ``country_trending``, ``similar_stories``, ``similar_readers``,
``popular``, ``search``, ``genre``, ``hashtags``, ``regional_language``,
``fresh`` and ``behaviour`` are collected into one candidate pool. :class:`CandidatePool`
deduplicates stories (a story suggested by several sources is stored once, with
every source score kept) and fuses the weighted source scores into the page
ranking.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable

STAGE_ORDER = (
    "first_visit",
    "behaviour",
    "basic",
    "machine_learning",
    "advanced",
)

STAGE_LABELS = {
    "first_visit": "First visit - regional discovery",
    "behaviour": "Behaviour tracking",
    "basic": "Basic personalisation",
    "machine_learning": "Machine learning (LightFM)",
    "advanced": "Advanced recommendations",
}

STAGE_DESCRIPTIONS = {
    "first_visit": (
        "IP country, the reader's language and globally popular English "
        "stories seed the homepage before any behaviour exists."
    ),
    "behaviour": (
        "Searches, story views, reading duration, chapters, library saves, "
        "likes and completions are being collected; the feed is still "
        "popularity-led."
    ),
    "basic": (
        "The homepage is reordered using the reader's genre, hashtag, search "
        "and language affinities."
    ),
    "machine_learning": (
        "Enough interactions exist, so LightFM collaborative scores lead the "
        "ranking and the rules only break ties."
    ),
    "advanced": (
        "LightFM scores plus similar readers, similar stories and the learned "
        "click model produce a unique homepage for each reader."
    ),
}

# Thresholds are intentionally small: the product should move a reader from
# "first visit" as soon as they show a real signal, and only claim the ML stage
# when a model actually exists for that reader.
THRESHOLDS = {
    # Meaningful interactions before the reader is out of the first-visit stage.
    "behaviour_events": 1,
    # Genre/tag/language/search signals before basic personalisation.
    "basic_signals": 1,
    # A reader must be present in the trained model for the ML stage.
    "model_user_scores": 1,
    # Advanced needs at least one collaborative neighbour in each direction.
    "similar_readers": 1,
    "similar_stories": 1,
}

# Share of the collaborative component that comes from similar-reader
# recommendations in the advanced stage. The rest keeps the reader's own
# LightFM / behaviour score.
SIMILAR_READER_SHARE = 0.25

# Where each engine component contributes in the candidate pool.
COMPONENT_SOURCES = {
    "regional": "country_trending",
    "language": "regional_language",
    "search": "search",
    "engagement": "popular",
    "freshness": "fresh",
    "genre": "genre",
    "similar": "similar_stories",
    "content": "content_similarity",
    "session": "session_cooccurrence",
}

SOURCE_DEFINITIONS: list[dict[str, Any]] = [
    {
        "key": "lightfm",
        "label": "LightFM collaborative model",
        "stage": "machine_learning",
        "theory": (
            "Latent user/item embeddings from reading behaviour, weighted "
            "with positive review ratings."
        ),
    },
    {
        "key": "country_trending",
        "label": "Country trending",
        "stage": "first_visit",
        "theory": "Stories gaining engagement from readers in the visitor's IP country.",
    },
    {
        "key": "regional_language",
        "label": "Regional language",
        "stage": "first_visit",
        "theory": "The country language distribution plus the reader's own language mix.",
    },
    {
        "key": "similar_stories",
        "label": "Similar stories",
        "stage": "advanced",
        "theory": "Item-embedding neighbours of the story the reader last opened.",
    },
    {
        "key": "content_similarity",
        "label": "TF-IDF content similarity",
        "stage": "basic",
        "theory": "Cosine similarity across book title, author, description, genres and tags.",
    },
    {
        "key": "session_cooccurrence",
        "label": "Session co-reading rules",
        "stage": "behaviour",
        "theory": "Apriori-style support, confidence and lift from books read in the same reader-day session.",
    },
    {
        "key": "similar_readers",
        "label": "Similar readers",
        "stage": "advanced",
        "theory": "Stories enjoyed by readers with overlapping reading histories.",
    },
    {
        "key": "popular",
        "label": "Popular stories",
        "stage": "first_visit",
        "theory": "Recent global engagement velocity, time-decayed for older titles.",
    },
    {
        "key": "search",
        "label": "Search queries",
        "stage": "behaviour",
        "theory": "Recent title/tag searches and the genres, hashtags and languages they resolve to.",
    },
    {
        "key": "genre",
        "label": "Genres",
        "stage": "basic",
        "theory": "Saved and observed genre affinity.",
    },
    {
        "key": "hashtags",
        "label": "Hashtags",
        "stage": "basic",
        "theory": "Followed and read hashtags (story tags) that match a story.",
    },
    {
        "key": "fresh",
        "label": "Fresh releases",
        "stage": "behaviour",
        "theory": "Newly published or recently updated stories.",
    },
    {
        "key": "behaviour",
        "label": "Reading behaviour",
        "stage": "basic",
        "theory": "Reading time, chapters read, library, likes and completions.",
    },
]

SOURCE_LABELS = {item["key"]: item["label"] for item in SOURCE_DEFINITIONS}


def source_catalogue() -> list[dict[str, Any]]:
    """Public description of every recommendation source (for /pipeline)."""
    return [dict(item) for item in SOURCE_DEFINITIONS]


def _count(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def detect_stage(
    *,
    uid: int = 0,
    visitor_id: str = "",
    has_behavior: bool = False,
    genre_signals: int = 0,
    language_signals: int = 0,
    searches: int = 0,
    hashtags: int = 0,
    stats: dict[str, Any] | None = None,
    model: dict[str, Any] | None = None,
) -> str:
    """Return the discovery stage for one reader.

    ``stats`` contains the behaviour counters (events, books, chapters,
    completions, library, likes) and ``model`` the trained-model state
    (``ready``, ``user_ready``, ``similar_readers``, ``similar_stories``).
    """
    stats = stats or {}
    model = model or {}
    behaviour_signals = (
        _count(stats.get("events"))
        + _count(stats.get("library"))
        + _count(stats.get("likes"))
        + _count(stats.get("completions"))
    )
    if not uid and not visitor_id:
        return "first_visit"
    if not has_behavior and behaviour_signals < THRESHOLDS["behaviour_events"]:
        return "first_visit"
    affinity_signals = (
        _count(genre_signals)
        + _count(language_signals)
        + _count(searches)
        + _count(hashtags)
    )
    if affinity_signals < THRESHOLDS["basic_signals"] and behaviour_signals == 0:
        return "first_visit"
    if affinity_signals < THRESHOLDS["basic_signals"]:
        return "behaviour"
    if model.get("ready") and model.get("user_ready"):
        if (
            _count(model.get("similar_readers")) >= THRESHOLDS["similar_readers"]
            and _count(model.get("similar_stories")) >= THRESHOLDS["similar_stories"]
        ):
            return "advanced"
        return "machine_learning"
    return "basic"


def stage_payload(stage: str, **signals: Any) -> dict[str, Any]:
    """Serialisable stage block for API responses."""
    key = stage if stage in STAGE_LABELS else "first_visit"
    return {
        "key": key,
        "label": STAGE_LABELS[key],
        "description": STAGE_DESCRIPTIONS[key],
        "order": STAGE_ORDER.index(key) + 1,
        "signals": signals,
    }


def next_stage(stage: str) -> str:
    try:
        index = STAGE_ORDER.index(stage)
    except ValueError:
        return STAGE_ORDER[0]
    return STAGE_ORDER[min(index + 1, len(STAGE_ORDER) - 1)]


class CandidatePool:
    """One deduplicated pool fed by every recommendation source.

    ``add`` stores the weighted contribution of a source for a story. When the
    same story arrives from several sources (for example LightFM *and* country
    trending) the story is stored once, the strongest score per source is kept,
    and every source is retained for explanation. ``fuse`` sums the source
    contributions into the final ranking score, so the page never contains the
    same story twice.
    """

    def __init__(self) -> None:
        self._scores: dict[int, dict[str, float]] = defaultdict(dict)
        self._notes: dict[int, dict[str, float]] = defaultdict(dict)
        self._weights: dict[str, float] = {}
        self._adds = 0
        self._duplicates = 0

    def add(
        self,
        book_id: int,
        source: str,
        score: float,
        weight: float,
    ) -> None:
        try:
            bid = int(book_id)
            value = max(0.0, float(score)) * max(0.0, float(weight))
        except (TypeError, ValueError):
            return
        if bid <= 0 or value <= 0:
            return
        self._adds += 1
        bucket = self._scores[bid]
        if bucket:
            # The story already entered the pool from another source; it is
            # stored once and counted as a merged duplicate.
            self._duplicates += 1
        bucket[source] = max(bucket.get(source, 0.0), value)
        self._weights[source] = max(self._weights.get(source, 0.0), float(weight))

    def note(self, book_id: int, source: str, score: float) -> None:
        """Record a source for explanation without changing the ranking."""
        try:
            bid = int(book_id)
            value = max(0.0, float(score))
        except (TypeError, ValueError):
            return
        if bid <= 0 or value <= 0:
            return
        bucket = self._notes[bid]
        bucket[source] = max(bucket.get(source, 0.0), value)

    def fuse(self) -> tuple[dict[int, float], dict[int, dict[str, float]], dict[str, Any]]:
        fused: dict[int, float] = {}
        provenance: dict[int, dict[str, float]] = {}
        by_source: dict[str, int] = defaultdict(int)
        for bid, bucket in self._scores.items():
            fused[bid] = sum(bucket.values())
            merged = dict(bucket)
            for source, value in self._notes.get(bid, {}).items():
                merged[source] = max(merged.get(source, 0.0), value)
            provenance[bid] = merged
            for source in merged:
                by_source[source] += 1
        return fused, provenance, {
            "candidates": len(self._scores),
            "source_assignments": self._adds,
            "duplicates_merged": self._duplicates,
            "by_source": dict(sorted(by_source.items())),
        }

    def explain(self, provenance: dict[str, float], limit: int = 4) -> list[str]:
        ranked = sorted(
            provenance.items(),
            key=lambda pair: pair[1],
            reverse=True,
        )
        return [source for source, _value in ranked[:limit]]


def top_sources(scores: dict[str, float], limit: int = 4) -> list[str]:
    """Order source names by contribution for a single story."""
    return [
        source
        for source, _score in sorted(
            (scores or {}).items(), key=lambda pair: pair[1], reverse=True
        )[:limit]
    ]


def summarise_sources(
    provenance: Iterable[dict[str, float]],
) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for scores in provenance:
        for source in scores or {}:
            counts[source] += 1
    return dict(sorted(counts.items()))
