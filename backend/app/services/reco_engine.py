"""Country-aware and gradually personalised story ranking.

This is the read-side ranking engine used by ``GET /api/recommendations/sections``.
It combines, after normalising each component to 0..1:

* regional engagement (reads/likes from readers in the visitor's country),
* the country language distribution from ``regional_config``,
* genre/tag affinity (signed-in and anonymous visitors),
* TF-IDF/cosine content neighbours and Apriori-style same-day co-read rules,
* recent search interest,
* overall engagement and story freshness,
* optional LightFM scores from the internal recommendation service.

When the LightFM service is unavailable the engine silently falls back to the
heuristic components, so the homepage never depends on the ML service.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
import math
import random
import re
import threading
import time
import unicodedata
from typing import Any, Callable

from . import click_model
from . import model_recs
from . import reco_pipeline
from . import recommendation_store as reco_store
from . import regional_config, visitor as visitor_store
from . import reco_service
from .home_sections import HOME_SECTIONS, HERO_LIMIT
from ..content_quality import is_junk_story
from ..genre_taxonomy import canonical_genre

LANGUAGE_LABELS = {
    "english": "English", "sinhala": "Sinhala", "tamil": "Tamil", "hindi": "Hindi",
    "bengali": "Bengali", "urdu": "Urdu", "nepali": "Nepali", "japanese": "Japanese",
    "french": "French", "german": "German", "spanish": "Spanish", "arabic": "Arabic",
    "chinese": "Chinese", "malay": "Malay", "indonesian": "Indonesian",
    "filipino": "Filipino", "malayalam": "Malayalam", "telugu": "Telugu",
    "marathi": "Marathi", "gujarati": "Gujarati", "kannada": "Kannada",
    "odia": "Odia", "punjabi": "Punjabi", "bhojpuri": "Bhojpuri",
    "sindhi": "Sindhi", "magahi": "Magahi", "assamese": "Assamese",
    "kashmiri": "Kashmiri", "konkani": "Konkani", "manipuri": "Manipuri",
    "sanskrit": "Sanskrit",
    "other": "Other",
}

# New accounts start in English. Returning readers keep a 60% English share;
# the remaining 40% follows their decayed language preferences.
ENGLISH_HOME_SHARE = 0.65
TRENDING_MIN_VIEWS = 50
LANGUAGE_MIX_CAP = 1.0 - ENGLISH_HOME_SHARE
# One title search in a language is a hint; three of them are a clear signal.
LANGUAGE_SEARCH_STEPS = 3
# Weight added to a language's affinity for each recent title search in it.
LANGUAGE_SEARCH_WEIGHT = 2.0
# Search signals taper over two weeks. Repeated searches raise the persisted
# per-term count, but each term is capped so an old lifetime total cannot
# overpower recent searches in another language.
LANGUAGE_SEARCH_HALF_LIFE_DAYS = 14
LANGUAGE_SEARCH_COUNT_CAP = 5.0
# Weak language signals should nudge ranking, but a language starts receiving
# home-feed slots only after repeated searches or meaningful reading activity.
LANGUAGE_ACTIVITY_WEIGHT_THRESHOLD = 2.5
# A story in the reader's language may fill a slot in at most this many rows,
# which keeps a small catalogue visible across the page without looping. The
# cap has to be generous enough that a small catalogue can still reach
# LANGUAGE_MIX_CAP on every shelf instead of being silently diluted.
LANGUAGE_REPEAT_CAP = 18
# Fresh accounts stay on English until a non-English language signal arrives.
NEW_ACCOUNT_ENGLISH_ONLY_DAYS = 7
# Authors (and their early stories) get a small explicit discovery allocation.
NEW_WRITER_DAYS = 90
NEW_WRITER_MAX_VIEWS = 600

# Shared session transactions are identical for every reader and change slowly.
# Cache them between feed requests so the Apriori-style rule calculation does
# not reload tens of thousands of events on every homepage render.
_SESSION_TRANSACTION_CACHE: tuple[float, tuple[frozenset[int], ...]] = (0.0, ())
_SESSION_TRANSACTION_LOCK = threading.Lock()

INDIA_OTHER_LANGUAGES = frozenset({
    "tamil", "bengali", "malayalam", "telugu", "marathi", "gujarati",
    "kannada", "odia", "punjabi", "assamese", "urdu", "kashmiri",
    "konkani", "manipuri", "sanskrit", "bhojpuri", "sindhi", "magahi",
})

_COUNTRY_CODES_BY_NAME = {
    "sri lanka": "LK", "india": "IN", "bangladesh": "BD", "pakistan": "PK",
    "nepal": "NP", "japan": "JP", "united states": "US", "usa": "US",
    "united kingdom": "GB", "uk": "GB", "canada": "CA", "australia": "AU",
    "new zealand": "NZ", "germany": "DE", "france": "FR",
    "united arab emirates": "AE", "saudi arabia": "SA", "singapore": "SG",
    "malaysia": "MY", "philippines": "PH", "indonesia": "ID",
    "nigeria": "NG", "south africa": "ZA",
}


def _row_get(row: Any, key: str, default: Any = None) -> Any:
    if isinstance(row, dict):
        return row.get(key, default)
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return default


def _as_float(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _decayed_weight(weight: float, when: Any, half_life_days: int) -> float:
    """Halve a behavioural weight every ``half_life_days`` days.

    Recent behaviour decides the language mix, so a reader who moves from
    Sinhala to English (or the other way round) sees the feed follow them
    within a couple of weeks instead of keeping an old lock forever.
    """
    raw = str(when or "").strip()[:10]
    if not raw:
        return weight
    try:
        day = datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError:
        return weight
    age = max(0, (datetime.now(timezone.utc).date() - day).days)
    half_life = max(1, int(half_life_days or 1))
    return weight * (0.5 ** (age / half_life))


def _timestamp(value: Any, fallback_id: int = 0) -> float:
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value or "").strip()
        dt = None
        if text:
            for candidate in (text, text.replace(" ", "T"), text[:19].replace(" ", "T")):
                try:
                    dt = datetime.fromisoformat(candidate)
                    break
                except ValueError:
                    continue
            if dt is None:
                for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y"):
                    try:
                        dt = datetime.strptime(text[:19], fmt)
                        break
                    except ValueError:
                        continue
    if dt is None:
        return float(fallback_id)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _word_stem(word: str) -> str:
    """Crude singular stem so a search for "werewolf" finds "Werewolves"."""
    word = str(word or "").casefold()
    if len(word) > 4 and word.endswith("ves"):
        return word[:-3] + "f"
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _term_matches(term: str, haystack: str) -> bool:
    """True when a search term occurs in text, genre or tag wording.

    Besides a plain substring match this compares word stems and shared
    prefixes, so "werewolf" matches "Werewolves & Shifters", "romance"
    matches "romantic", and multi-word searches must match every word.
    """
    term = str(term or "").strip().casefold()
    haystack = str(haystack or "").casefold()
    if not term or not haystack:
        return False
    if term in haystack:
        return True
    words = [_word_stem(word) for word in re.findall(r"[a-z0-9]+", haystack)]
    if not words:
        return False
    stems = set(words)
    matched = False
    for piece in re.findall(r"[a-z0-9]+", term):
        if len(piece) < 3:
            continue
        matched = True
        stem = _word_stem(piece)
        if stem in stems:
            continue
        if len(stem) >= 5 and any(
            len(candidate) >= 5
            and (candidate.startswith(stem) or stem.startswith(candidate))
            for candidate in stems
        ):
            continue
        return False
    return matched


_TFIDF_STOP_WORDS = frozenset({
    "about", "after", "again", "against", "along", "also", "among", "because",
    "before", "being", "between", "could", "every", "from", "have", "into",
    "just", "more", "most", "other", "over", "same", "some", "such", "than",
    "that", "their", "them", "then", "there", "these", "they", "this", "those",
    "through", "under", "very", "were", "what", "when", "where", "which", "while",
    "with", "would", "your", "you", "the", "and", "for", "are", "but", "not",
    "was", "all", "any", "can", "her", "his", "one", "our", "out", "she", "too",
})


def _tfidf_cosine_scores(documents: dict[int, str], seeds: dict[int, float]) -> dict[int, float]:
    """Compute sparse TF-IDF cosine similarity from a reader's engaged books."""
    tokenized: dict[int, list[str]] = {}
    document_frequency: dict[str, int] = defaultdict(int)
    for book_id, text in documents.items():
        words: list[str] = []
        token: list[str] = []
        for character in unicodedata.normalize("NFKC", str(text or "").casefold()):
            if character.isalnum() or unicodedata.category(character).startswith("M"):
                token.append(character)
            elif token:
                word = "".join(token)
                if len(word) > 1 and word not in _TFIDF_STOP_WORDS:
                    words.append(word)
                token = []
        if token:
            word = "".join(token)
            if len(word) > 1 and word not in _TFIDF_STOP_WORDS:
                words.append(word)
        tokenized[book_id] = words
        for token in set(words):
            document_frequency[token] += 1
    count = max(1, len(tokenized))
    vectors: dict[int, dict[str, float]] = {}
    for book_id, words in tokenized.items():
        frequencies: dict[str, int] = defaultdict(int)
        for word in words:
            frequencies[word] += 1
        vector = {
            word: (1.0 + math.log(freq)) * math.log(1.0 + count / (1.0 + document_frequency[word]))
            for word, freq in frequencies.items()
        }
        norm = math.sqrt(sum(value * value for value in vector.values()))
        if norm:
            vectors[book_id] = {word: value / norm for word, value in vector.items()}
    valid_seeds = {
        book_id: max(0.0, weight)
        for book_id, weight in seeds.items()
        if book_id in vectors and weight > 0
    }
    seed_total = sum(valid_seeds.values())
    if not seed_total:
        return {}
    scores: dict[int, float] = {}
    for book_id, vector in vectors.items():
        if book_id in seeds:
            continue
        score = 0.0
        for seed_id, weight in valid_seeds.items():
            seed_vector = vectors.get(seed_id)
            if not seed_vector:
                continue
            left_vector, right_vector = vector, seed_vector
            if len(left_vector) > len(right_vector):
                left_vector, right_vector = right_vector, left_vector
            cosine = sum(value * right_vector.get(word, 0.0) for word, value in left_vector.items())
            score += max(0.0, weight) * cosine
        if score > 0:
            scores[book_id] = score / seed_total
    return scores


def _normalize(values: dict[int, float]) -> dict[int, float]:
    if not values:
        return {}
    lo = min(values.values())
    hi = max(values.values())
    if hi <= lo:
        return {key: 0.0 for key in values}
    span = hi - lo
    return {key: (value - lo) / span for key, value in values.items()}


def language_label(language: str) -> str:
    return LANGUAGE_LABELS.get(language, (language or "").title())


def search_language(search_terms: list[str]) -> str:
    """Use the newest title search that clearly identifies a language."""
    for raw_term in search_terms:
        term = str(raw_term or "").strip().casefold()
        if not term:
            continue
        if any(0x0980 <= ord(char) <= 0x09FF for char in term): return "bengali"
        if any(0x0A00 <= ord(char) <= 0x0A7F for char in term): return "punjabi"
        if any(0x0A80 <= ord(char) <= 0x0AFF for char in term): return "gujarati"
        if any(0x0B00 <= ord(char) <= 0x0B7F for char in term): return "odia"
        if any(0x0D80 <= ord(char) <= 0x0DFF for char in term): return "sinhala"
        if any(0x0B80 <= ord(char) <= 0x0BFF for char in term): return "tamil"
        if any(0x0900 <= ord(char) <= 0x097F for char in term): return "hindi"
        if any(0x3040 <= ord(char) <= 0x30FF for char in term): return "japanese"
        if any(0x4E00 <= ord(char) <= 0x9FFF for char in term): return "chinese"
        words = set(re.findall(r"[a-z]+", term))
        for language, aliases in {
            "sinhala": {"sinhala", "sinhalese"}, "tamil": {"tamil"},
            "hindi": {"hindi", "hindustani"}, "japanese": {"japanese", "japanease", "japan"},
            "english": {"english"}, "bengali": {"bengali", "bangla"},
            "urdu": {"urdu"}, "nepali": {"nepali"}, "french": {"french"},
            "german": {"german"}, "spanish": {"spanish"}, "arabic": {"arabic"},
            "chinese": {"chinese", "mandarin"}, "malay": {"malay"},
            "indonesian": {"indonesian", "bahasa"}, "filipino": {"filipino", "tagalog"},
            "malayalam": {"malayalam"}, "telugu": {"telugu"}, "marathi": {"marathi"},
            "gujarati": {"gujarati", "gujarathi"}, "kannada": {"kannada"},
            "punjabi": {"punjabi", "panjabi"},
            "bhojpuri": {"bhojpuri", "bhojpurl"}, "odia": {"odia", "odla"},
            "sindhi": {"sindhi"}, "magahi": {"magahi"},
        }.items():
            if words.intersection(aliases):
                return language
    return ""


def language_mix_share(
    preferences: dict[str, float],
    *,
    search_counts: dict[str, int] | None = None,
    explicit: bool = False,
) -> float:
    """Return the non-English share after a meaningful language signal.

    A single search or card click remains a ranking hint. Three decayed
    searches, meaningful reading activity, or an explicit language choice
    establish a language preference.
    """
    if explicit:
        return LANGUAGE_MIX_CAP
    meaningful_activity = any(
        (language := regional_config.normalize_language(str(name)))
        and language not in {"english", "other", "unknown", "und"}
        and _as_float(weight) >= LANGUAGE_ACTIVITY_WEIGHT_THRESHOLD
        for name, weight in (preferences or {}).items()
    )
    meaningful_search = any(
        (language := regional_config.normalize_language(str(name)))
        and language not in {"english", "other", "unknown", "und"}
        and _as_float(weight) >= LANGUAGE_SEARCH_STEPS
        for name, weight in (search_counts or {}).items()
    )
    return LANGUAGE_MIX_CAP if meaningful_activity or meaningful_search else 0.0


def _verified_story_language(value: Any) -> str:
    language = regional_config.normalize_language(str(value or ""))
    if language in {"", "other", "unknown", "und"}:
        return ""
    return language


def _english_quota(limit: int) -> int:
    """Integer ceil(65% of N), without floating point rounding drift.

    The 5-point margin above the 60% minimum keeps every shelf safely above
    the target even when one card changes language.
    """
    count = max(0, int(limit or 0))
    return (13 * count + 19) // 20


class RecommendationEngine:
    def __init__(
        self,
        *,
        fetch_all: Callable[..., Any],
        execute_write: Callable[..., Any],
        use_sqlite: bool,
        logger,
        settings,
    ) -> None:
        self.fetch_all = fetch_all
        self.execute_write = execute_write
        self.use_sqlite = use_sqlite
        self.logger = logger
        # ``reco_service`` expects a settings getter. Keep accepting both a
        # Settings object and a callable so the optional LightFM client is not
        # silently disabled in production.
        self.settings = settings if callable(settings) else (lambda: settings)
        self.config = regional_config.load_config(
            fetch_all, execute_write, use_sqlite, logger
        )
        self._search_language = ""
        self._cold_start_english_only = False
        self._reader_languages: set[str] = set()
        self._language_weights: dict[str, float] = {}
        self._language_mix_share = 0.0
        # Trained click model for the signed-in reader, set once per feed.
        self._click_payload: dict[str, Any] | None = None
        # Discovery stage (see ``reco_pipeline``) and the last candidate-pool
        # statistics, both reported in the feed payload.
        self._stage: dict[str, Any] = reco_pipeline.stage_payload("first_visit")
        self._pipeline_stats: dict[str, Any] = {}

    # ------------------------------------------------------------------ data
    def _rows(self, sql: str, params: tuple = ()) -> list[dict]:
        try:
            return list(self.fetch_all(sql, params) or [])
        except Exception as exc:
            self.logger.debug("reco query skipped: %s", exc)
            return []

    @staticmethod
    def _reader_language_group(preferences: dict[str, float]) -> set[str]:
        return {
            language
            for name, weight in preferences.items()
            if (language := regional_config.normalize_language(str(name)))
            and language not in {"english", "other"}
            and _as_float(weight) > 0
        }

    def _balance_section_languages(
        self,
        section_items: list[dict[str, Any]],
        ranked: list[dict[str, Any]],
        preferred: set[str],
        limit: int,
        exclude_ids: set[int] | None = None,
        repeat_counts: dict[int, int] | None = None,
        predicate: Callable[[dict[str, Any]], bool] | None = None,
        language_mix: dict[str, float] | None = None,
    ) -> list[dict[str, Any]]:
        """Apply the backend language quota while preserving the shelf topic.

        Each shelf has at least ceil(65% * N) verified English stories. If a
        topic does not have enough eligible English inventory, the shelf is
        shortened instead of silently filling English slots with another
        language or unknown-language stories.
        """
        excluded = exclude_ids or set()
        if limit <= 0:
            return []

        def as_card(item: dict[str, Any]) -> dict[str, Any]:
            entry = item
            book = entry.get("book")
            if not book:
                return item
            card = self._card(book)
            card["recommendation_score"] = round(_as_float(entry.get("score")), 4)
            card["click_probability"] = round(
                _as_float(entry.get("click_probability")), 4
            )
            card["sources"] = list(entry.get("sources") or [])
            card["source_scores"] = dict(entry.get("source_scores") or {})
            return card

        ordered_pool = list(section_items) + [
            entry for entry in ranked if predicate is None or predicate(entry)
        ]
        if language_mix is None:
            if preferred:
                share = self._preferred_language_share(preferred)
                language_mix = {"english": 1.0 - share}
                language_mix.update({
                    language: share / len(preferred)
                    for language in preferred
                })
            else:
                language_mix = {"english": 1.0}
        normalized_mix: dict[str, float] = {}
        for name, weight in language_mix.items():
            language = regional_config.normalize_language(str(name))
            value = _as_float(weight)
            if language and language not in {"other", "unknown", "und"} and value > 0:
                normalized_mix[language] = normalized_mix.get(language, 0.0) + value
        if not normalized_mix:
            normalized_mix = {"english": 1.0}
        other_weights = {
            language: weight
            for language, weight in normalized_mix.items()
            if language not in {"english", "other", "unknown", "und"}
        }
        by_language: dict[str, list[dict[str, Any]]] = {}
        seen_pool_ids: set[int] = set()
        for item in ordered_pool:
            language = _verified_story_language(item.get("language"))
            try:
                story_id = int(item.get("id") or 0)
            except (TypeError, ValueError):
                continue
            if not language or story_id <= 0 or story_id in excluded or story_id in seen_pool_ids:
                continue
            seen_pool_ids.add(story_id)
            by_language.setdefault(language, []).append(item)

        english_pool = by_language.get("english", [])
        english_only = not other_weights
        ranked_has_english = any(
            _verified_story_language(entry.get("language")) == "english"
            for entry in ranked
        )
        if not english_pool and not english_only and not ranked_has_english:
            # Entire catalogue has no verified English: prefer a mixed-language
            # shelf to an empty one. The 60% quota holds whenever English exists.
            preferred_order = sorted(
                (language for language in by_language if language != "english"),
                key=lambda language: (language != self._search_language, language),
                reverse=True,
            )
            fallback: list[dict[str, Any]] = []
            for language in preferred_order:
                fallback.extend(as_card(item) for item in by_language[language])
                if len(fallback) >= limit:
                    break
            return fallback[:limit]
        english_required = limit if english_only else _english_quota(limit)
        if len(english_pool) < english_required:
            # The largest N for which ceil(0.60 * N) can be satisfied with
            # this English inventory. Do not silently substitute other books.
            deliverable_limit = min(limit, (20 * len(english_pool)) // 13)
            if deliverable_limit <= 0:
                return []
            english_required = min(
                len(english_pool), _english_quota(deliverable_limit)
            )
        else:
            deliverable_limit = limit

        chosen: list[dict[str, Any]] = []
        chosen_ids: set[int] = set()

        def append(language: str, amount: int) -> int:
            appended = 0
            for item in by_language.get(language, []):
                if appended >= amount:
                    break
                story_id = int(item.get("id") or 0)
                if story_id in chosen_ids:
                    continue
                chosen.append(as_card(item))
                chosen_ids.add(story_id)
                appended += 1
            return appended

        append("english", english_required)
        if english_only:
            append("english", deliverable_limit - len(chosen))
            return chosen[:deliverable_limit]

        other_slots = max(0, deliverable_limit - english_required)
        available_weights = {
            language: weight
            for language, weight in other_weights.items()
            if by_language.get(language)
        }
        weight_total = sum(available_weights.values())
        quotas: dict[str, int] = {}
        if weight_total > 0 and other_slots > 0:
            raw = {
                language: other_slots * weight / weight_total
                for language, weight in available_weights.items()
            }
            quotas = {language: int(value) for language, value in raw.items()}
            remainder = other_slots - sum(quotas.values())
            for language in sorted(
                raw,
                key=lambda key: (raw[key] - quotas[key], key == self._search_language),
                reverse=True,
            )[:remainder]:
                quotas[language] += 1
        for language, amount in quotas.items():
            append(language, amount)

        # Reallocate a short language pool to other weighted reader interests.
        if len(chosen) < english_required + other_slots:
            language_order = sorted(
                available_weights,
                key=lambda language: (
                    language == self._search_language,
                    available_weights[language],
                ),
                reverse=True,
            )
            for language in language_order:
                if len(chosen) >= english_required + other_slots:
                    break
                append(language, english_required + other_slots - len(chosen))

        # Any non-English shortage is backfilled with eligible English stories.
        append("english", deliverable_limit - len(chosen))
        return chosen[:deliverable_limit]

    @staticmethod
    def _shuffle_row_languages(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Interleave a selected row's languages without changing its books."""
        groups: dict[str, list[dict[str, Any]]] = {}
        for item in items:
            language = _verified_story_language(item.get("language")) or "unknown"
            groups.setdefault(language, []).append(item)
        if len(groups) < 2:
            return list(items)

        rng = random.SystemRandom()
        languages = list(groups)
        shuffled: list[dict[str, Any]] = []
        last_language = ""
        while languages:
            rng.shuffle(languages)
            if len(languages) > 1 and languages[0] == last_language:
                languages.append(languages.pop(0))
            remaining = []
            for language in languages:
                shuffled.append(groups[language].pop(0))
                if groups[language]:
                    remaining.append(language)
                last_language = language
            languages = remaining
        return shuffled

    @staticmethod
    def _quota_shortages(
        sections: list[dict[str, Any]],
        *,
        limit: int,
        english_only: bool,
        items_key: str,
    ) -> list[dict[str, Any]]:
        required_english = max(0, int(limit)) if english_only else _english_quota(limit)
        shortages = []
        for section in sections:
            items = section.get(items_key) or []
            english_count = sum(
                _verified_story_language(item.get("language")) == "english"
                for item in items
                if isinstance(item, dict)
            )
            if english_count < required_english:
                shortages.append({
                    "section": str(section.get("key") or ""),
                    "requested": max(0, int(limit)),
                    "delivered": len(items),
                    "required_english": required_english,
                    "delivered_english": english_count,
                    "short_by": required_english - english_count,
                })
        return shortages

    @staticmethod
    def _exclude_recent_exposures(
        candidates: list[dict[str, Any]],
        exposure_history: list[dict[str, Any]],
        feed_session_id: str,
        recent_window_hours: int = 24,
        minimum_pool: int = 300,
    ) -> tuple[list[dict[str, Any]], int]:
        if not candidates or not exposure_history:
            return candidates, 0

        now = time.time()
        same_session: set[int] = set()
        last_day: set[int] = set()
        last_week: set[int] = set()
        for exposure in exposure_history:
            try:
                story_id = int(exposure.get("story_id") or 0)
            except (TypeError, ValueError):
                continue
            if story_id <= 0:
                continue
            last_week.add(story_id)
            if str(exposure.get("feed_session_id") or "") == feed_session_id:
                same_session.add(story_id)
            if _timestamp(exposure.get("served_at"), 0.0) >= (
                now - max(1, int(recent_window_hours)) * 3600
            ):
                last_day.add(story_id)

        minimum_pool = min(len(candidates), max(1, int(minimum_pool or 1)))
        exclusion_levels = (
            same_session | last_day | last_week,
            same_session | last_day,
            same_session,
            set(),
        )
        for level, excluded in enumerate(exclusion_levels):
            eligible = [
                candidate for candidate in candidates
                if int(candidate.get("id") or 0) not in excluded
            ]
            if len(eligible) >= minimum_pool or level == len(exclusion_levels) - 1:
                return eligible, level
        return candidates, len(exclusion_levels) - 1

    def _active_reader_languages(self, ctx: dict[str, Any]) -> set[str]:
        # Country, browser locale and a single weak search do not qualify as a
        # non-English preference. Once established, keep residual interests so
        # their decayed weights can taper smoothly rather than disappear.
        if not self._has_language_behavior(ctx):
            return set()
        languages = self._reader_language_group(ctx.get("languages") or {})
        for name, count in (ctx.get("language_search_counts") or {}).items():
            language = regional_config.normalize_language(str(name))
            if language and language not in {"english", "other"} and _as_float(count) > 0:
                languages.add(language)
        current_search = regional_config.normalize_language(self._search_language)
        if current_search and current_search not in {"english", "other"}:
            languages.add(current_search)
        return languages

    @staticmethod
    def _has_language_behavior(ctx: dict[str, Any]) -> bool:
        if "has_language_behavior" in ctx:
            return bool(ctx["has_language_behavior"])
        preferred = regional_config.normalize_language(
            str(ctx.get("language_preference") or "")
        )
        if preferred and preferred != "english":
            return True
        meaningful_activity = any(
            (language := regional_config.normalize_language(str(name)))
            and language not in {"english", "other"}
            and _as_float(weight) >= LANGUAGE_ACTIVITY_WEIGHT_THRESHOLD
            for name, weight in (ctx.get("languages") or {}).items()
        )
        meaningful_search = any(
            (language := regional_config.normalize_language(str(name)))
            and language not in {"english", "other"}
            and _as_float(weight) >= LANGUAGE_SEARCH_STEPS
            for name, weight in (ctx.get("language_search_counts") or {}).items()
        )
        return meaningful_activity or meaningful_search

    def _home_language_mix(self, ctx: dict[str, Any]) -> dict[str, float]:
        """Language proportions sent to the UI for every home story shelf."""
        if not self._has_language_behavior(ctx):
            return {"english": 1.0}
        active = self._active_reader_languages(ctx)
        if active:
            weights: dict[str, float] = {}
            # reader_context already combines decayed reads, searches, and
            # explicit language preferences. Use that weighted affinity
            # directly so the 40% non-English share follows signal strength.
            for name, raw_weight in (ctx.get("languages") or {}).items():
                language = regional_config.normalize_language(str(name))
                weight = _as_float(raw_weight)
                if language in active and weight > 0:
                    weights[language] = weights.get(language, 0.0) + weight
            # Keep compatibility with callers that supply search counts but
            # not the combined reader-context language map.
            if not weights:
                for name, raw_weight in (ctx.get("language_search_counts") or {}).items():
                    language = regional_config.normalize_language(str(name))
                    weight = _as_float(raw_weight)
                    if language in active and weight > 0:
                        weights[language] = weights.get(language, 0.0) + weight
            total = sum(weights.values())
            if total <= 0:
                weights = {language: 1.0 for language in active}
                total = float(len(weights))
            mix = {"english": ENGLISH_HOME_SHARE}
            ordered_weights = sorted(weights.items())
            remaining_share = LANGUAGE_MIX_CAP
            for index, (language, weight) in enumerate(ordered_weights):
                share = (
                    max(0.0, remaining_share)
                    if index == len(ordered_weights) - 1
                    else min(
                        remaining_share,
                        round(LANGUAGE_MIX_CAP * weight / total, 12),
                    )
                )
                mix[language] = share
                remaining_share -= share
            return mix
        if self._search_language == "english":
            return {"english": 1.0}
        # Regional configuration remains a ranking prior; it cannot set the
        # cold-start or final home-feed language quota.
        return {"english": 1.0}

    def _preferred_language_share(self, preferred: set[str]) -> float:
        """The available 40% non-English share when language signals exist."""
        return LANGUAGE_MIX_CAP if preferred else 0.0

    @staticmethod
    def _english_only_for_reader(ctx: dict[str, Any]) -> bool:
        """Use English-only cold start until meaningful language intent exists."""
        return not RecommendationEngine._has_language_behavior(ctx)

    def _book_title_language(self, term: str) -> str:
        """Language of the stories whose title the reader searched for."""
        rows = self._rows(
            """
            SELECT COALESCE(language, '') AS language
            FROM books
            WHERE LOWER(TRIM(COALESCE(title, ''))) = LOWER(%s)
            ORDER BY id DESC
            LIMIT 5
            """,
            (term,),
        )
        languages = [
            regional_config.normalize_language(_row_get(row, "language", ""))
            for row in rows
        ]
        languages = [language for language in languages if language]
        if not languages:
            return ""
        counts = {language: languages.count(language) for language in set(languages)}
        return max(counts, key=lambda language: counts[language])

    def _language_search_counts(self, title_search_terms: list[Any]) -> dict[str, float]:
        """How strongly each story language appears in the recent searches.

        Repeated searches increment their persisted per-term count. Each count
        is then decayed from that term's most recent search time, so new and
        frequent language searches gain weight while old interests taper off.
        Entries may be a plain term, a ``(term, searched_at)`` pair, or a
        ``(term, searched_at, search_count)`` tuple.
        """
        counts: dict[str, float] = {}
        lookups = 0
        for entry in title_search_terms:
            if isinstance(entry, (list, tuple)):
                raw_term = entry[0] if entry else ""
                searched_at = entry[1] if len(entry) > 1 else ""
                try:
                    search_count = max(1.0, float(entry[2])) if len(entry) > 2 else 1.0
                except (TypeError, ValueError):
                    search_count = 1.0
            else:
                raw_term, searched_at, search_count = entry, "", 1.0
            term = str(raw_term or "").strip().casefold()
            if not term:
                continue
            language = search_language([term])
            if not language and lookups < 8:
                lookups += 1
                language = self._book_title_language(term)
            if language:
                # search_count is cumulative per term. Cap it before applying
                # recency decay so years of old repeats do not become a fresh
                # full-strength signal after one new search.
                search_count = min(search_count, LANGUAGE_SEARCH_COUNT_CAP)
                weight = (
                    _decayed_weight(
                        search_count,
                        searched_at,
                        LANGUAGE_SEARCH_HALF_LIFE_DAYS,
                    )
                    if searched_at else search_count
                )
                counts[language] = counts.get(language, 0.0) + weight
        return counts

    def _search_language_from_titles(self, title_search_terms: list[str]) -> str:
        counts = self._language_search_counts(title_search_terms)
        if not counts:
            return ""
        return max(counts, key=lambda language: counts[language])

    def _candidates(
        self,
        uid: int,
        excluded: set[int],
        limit: int = 1200,
        *,
        english_only: bool = False,
    ) -> list[dict]:
        query = """
            SELECT b.id, b.user_id, b.title, b.author, b.description, b.cover_path,
                   b.accent_hex, b.section_name, b.status_text, b.rating, b.genre,
                   COALESCE(NULLIF(b.primary_genre, ''), b.genre) AS primary_genre,
                   COALESCE(NULLIF(b.secondary_genre, ''), '') AS secondary_genre,
                   COALESCE(b.is_completed, 0) AS is_completed,
                   COALESCE(b.view_count, 0) AS view_count,
                   COALESCE(b.audience, 'All Ages') AS audience,
                   COALESCE(b.language, '') AS language,
                   -- books has no created_at column; approximate publish time from
                   -- the first chapter so freshness and new-story boosts still work.
                   COALESCE((
                       SELECT MIN(c.created_at) FROM chapters c WHERE c.story_id=b.id
                   ), '') AS created_at,
                   COALESCE(u.country, '') AS author_country,
                   COALESCE(u.created_at, '') AS author_created_at,
                   COALESCE(l.likes, 0) AS likes_count
            FROM books b
            LEFT JOIN app_users u ON u.id=b.user_id
            LEFT JOIN (
                SELECT book_id, COUNT(*) AS likes FROM book_likes GROUP BY book_id
            ) l ON l.book_id=b.id
            WHERE LOWER(TRIM(COALESCE(b.status_text, ''))) NOT LIKE 'draft%%'
              AND LOWER(TRIM(COALESCE(b.status_text, ''))) NOT LIKE 'unpublish%%'
              AND LOWER(TRIM(COALESCE(b.status_text, ''))) NOT LIKE 'delet%%'
              AND LOWER(TRIM(COALESCE(b.status_text, ''))) NOT LIKE 'remov%%'
              AND LOWER(TRIM(COALESCE(b.status_text, ''))) NOT IN ('private', 'unlisted', 'hidden', 'unavailable')
              AND COALESCE(u.is_deleted, 0) = 0
              AND COALESCE(u.is_deactivated, 0) = 0
              AND TRIM(COALESCE(b.title, '')) <> ''
        """
        params: list[Any] = []
        if english_only:
            query += """
              AND (
                  LOWER(REPLACE(TRIM(COALESCE(b.language, '')), '_', '-'))
                      IN ('english', 'en')
                  OR LOWER(REPLACE(TRIM(COALESCE(b.language, '')), '_', '-')) LIKE 'en-%'
              )
            """
        if uid:
            query += " AND b.user_id <> %s"
            params.append(int(uid))
            query += """
              AND NOT EXISTS (
                  SELECT 1 FROM user_moderation_actions uma
                  WHERE uma.reporter_id=%s
                    AND uma.target_user_id=b.user_id
                    AND uma.action='block'
              )
            """
            params.append(int(uid))
        excluded_ids = sorted(int(book_id) for book_id in excluded if int(book_id or 0) > 0)
        if excluded_ids:
            placeholders = ",".join(["%s"] * len(excluded_ids))
            query += f" AND b.id NOT IN ({placeholders})"
            params.extend(excluded_ids)

        safe_limit = max(1, int(limit or 1200))
        recent_target = max(1, int(safe_limit * 0.65))
        recent = self._rows(
            query + " ORDER BY b.id DESC LIMIT %s",
            tuple([*params, recent_target]),
        )
        recent_ids = sorted({
            int(_row_get(row, "id") or 0)
            for row in recent
            if int(_row_get(row, "id") or 0) > 0
        })
        remaining = safe_limit - len(recent)
        if remaining <= 0:
            return recent[:safe_limit]
        popular_query = query
        popular_params = list(params)
        if recent_ids:
            placeholders = ",".join(["%s"] * len(recent_ids))
            popular_query += f" AND b.id NOT IN ({placeholders})"
            popular_params.extend(recent_ids)
        popular = self._rows(
            popular_query
            + " ORDER BY COALESCE(b.view_count, 0) DESC, COALESCE(l.likes, 0) DESC, "
            + "COALESCE(b.rating, 0) DESC, b.id DESC LIMIT %s",
            tuple([*popular_params, remaining]),
        )
        rows = [*recent, *popular][:safe_limit]
        # Test/garbage stories must never enter any recommendation rail.
        return [row for row in rows if not is_junk_story(row)]

    def _engagement_quality(self, book_ids: list[int]) -> dict[int, float]:
        """Quality score from reading time, completion, return readers and satisfaction.

        Clicks/views alone made trending rows show unknown stories with a few
        views. This score rewards stories readers finish, return to, and rate
        well, while still working for stories without event history yet.
        """
        ids = sorted({int(book_id) for book_id in book_ids if int(book_id or 0) > 0})
        if not ids:
            return {}
        metrics: dict[int, dict[str, float]] = defaultdict(lambda: {
            "readers": 0.0, "events": 0.0, "weight": 0.0, "progress": 0.0,
            "completed": 0.0, "library": 0.0, "reviews": 0.0, "rating": 0.0,
        })
        for start in range(0, len(ids), 300):
            chunk = ids[start:start + 300]
            marks = ",".join(["%s"] * len(chunk))
            params = tuple(chunk)
            try:
                for row in self._rows(
                    f"""
                    SELECT book_id, COUNT(DISTINCT user_id) AS readers,
                           COUNT(*) AS events, SUM(COALESCE(weight, 0)) AS weight,
                           AVG(COALESCE(progress_percent, 0)) AS progress
                    FROM user_reading_events
                    WHERE book_id IN ({marks}) AND book_id>0
                    GROUP BY book_id
                    """,
                    params,
                ):
                    m = metrics[int(_row_get(row, "book_id") or 0)]
                    readers = _as_float(_row_get(row, "readers"))
                    events = _as_float(_row_get(row, "events"))
                    m["readers"] = max(m["readers"], readers)
                    m["events"] = max(m["events"], events)
                    m["weight"] = max(m["weight"], _as_float(_row_get(row, "weight")))
                    m["progress"] = max(m["progress"], _as_float(_row_get(row, "progress")))
                    m["completed"] = max(m["completed"], _as_float(_row_get(row, "events")) * 0.0)
            except Exception as exc:
                self.logger.debug("reading quality query skipped: %s", exc)
            for table in ("visitor_reading_events",):
                try:
                    for row in self._rows(
                        f"""
                        SELECT book_id, COUNT(DISTINCT visitor_id) AS readers,
                               COUNT(*) AS events, SUM(COALESCE(weight, 0)) AS weight,
                               AVG(COALESCE(progress_percent, 0)) AS progress
                        FROM {table}
                        WHERE book_id IN ({marks}) AND book_id>0
                        GROUP BY book_id
                        """,
                        params,
                    ):
                        m = metrics[int(_row_get(row, "book_id") or 0)]
                        m["readers"] = max(m["readers"], _as_float(_row_get(row, "readers")))
                        m["events"] = max(m["events"], _as_float(_row_get(row, "events")))
                        m["weight"] = max(m["weight"], _as_float(_row_get(row, "weight")))
                        m["progress"] = max(m["progress"], _as_float(_row_get(row, "progress")))
                except Exception:
                    pass
            try:
                for row in self._rows(
                    f"""
                    SELECT book_id, COUNT(DISTINCT user_id) AS readers,
                           SUM(CASE WHEN LOWER(COALESCE(reading_status, '')) IN
                               ('completed','complete','finished','done') THEN 1 ELSE 0 END) AS completed,
                           AVG(COALESCE(reading_progress_percent, 0)) AS progress
                    FROM library_entries
                    WHERE book_id IN ({marks}) AND book_id>0
                    GROUP BY book_id
                    """,
                    params,
                ):
                    m = metrics[int(_row_get(row, "book_id") or 0)]
                    m["library"] = max(m["library"], _as_float(_row_get(row, "readers")))
                    m["completed"] = max(
                        m["completed"], _as_float(_row_get(row, "completed"))
                    )
                    m["progress"] = max(m["progress"], _as_float(_row_get(row, "progress")))
            except Exception:
                pass
            try:
                for row in self._rows(
                    f"""
                    SELECT book_id, COUNT(*) AS reviews, AVG(COALESCE(rating, 0)) AS rating
                    FROM book_reviews
                    WHERE book_id IN ({marks}) AND book_id>0
                    GROUP BY book_id
                    """,
                    params,
                ):
                    m = metrics[int(_row_get(row, "book_id") or 0)]
                    m["reviews"] = _as_float(_row_get(row, "reviews"))
                    m["rating"] = _as_float(_row_get(row, "rating"))
            except Exception:
                pass
        quality: dict[int, float] = {}
        for bid in ids:
            m = metrics.get(bid)
            if not m:
                quality[bid] = 0.0
                continue
            readers = max(0.0, m["readers"])
            events = max(0.0, m["events"])
            return_readers = max(0.0, events / readers - 1.0) if readers > 0 else 0.0
            completion_rate = (
                m["completed"] / max(1.0, m["library"])
                if m["library"] > 0 else min(1.0, m["progress"] / 100.0)
            )
            reading_time = math.log1p(max(0.0, m["weight"])) / 8.0
            satisfaction = (m["rating"] / 5.0) if m["reviews"] > 0 else 0.5
            quality[bid] = max(0.0, min(1.5,
                0.34 * min(1.0, completion_rate)
                + 0.24 * min(1.0, reading_time)
                + 0.20 * min(1.0, return_readers / 2.0)
                + 0.22 * satisfaction
            ))
        return quality

    def _tags(self, ids: list[int]) -> dict[int, set[str]]:
        out: dict[int, set[str]] = defaultdict(set)
        for start in range(0, len(ids), 400):
            chunk = ids[start:start + 400]
            if not chunk:
                continue
            placeholders = ",".join(["%s"] * len(chunk))
            for row in self._rows(
                f"""
                SELECT bt.book_id, t.name FROM book_tags bt
                JOIN tags t ON t.id=bt.tag_id
                WHERE bt.book_id IN ({placeholders})
                """,
                tuple(chunk),
            ):
                out[int(_row_get(row, "book_id") or 0)].add(
                    str(_row_get(row, "name") or "").strip().casefold()
                )
        return out

    def _regional_engagement(self, country_code: str, country_name: str) -> dict[int, float]:
        """Engagement on each story from readers in the target country."""
        if not country_code and not country_name:
            return {}
        code = country_code.upper()
        name = country_name.strip()
        placeholders = []
        params: list[Any] = []
        if code:
            placeholders.append("UPPER(COALESCE(u.country, ''))=UPPER(%s)")
            params.append(code)
        if name:
            placeholders.append("LOWER(COALESCE(u.country, ''))=LOWER(%s)")
            params.append(name)
        scores: dict[int, float] = defaultdict(float)
        if placeholders:
            for row in self._rows(
                f"""
                SELECT e.book_id, SUM(e.weight) AS engagement
                FROM user_reading_events e
                JOIN app_users u ON u.id=e.user_id
                WHERE e.book_id>0 AND ({" OR ".join(placeholders)})
                GROUP BY e.book_id
                """,
                tuple(params),
            ):
                try:
                    scores[int(_row_get(row, "book_id") or 0)] += _as_float(_row_get(row, "engagement"))
                except (TypeError, ValueError):
                    continue
        if code:
            for row in self._rows(
                """
                SELECT v.book_id, SUM(v.weight) AS engagement
                FROM visitor_reading_events v
                JOIN visitor_profiles p ON p.visitor_id=v.visitor_id
                WHERE v.book_id>0
                  AND COALESCE(p.consent_personalization, 0)=1
                  AND UPPER(COALESCE(p.country_code, ''))=UPPER(%s)
                GROUP BY v.book_id
                """,
                (code,),
            ):
                try:
                    scores[int(_row_get(row, "book_id") or 0)] += _as_float(_row_get(row, "engagement"))
                except (TypeError, ValueError):
                    continue
        return dict(scores)

    # ----------------------------------------------------------- model layer
    def _model_user_scores(self, uid: int) -> dict[int, float]:
        """Nightly LightFM recommendations stored in ``reco_user_recommendations``."""
        if uid <= 0:
            return {}
        try:
            model_recs.ensure_tables(self.execute_write, self.use_sqlite, self.logger)
            return model_recs.user_scores(self.fetch_all, uid)
        except Exception as exc:
            self.logger.debug("model recommendations unavailable: %s", exc)
            return {}

    def _model_popularity(self) -> dict[int, float]:
        try:
            model_recs.ensure_tables(self.execute_write, self.use_sqlite, self.logger)
            return model_recs.popularity_scores(self.fetch_all)
        except Exception as exc:
            self.logger.debug("model popularity unavailable: %s", exc)
            return {}

    def _session_association_scores(
        self, seeds: dict[int, float], visitor_id: str = ""
    ) -> dict[int, float]:
        """Apriori-style same-session item rules from recent reading events.

        A session is one reader on one event day, matching the attached notebook's
        daily transaction approach. Confidence and lift rank books often read
        alongside the reader's seed books.
        """
        global _SESSION_TRANSACTION_CACHE
        if not seeds:
            return {}
        cached_at, cached_transactions = _SESSION_TRANSACTION_CACHE
        if time.monotonic() - cached_at < 600:
            transactions = cached_transactions
        else:
            with _SESSION_TRANSACTION_LOCK:
                cached_at, cached_transactions = _SESSION_TRANSACTION_CACHE
                if time.monotonic() - cached_at < 600:
                    transactions = cached_transactions
                else:
                    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=90)).isoformat()
                    sessions: dict[tuple[str, str], set[int]] = defaultdict(set)
                    for row in self._rows(
                        "SELECT CAST(user_id AS CHAR) AS reader_id, event_day AS session_day, "
                        "book_id FROM user_reading_events WHERE event_day >= %s AND book_id > 0 "
                        "GROUP BY user_id, event_day, book_id ORDER BY event_day DESC LIMIT 30000",
                        (cutoff,),
                    ):
                        bid = int(_row_get(row, "book_id") or 0)
                        reader = str(_row_get(row, "reader_id") or "")
                        day = str(_row_get(row, "session_day") or "")
                        if bid > 0 and reader and day:
                            sessions[("u" + reader, day)].add(bid)
                    # Anonymous histories participate only when personalization
                    # consent was granted.
                    for row in self._rows(
                        "SELECT e.visitor_id AS reader_id, e.event_day AS session_day, e.book_id "
                        "FROM visitor_reading_events e JOIN visitor_profiles p "
                        "ON p.visitor_id=e.visitor_id "
                        "WHERE e.event_day >= %s AND e.book_id > 0 "
                        "AND COALESCE(p.consent_personalization, 0)=1 "
                        "GROUP BY e.visitor_id, e.event_day, e.book_id "
                        "ORDER BY e.event_day DESC LIMIT 30000",
                        (cutoff,),
                    ):
                        bid = int(_row_get(row, "book_id") or 0)
                        reader = str(_row_get(row, "reader_id") or "")
                        day = str(_row_get(row, "session_day") or "")
                        if bid > 0 and reader and day:
                            sessions[("v" + reader, day)].add(bid)
                    transactions = tuple(
                        frozenset(items) for items in sessions.values() if len(items) > 1
                    )
                    _SESSION_TRANSACTION_CACHE = (time.monotonic(), transactions)
        if not transactions:
            return {}
        item_sessions: dict[int, int] = defaultdict(int)
        pair_sessions: dict[tuple[int, int], int] = defaultdict(int)
        for items in transactions:
            for item in items:
                item_sessions[item] += 1
            session_seeds = items.intersection(seeds)
            for source in session_seeds:
                for candidate in items:
                    if source != candidate:
                        pair_sessions[(source, candidate)] += 1
        total_sessions = len(transactions)
        scores: dict[int, float] = defaultdict(float)
        seed_max = max((max(0.0, float(weight)) for weight in seeds.values()), default=1.0) or 1.0
        for (source, candidate), count in pair_sessions.items():
            antecedent = item_sessions.get(source, 0)
            consequent = item_sessions.get(candidate, 0)
            if count < 1 or antecedent < 1 or consequent < 1:
                continue
            confidence = count / antecedent
            support = consequent / total_sessions
            pair_support = count / total_sessions
            if pair_support < 0.005 or count < 2 or confidence < 0.10:
                continue
            lift = confidence / max(support, 1.0 / total_sessions)
            rule_strength = confidence * min(3.0, lift) * math.log1p(count)
            scores[candidate] += rule_strength * max(0.1, seeds[source] / seed_max)
        return dict(scores)

    @staticmethod
    def _merge_model_scores(
        microservice_scores: dict[int, float],
        model_scores: dict[int, float],
    ) -> dict[int, float]:
        """Keep both LightFM sources: the in-database model leads, the service assists."""
        if not model_scores:
            return dict(microservice_scores or {})
        top = max((microservice_scores or {}).values(), default=0.0) or 1.0
        merged = {
            int(book_id): 0.6 * float(score) / top
            for book_id, score in (microservice_scores or {}).items()
        }
        for book_id, score in model_scores.items():
            merged[int(book_id)] = max(merged.get(int(book_id), 0.0), float(score))
        return merged

    def _attach_model_similar(self, ctx: dict[str, Any], uid: int) -> None:
        """Attach precomputed "more like this" ids for the reader's last story."""
        if uid <= 0:
            return
        recent_book = ctx.get("recent_book") or {}
        book_id = int(recent_book.get("book_id") or 0)
        if book_id <= 0:
            return
        similar: list[int] = []
        try:
            model_recs.ensure_tables(self.execute_write, self.use_sqlite, self.logger)
            similar = model_recs.similar_story_ids(self.fetch_all, book_id)
        except Exception as exc:
            self.logger.debug("model similar stories unavailable: %s", exc)
        if not similar:
            # The internal LightFM service also exposes item neighbours; use it
            # when the nightly in-database job has not published this story.
            try:
                if reco_service.is_configured(self.settings) and reco_service.health(self.settings):
                    similar = list(
                        reco_service.similar_scores(
                            self.settings, book_id, limit=20
                        )
                    )
            except Exception as exc:
                self.logger.debug("service similar stories unavailable: %s", exc)
        if similar:
            ctx["model_similar"] = set(similar)

    # ---------------------------------------------------------------- reader
    def _user_language_activity(self, uid: int) -> list[dict[str, Any]]:
        """Per-language reading activity with the date of the latest signal.

        Chapter reads, story-card clicks, library status and likes all count.
        Dated signals decay so a reader can build new language interests over
        time without an old click locking their feed forever.
        """
        click_cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d")
        rows = self._rows(
            """
            SELECT COALESCE(b.language, '') AS language,
                   activity.weight AS weight,
                   activity.event_day AS event_day
            FROM (
                SELECT book_id, SUM(weight) AS weight, event_day
                FROM user_reading_events
                WHERE user_id=%s AND book_id>0
                GROUP BY book_id, event_day
                UNION ALL
                SELECT book_id,
                       CASE
                           WHEN LOWER(COALESCE(reading_status, '')) IN
                               ('completed', 'complete', 'finished', 'done', 'history')
                               THEN 4.0
                           WHEN LOWER(COALESCE(reading_status, '')) IN
                               ('reading', 'in progress', 'currently reading')
                               THEN 2.5
                           ELSE 1.0
                       END AS weight,
                       SUBSTR(COALESCE(updated_at, ''), 1, 10) AS event_day
                FROM library_entries
                WHERE user_id=%s AND book_id>0
                UNION ALL
                SELECT book_id, 3.0 AS weight, '' AS event_day
                FROM book_likes
                WHERE user_id=%s AND book_id>0
                UNION ALL
                SELECT book_id, 2.0 AS weight,
                       SUBSTR(COALESCE(created_at, ''), 1, 10) AS event_day
                FROM book_reviews
                WHERE user_id=%s AND book_id>0 AND rating>=4
                UNION ALL
                SELECT book_id, 1.5 AS weight,
                       SUBSTR(COALESCE(created_at, ''), 1, 10) AS event_day
                FROM chapter_comments
                WHERE user_id=%s AND book_id>0
                UNION ALL
                SELECT book_id, 2.0 AS weight, event_day
                FROM recommendation_events
                WHERE user_id=%s AND event_type='click' AND book_id>0
                  AND event_day >= %s
            ) activity
            JOIN books b ON b.id=activity.book_id
            """,
            (uid, uid, uid, uid, uid, uid, click_cutoff),
        )
        if rows:
            return rows
        return self._rows(
            """
            SELECT COALESCE(b.language, '') AS language,
                   SUM(activity.weight) AS weight
            FROM (
                SELECT book_id, SUM(weight) AS weight
                FROM user_reading_events
                WHERE user_id=%s AND book_id>0
                GROUP BY book_id
                UNION ALL
                SELECT book_id,
                       CASE
                           WHEN LOWER(COALESCE(reading_status, '')) IN
                               ('completed', 'complete', 'finished', 'done', 'history')
                               THEN 4.0
                           WHEN LOWER(COALESCE(reading_status, '')) IN
                               ('reading', 'in progress', 'currently reading')
                               THEN 2.5
                           ELSE 1.0
                       END AS weight
                FROM library_entries
                WHERE user_id=%s AND book_id>0
                UNION ALL
                SELECT book_id, 3.0 AS weight
                FROM book_likes
                WHERE user_id=%s AND book_id>0
                UNION ALL
                SELECT book_id, 2.0 AS weight
                FROM book_reviews
                WHERE user_id=%s AND book_id>0 AND rating>=4
                UNION ALL
                SELECT book_id, 1.5 AS weight
                FROM chapter_comments
                WHERE user_id=%s AND book_id>0
                UNION ALL
                SELECT book_id, 2.0 AS weight
                FROM recommendation_events
                WHERE user_id=%s AND event_type='click' AND book_id>0
                  AND event_day >= %s
            ) activity
            JOIN books b ON b.id=activity.book_id
            GROUP BY b.language
            """,
            (uid, uid, uid, uid, uid, uid, click_cutoff),
        )

    def _behaviour_stats(self, uid: int, visitor_id: str = "") -> dict[str, int]:
        """Reading-time, chapter, library, like and completion counters.

        These feed the discovery-stage decision: a reader with no counters is
        on the first-visit experience, and the ML/advanced stages require real
        behaviour. Reading duration arrives as a duration-weighted event
        weight, so ``reading_weight`` is the accumulated time signal.
        """
        empty = {
            "events": 0, "books_read": 0, "chapters_read": 0,
            "reading_weight": 0, "completions": 0, "library": 0,
            "likes": 0,
        }
        if uid:
            params = (int(uid),) * 8
            rows = self._rows(
                """
                SELECT
                    (SELECT COUNT(*) FROM user_reading_events
                      WHERE user_id=%s AND book_id>0) AS events,
                    (SELECT COUNT(DISTINCT book_id) FROM user_reading_events
                      WHERE user_id=%s AND book_id>0) AS books_read,
                    (SELECT COUNT(DISTINCT chapter_number) FROM user_reading_events
                      WHERE user_id=%s AND book_id>0 AND chapter_number>0) AS chapters_read,
                    (SELECT COALESCE(SUM(weight), 0) FROM user_reading_events
                      WHERE user_id=%s AND book_id>0) AS reading_weight,
                    (SELECT COUNT(*) FROM user_reading_events
                      WHERE user_id=%s AND event_type='completed') AS event_completions,
                    (SELECT COUNT(*) FROM library_entries
                      WHERE user_id=%s AND book_id>0) AS library,
                    (SELECT COUNT(*) FROM library_entries
                      WHERE user_id=%s AND LOWER(COALESCE(reading_status, '')) IN
                        ('completed', 'complete', 'finished', 'done')) AS library_completions,
                    (SELECT COUNT(*) FROM book_likes WHERE user_id=%s) AS likes
                """,
                params,
            )
            if rows:
                row = rows[0]
                reading_weight = _as_float(_row_get(row, "reading_weight"))
                stats = {
                    "events": int(_as_float(_row_get(row, "events"))),
                    "books_read": int(_as_float(_row_get(row, "books_read"))),
                    "chapters_read": int(_as_float(_row_get(row, "chapters_read"))),
                    "reading_weight": int(reading_weight),
                    "completions": (
                        int(_as_float(_row_get(row, "event_completions")))
                        + int(_as_float(_row_get(row, "library_completions")))
                    ),
                    "library": int(_as_float(_row_get(row, "library"))),
                    "likes": int(_as_float(_row_get(row, "likes"))),
                }
                stats["reading_minutes"] = int(round(reading_weight * 2))
                return stats
            # Older databases may miss one of the counters; keep the parts that
            # do exist instead of reporting a reader with no behaviour.
            for name, sql in (
                ("events", "SELECT COUNT(*) AS total FROM user_reading_events WHERE user_id=%s"),
                ("library", "SELECT COUNT(*) AS total FROM library_entries WHERE user_id=%s"),
                ("likes", "SELECT COUNT(*) AS total FROM book_likes WHERE user_id=%s"),
            ):
                rows = self._rows(sql, (int(uid),))
                if rows:
                    empty[name] = int(_as_float(_row_get(rows[0], "total")))
            return empty
        if visitor_id:
            rows = self._rows(
                """
                SELECT COUNT(*) AS events,
                       COUNT(DISTINCT book_id) AS books_read,
                       COUNT(DISTINCT chapter_number) AS chapters_read,
                       COALESCE(SUM(weight), 0) AS reading_weight
                FROM visitor_reading_events
                WHERE visitor_id=%s AND book_id>0
                """,
                (str(visitor_id),),
            )
            if rows:
                row = rows[0]
                reading_weight = _as_float(_row_get(row, "reading_weight"))
                stats = {
                    "events": int(_as_float(_row_get(row, "events"))),
                    "books_read": int(_as_float(_row_get(row, "books_read"))),
                    "chapters_read": int(_as_float(_row_get(row, "chapters_read"))),
                    "reading_weight": int(reading_weight),
                }
                stats["reading_minutes"] = int(round(reading_weight * 2))
                return stats
        return empty

    def _followed_hashtags(self, uid: int) -> list[str]:
        """Hashtags the reader follows (``tag_follows`` -> ``tags``)."""
        if uid <= 0:
            return []
        rows = self._rows(
            """
            SELECT t.name AS name
            FROM tag_follows tf JOIN tags t ON t.id=tf.tag_id
            WHERE tf.user_id=%s
            ORDER BY t.name ASC
            LIMIT 50
            """,
            (int(uid),),
        )
        names: list[str] = []
        for row in rows:
            name = str(_row_get(row, "name") or "").strip().casefold()
            if name and name not in names:
                names.append(name)
        return names

    def _resolve_stage(
        self,
        ctx: dict[str, Any],
        *,
        model_summary: dict[str, Any] | None,
        user_scores: dict[int, float] | None,
        similar_readers: int,
        similar_stories: int,
    ) -> dict[str, Any]:
        """Decide the discovery stage and keep it for the feed payload."""
        stats = ctx.get("behaviour_stats") or {}
        model_state = {
            "ready": bool((model_summary or {}).get("ready")),
            "user_ready": bool(user_scores),
            "similar_readers": int(similar_readers or 0),
            "similar_stories": int(similar_stories or 0),
        }
        stage = reco_pipeline.detect_stage(
            uid=int(ctx.get("uid") or 0),
            visitor_id=str(ctx.get("visitor_id") or ""),
            has_behavior=bool(ctx.get("has_behavior")),
            genre_signals=len(ctx.get("genres") or {}) + len(ctx.get("tags") or {}),
            language_signals=len(ctx.get("languages") or {}),
            searches=len(ctx.get("search_terms") or []),
            hashtags=len(ctx.get("hashtags") or []),
            stats=stats,
            model=model_state,
        )
        self._stage = reco_pipeline.stage_payload(
            stage,
            behaviour=stats,
            model=model_state,
            has_behavior=bool(ctx.get("has_behavior")),
            genres=sorted(ctx.get("genres") or {})[:6],
            hashtags=list(ctx.get("hashtags") or [])[:6],
            languages=sorted(ctx.get("languages") or {})[:6],
            searches=list(ctx.get("search_terms") or [])[:6],
        )
        return self._stage

    def pipeline_report(
        self,
        *,
        uid: int = 0,
        visitor_id: str = "",
        country_code: str = "",
        language_preference: str = "",
    ) -> dict[str, Any]:
        """Stage, signals and source availability for one reader."""
        ctx = self.reader_context(
            uid=uid,
            visitor_id=visitor_id,
            country_code=country_code,
            language_preference=language_preference,
        )
        ctx["uid"] = uid
        ctx["visitor_id"] = visitor_id
        try:
            model_summary = model_recs.model_summary(self.fetch_all)
        except Exception as exc:  # pragma: no cover - defensive
            self.logger.debug("model summary unavailable: %s", exc)
            model_summary = {}
        service_ready = False
        try:
            service_ready = bool(
                reco_service.is_configured(self.settings)
                and reco_service.health(self.settings)
            )
        except Exception:
            service_ready = False
        model_summary = {
            **model_summary,
            "service_ready": service_ready,
            "ready": bool(model_summary.get("ready")) or service_ready,
        }
        user_scores: dict[int, float] = {}
        similar_reader_count = 0
        similar_story_count = 0
        if uid:
            user_scores = self._model_user_scores(uid)
            if not user_scores and service_ready:
                try:
                    user_scores = reco_service.personalized_scores(
                        self.settings,
                        user_key=f"u{uid}",
                        country_code=country_code,
                        language=language_preference,
                        limit=300,
                    )
                except Exception:
                    user_scores = {}
            try:
                similar_reader_count = len(
                    model_recs.similar_reader_scores(self.fetch_all, uid)
                )
            except Exception:
                similar_reader_count = 0
            try:
                similar_reader_count = max(
                    similar_reader_count,
                    len(self._similar_reader_scores(uid, set())),
                )
            except Exception:
                pass
            recent = ctx.get("recent_book") or {}
            try:
                similar_story_count = len(
                    model_recs.similar_story_ids(
                        self.fetch_all, int(recent.get("book_id") or 0)
                    )
                ) if recent.get("book_id") else 0
            except Exception:
                similar_story_count = 0
            if not similar_story_count and recent.get("book_id") and service_ready:
                try:
                    similar_story_count = len(
                        reco_service.similar_scores(
                            self.settings,
                            int(recent.get("book_id") or 0),
                            limit=20,
                        )
                    )
                except Exception:
                    similar_story_count = 0
        stage = self._resolve_stage(
            ctx,
            model_summary=model_summary,
            user_scores=user_scores,
            similar_readers=similar_reader_count,
            similar_stories=similar_story_count,
        )
        active_sources = ["popular", "fresh", "country_trending", "regional_language"]
        if bool(ctx.get("has_behavior")):
            active_sources += ["behaviour", "search"]
        if ctx.get("genres") or ctx.get("tags"):
            active_sources += ["genre", "hashtags"]
        if user_scores or similar_reader_count:
            active_sources.append("lightfm")
        if similar_reader_count:
            active_sources.append("similar_readers")
        if similar_story_count:
            active_sources.append("similar_stories")
        return {
            "stage": stage,
            "next_stage": reco_pipeline.next_stage(stage["key"]),
            "stages": [
                {
                    "key": key,
                    "label": reco_pipeline.STAGE_LABELS[key],
                    "description": reco_pipeline.STAGE_DESCRIPTIONS[key],
                    "order": index + 1,
                }
                for index, key in enumerate(reco_pipeline.STAGE_ORDER)
            ],
            "thresholds": dict(reco_pipeline.THRESHOLDS),
            "sources": reco_pipeline.source_catalogue(),
            "active_sources": sorted(set(active_sources)),
            "model": {
                **model_summary,
                "user_in_model": bool(user_scores),
                "reader_neighbours": similar_reader_count,
                "story_neighbours": similar_story_count,
            },
            "country_code": country_code,
            "language": ctx.get("language_preference") or language_preference,
        }

    def reader_context(
        self,
        *,
        uid: int,
        visitor_id: str,
        country_code: str,
        language_preference: str,
    ) -> dict[str, Any]:
        genres: dict[str, float] = {}
        tags: dict[str, float] = {}
        search_terms: list[str] = []
        language_search_terms: list[Any] = []
        language_preferences: dict[str, float] = {}
        account_language = ""
        completed: set[int] = set()
        recent_book: dict[str, Any] | None = None
        engaged: dict[int, float] = {}
        authors: set[int] = set()
        hashtags: list[str] = []
        behaviour_stats: dict[str, int] = {}
        is_new_account = False

        if uid:
            account_created_at = 0.0
            try:
                account_rows = self._rows(
                    "SELECT created_at FROM app_users WHERE id=%s LIMIT 1",
                    (int(uid),),
                )
                if account_rows:
                    account_created_at = _timestamp(
                        _row_get(account_rows[0], "created_at"), 0
                    )
            except Exception as exc:
                self.logger.debug("account creation time unavailable: %s", exc)
            account_age_days = (
                max(0.0, (time.time() - account_created_at) / 86400.0)
                if account_created_at > 0
                else float("inf")
            )
            is_new_account = account_age_days <= NEW_ACCOUNT_ENGLISH_ONLY_DAYS
            try:
                genre_prefs, tag_prefs = reco_store.get_user_preferences(
                    uid,
                    fetch_all=self.fetch_all,
                    execute_write=self.execute_write,
                    use_sqlite=self.use_sqlite,
                    logger=self.logger,
                )
                for name, weight in genre_prefs.items():
                    genres[name] = genres.get(name, 0.0) + weight
                for name, weight in tag_prefs.items():
                    tags[name] = tags.get(name, 0.0) + weight
            except Exception as exc:
                self.logger.warning("reader preferences unavailable: %s", exc)
            preference_rows = self._rows(
                "SELECT prefs_json FROM user_preferences WHERE user_id=%s LIMIT 1",
                (uid,),
            )
            if preference_rows:
                try:
                    raw_preferences = _row_get(
                        preference_rows[0], "prefs_json", {}
                    )
                    account_preferences = (
                        json.loads(raw_preferences)
                        if isinstance(raw_preferences, str)
                        else raw_preferences
                    )
                    favourite_genres = account_preferences.get(
                        "favourite_genres",
                        account_preferences.get("favorite_genres", []),
                    )
                    if isinstance(favourite_genres, list):
                        for value in favourite_genres:
                            name = str(value).strip().casefold()
                            if name:
                                genres[name] = genres.get(name, 0.0) + 3.0
                    # The account's own language setting (saved from the
                    # preferences dialog) is an explicit choice. "en" is the
                    # default baseline, so only a non-English choice counts as
                    # a language preference here.
                    chosen_language = regional_config.normalize_language(
                        str(account_preferences.get("language") or "")
                    )
                    # Treat "en", "en-US", "english" and friends as the
                    # English baseline instead of a foreign language choice.
                    if chosen_language.startswith("en"):
                        chosen_language = "english"
                    if chosen_language not in {"", "english", "other"}:
                        account_language = chosen_language
                except (AttributeError, TypeError, ValueError) as exc:
                    self.logger.debug("account genre preferences skipped: %s", exc)
            try:
                completed = reco_store.completed_book_ids(uid, self.fetch_all)
            except Exception:
                completed = set()
            decay_half_life = max(
                1, int(self.config.get("time_decay_half_life_days") or 14)
            )
            for row in self._user_language_activity(uid):
                language = regional_config.normalize_language(
                    str(_row_get(row, "language", "") or "")
                )
                weight = _decayed_weight(
                    _as_float(_row_get(row, "weight")),
                    _row_get(row, "event_day", ""),
                    decay_half_life,
                )
                if language and weight > 0:
                    language_preferences[language] = (
                        language_preferences.get(language, 0.0) + weight
                    )
            for row in self._rows(
                "SELECT scope, term, searched_at, search_count FROM user_search_history "
                "WHERE user_id=%s ORDER BY searched_at DESC, id DESC LIMIT 200",
                (uid,),
            ):
                term = str(_row_get(row, "term") or "").strip().casefold()
                if term:
                    scope = str(_row_get(row, "scope") or "title").casefold()
                    if scope == "title":
                        search_terms.append(term)
                        language_search_terms.append(
                            (
                                term,
                                _row_get(row, "searched_at", ""),
                                _row_get(row, "search_count", 1),
                            )
                        )
                    elif scope == "language":
                        # The browser records the dominant language of actual
                        # title-search results, which also covers searches by
                        # author/title that do not contain a language keyword.
                        language_search_terms.append(
                            (
                                term,
                                _row_get(row, "searched_at", ""),
                                _row_get(row, "search_count", 1),
                            )
                        )
                    elif scope == "tag" and term not in hashtags:
                        search_terms.append(term)
                        # A hashtag search is a direct hashtag signal.
                        hashtags.append(term)
                        tags[term] = tags.get(term, 0.0) + 2.0
                    elif scope == "profile":
                        # Author searches remain ranking text signals, too.
                        search_terms.append(term)
            # Followed hashtags are an explicit taste signal, exactly like a
            # saved genre, so they weigh more than an incidental story tag.
            hashtags = self._followed_hashtags(uid)
            for name in hashtags:
                tags[name] = tags.get(name, 0.0) + 4.0
            behaviour_stats = self._behaviour_stats(uid)
            # Completions stored as reading events (not only library status)
            # are removed from the candidate pool as well.
            for row in self._rows(
                """
                SELECT DISTINCT book_id FROM user_reading_events
                WHERE user_id=%s AND book_id>0 AND event_type='completed'
                """,
                (uid,),
            ):
                try:
                    completed.add(int(_row_get(row, "book_id") or 0))
                except (TypeError, ValueError):
                    continue
            recent_book = self._recent_book("user_reading_events", "user_id", uid)
            authors = self._user_author_ids(uid)
            # Signed-in reading history, saves, likes and reviews are the
            # strongest genre signals. Without this a reader who finished an
            # English Sci-Fi story kept getting generic Drama recommendations.
            def _add_genre_row(row: Any, weight: float) -> None:
                if weight <= 0:
                    return
                primary = str(_row_get(row, "primary_genre") or "").strip().casefold()
                secondary = str(_row_get(row, "secondary_genre") or "").strip().casefold()
                legacy = str(_row_get(row, "genre") or "").strip().casefold()
                if primary:
                    genres[primary] = genres.get(primary, 0.0) + weight
                elif legacy:
                    genres[legacy] = genres.get(legacy, 0.0) + weight
                if secondary and secondary != primary:
                    genres[secondary] = genres.get(secondary, 0.0) + weight * 0.35

            try:
                for row in self._rows(
                    """
                    SELECT COALESCE(NULLIF(b.primary_genre, ''), NULLIF(b.genre, ''), '') AS primary_genre,
                           COALESCE(NULLIF(b.genre, ''), '') AS genre,
                           COALESCE(NULLIF(b.secondary_genre, ''), '') AS secondary_genre,
                           SUM(COALESCE(e.weight, 0)) AS weight
                    FROM user_reading_events e
                    JOIN books b ON b.id=e.book_id
                    WHERE e.user_id=%s AND e.book_id>0
                    GROUP BY b.primary_genre, b.genre, b.secondary_genre
                    """,
                    (int(uid),),
                ):
                    _add_genre_row(row, _as_float(_row_get(row, "weight")))
                for table, weight in (("library_entries", 4.0), ("book_likes", 3.0)):
                    for row in self._rows(
                        f"""
                        SELECT COALESCE(NULLIF(b.primary_genre, ''), NULLIF(b.genre, ''), '') AS primary_genre,
                               COALESCE(NULLIF(b.genre, ''), '') AS genre,
                               COALESCE(NULLIF(b.secondary_genre, ''), '') AS secondary_genre
                        FROM {table} t
                        JOIN books b ON b.id=t.book_id
                        WHERE t.user_id=%s AND t.book_id>0
                        """,
                        (int(uid),),
                    ):
                        _add_genre_row(row, weight)
                for row in self._rows(
                    """
                                            SELECT COALESCE(NULLIF(b.primary_genre, ''), NULLIF(b.genre, ''), '') AS primary_genre,
                               COALESCE(NULLIF(b.genre, ''), '') AS genre,
                               COALESCE(NULLIF(b.secondary_genre, ''), '') AS secondary_genre,
                               COUNT(*) AS c
                    FROM book_reviews r
                    JOIN books b ON b.id=r.book_id
                    WHERE r.user_id=%s AND r.book_id>0 AND COALESCE(r.rating, 0)>=4
                    GROUP BY b.primary_genre, b.genre, b.secondary_genre
                    """,
                    (int(uid),),
                ):
                    _add_genre_row(row, 3.0 * _as_float(_row_get(row, "c")))
                history_ids = [
                    int(_row_get(row, "book_id") or 0)
                    for row in self._rows(
                        "SELECT book_id FROM library_entries WHERE user_id=%s "
                        "UNION SELECT book_id FROM book_likes WHERE user_id=%s "
                        "UNION SELECT book_id FROM user_reading_events WHERE user_id=%s",
                        (int(uid), int(uid), int(uid)),
                    )
                ]
                for bid, names in self._tags([bid for bid in history_ids if bid > 0]).items():
                    for name in names:
                        tags[name] = tags.get(name, 0.0) + 1.0
            except Exception as exc:
                self.logger.debug("reader history genre signals skipped: %s", exc)

        # Language signals from the signed-in account itself. Old anonymous
        # browser history must not switch a fresh account out of the
        # English-only cold start.
        account_language_preferences = dict(language_preferences)
        account_language_search_counts = self._language_search_counts(
            list(language_search_terms)
        )

        if visitor_id:
            decay_half_life = max(
                1, int(self.config.get("time_decay_half_life_days") or 14)
            )
            for row in self._rows(
                """
                SELECT COALESCE(b.language, '') AS language,
                       SUM(e.weight) AS weight,
                       e.event_day AS event_day
                FROM visitor_reading_events e
                JOIN books b ON b.id=e.book_id
                WHERE e.visitor_id=%s AND e.book_id>0
                GROUP BY b.language, e.event_day
                """,
                (visitor_id,),
            ):
                language = regional_config.normalize_language(
                    str(_row_get(row, "language", "") or "")
                )
                weight = _decayed_weight(
                    _as_float(_row_get(row, "weight")),
                    _row_get(row, "event_day", ""),
                    decay_half_life,
                )
                if language and weight > 0:
                    language_preferences[language] = (
                        language_preferences.get(language, 0.0) + weight
                    )
            click_cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d")
            for row in self._rows(
                """
                SELECT COALESCE(b.language, '') AS language,
                       2.0 AS weight,
                       re.event_day AS event_day
                FROM recommendation_events re
                JOIN books b ON b.id=re.book_id
                WHERE re.visitor_id=%s AND re.user_id=0
                  AND re.event_type='click' AND re.book_id>0
                  AND re.event_day >= %s
                """,
                (visitor_id, click_cutoff),
            ):
                language = regional_config.normalize_language(
                    str(_row_get(row, "language", "") or "")
                )
                weight = _decayed_weight(
                    _as_float(_row_get(row, "weight")),
                    _row_get(row, "event_day", ""),
                    decay_half_life,
                )
                if language and weight > 0:
                    language_preferences[language] = (
                        language_preferences.get(language, 0.0) + weight
                    )
            for row in self._rows(
                "SELECT genre, SUM(weight) AS w FROM visitor_reading_events "
                "WHERE visitor_id=%s AND genre<>'' GROUP BY genre",
                (visitor_id,),
            ):
                name = str(_row_get(row, "genre") or "").strip()
                if name:
                    genres[name] = genres.get(name, 0.0) + _as_float(_row_get(row, "w"))
            for row in self._rows(
                "SELECT scope, term, searched_at FROM visitor_search_events "
                "WHERE visitor_id=%s ORDER BY searched_at DESC, id DESC LIMIT 200",
                (visitor_id,),
            ):
                term = str(_row_get(row, "term") or "").strip().casefold()
                if term:
                    scope = str(_row_get(row, "scope") or "title").casefold()
                    if scope == "title":
                        search_terms.append(term)
                        language_search_terms.append(
                            (term, _row_get(row, "searched_at", ""))
                        )
                    elif scope == "language":
                        language_search_terms.append(
                            (term, _row_get(row, "searched_at", ""))
                        )
                    else:
                        search_terms.append(term)
            if recent_book is None:
                recent_book = self._recent_visitor_book(visitor_id)
            if not behaviour_stats:
                behaviour_stats = self._behaviour_stats(0, visitor_id)

        if recent_book:
            source_id = int(recent_book.get("book_id") or 0)
            if source_id:
                engaged[source_id] = 1.0
                for row in self._rows(
                    "SELECT t.name FROM book_tags bt JOIN tags t ON t.id=bt.tag_id "
                    "WHERE bt.book_id=%s",
                    (source_id,),
                ):
                    name = str(_row_get(row, "name") or "").strip().casefold()
                    if name:
                        tags[name] = tags.get(name, 0.0) + 1.5

        # Preserve interaction-derived languages separately from static
        # account settings. New accounts start in English until a real search,
        # click, library, or reading event signals another language.
        activity_language_preferences = dict(language_preferences)
        normalized_preference = regional_config.normalize_language(
            language_preference
        )
        if normalized_preference:
            language_preferences[normalized_preference] = (
                language_preferences.get(normalized_preference, 0.0) + 2.0
            )
        if account_language:
            language_preferences[account_language] = (
                language_preferences.get(account_language, 0.0) + 2.0
            )
        # Searches are an explicit language signal, so each recent title search
        # in a non-English language adds affinity for it. Counting them (rather
        # than taking the newest one) lets repeated Sinhala searches outweigh a
        # mostly English history, the way YouTube shifts its home feed.
        language_search_counts = self._language_search_counts(
            language_search_terms
        )
        for language, count in language_search_counts.items():
            if not language or language == "english":
                continue
            language_preferences[language] = (
                language_preferences.get(language, 0.0)
                + LANGUAGE_SEARCH_WEIGHT * min(_as_float(count), 5.0)
            )
        # Search rows are newest first. The most recent clearly identified
        # language should guide the next home feed, including English searches
        # that switch an established non-English profile back toward English.
        search_language_value = next(iter(language_search_counts), "")
        # How much of every shelf belongs to the reader's own language. Ramps
        # with real reading/searching volume and is capped by LANGUAGE_MIX_CAP.
        # A fresh account starts English-only until the account itself shows
        # non-English intent. Anonymous visitor history on the same browser is
        # ignored for that decision.
        account_only_language = bool(uid and is_new_account)
        explicit_language = bool(
            account_language
            or (
                not account_only_language
                and normalized_preference not in {"", "english", "other"}
            )
        )
        language_share = language_mix_share(
            language_preferences,
            search_counts=language_search_counts,
            explicit=explicit_language,
        )
        behavior_language_preferences = (
            account_language_preferences
            if account_only_language
            else activity_language_preferences
        )
        behavior_language_search_counts = (
            account_language_search_counts
            if account_only_language
            else language_search_counts
        )
        has_language_activity = bool(
            any(
                (language := regional_config.normalize_language(str(name)))
                and language not in {"english", "other"}
                and _as_float(weight) >= LANGUAGE_ACTIVITY_WEIGHT_THRESHOLD
                for name, weight in behavior_language_preferences.items()
            )
            or any(
                (language := regional_config.normalize_language(str(name)))
                and language not in {"english", "other"}
                and _as_float(weight) >= LANGUAGE_SEARCH_STEPS
                for name, weight in behavior_language_search_counts.items()
            )
        )
        has_language_behavior = has_language_activity or explicit_language
        has_interaction_history = bool(
            genres
            or tags
            or search_terms
            or language_search_terms
            or completed
            or recent_book
            or engaged
            or any(_as_float(value) > 0 for value in behaviour_stats.values())
        )

        return {
            "uid": int(uid or 0),
            "is_new_account": bool(uid and is_new_account),
            "visitor_id": str(visitor_id or ""),
            "genres": genres,
            "tags": tags,
            "hashtags": list(dict.fromkeys(hashtags))[:20],
            "behaviour_stats": behaviour_stats,
            "languages": language_preferences,
            "authors": authors,
            "search_terms": list(dict.fromkeys(search_terms))[:15],
            "search_language": search_language_value,
            "language_search_counts": language_search_counts,
            "language_mix_share": language_share,
            "completed": completed,
            "recent_book": recent_book,
            "language_preference": (
                normalized_preference or account_language
            ),
            "country_code": country_code,
            # True once the reader has real signals. Country is only used to
            # seed cold-start discovery and does not become a saved preference.
            "has_behavior": bool(
                genres
                or tags
                or language_preferences
                or search_terms
                or completed
                or recent_book
            ),
            "has_interaction_history": has_interaction_history,
            # Separate from ``has_behavior`` so genre signals can personalize
            # ranking without treating a country as a permanent language choice.
            "has_language_behavior": has_language_behavior,
            "has_language_activity": has_language_activity,
        }

    def _user_author_ids(self, uid: int) -> set[int]:
        """Authors the reader already engaged with (click-model feature)."""
        if uid <= 0:
            return set()
        rows = self._rows(
            """
            SELECT DISTINCT b.user_id AS author_id
            FROM books b
            WHERE b.id IN (
                SELECT book_id FROM user_reading_events WHERE user_id=%s
                UNION SELECT book_id FROM library_entries WHERE user_id=%s
                UNION SELECT book_id FROM book_likes WHERE user_id=%s
            )
            """,
            (int(uid), int(uid), int(uid)),
        )
        authors: set[int] = set()
        for row in rows:
            author_id = int(_row_get(row, "author_id") or 0)
            if author_id > 0:
                authors.add(author_id)
        return authors

    def _recent_book(self, table: str, id_column: str, uid: int) -> dict[str, Any] | None:
        rows = self._rows(
            f"""
            SELECT e.book_id, b.user_id, b.title, COALESCE(b.language, '') AS language,
                   COALESCE(NULLIF(b.primary_genre, ''), b.genre, '') AS genre
            FROM {table} e JOIN books b ON b.id=e.book_id
            WHERE e.{id_column}=%s AND e.book_id>0 AND COALESCE(e.weight, 0)>=1
            ORDER BY e.id DESC LIMIT 1
            """,
            (uid,),
        )
        return rows[0] if rows else None

    def _recent_visitor_book(self, visitor_id: str) -> dict[str, Any] | None:
        rows = self._rows(
            """
            SELECT e.book_id, b.user_id, b.title, COALESCE(b.language, '') AS language,
                   COALESCE(NULLIF(b.primary_genre, ''), b.genre, '') AS genre
            FROM visitor_reading_events e JOIN books b ON b.id=e.book_id
            WHERE e.visitor_id=%s AND e.book_id>0 AND COALESCE(e.weight, 0)>=1
            ORDER BY e.id DESC LIMIT 1
            """,
            (visitor_id,),
        )
        return rows[0] if rows else None

    def _similar_reader_scores(
        self, uid: int, excluded_ids: set[int]
    ) -> dict[int, float]:
        if uid <= 0:
            return {}

        own_rows = self._rows(
            """
            SELECT book_id, SUM(weight) AS weight
            FROM user_reading_events
            WHERE user_id=%s AND book_id>0
            GROUP BY book_id
            ORDER BY SUM(weight) DESC
            LIMIT 100
            """,
            (uid,),
        )
        own = {
            int(_row_get(row, "book_id") or 0): max(0.0, _as_float(_row_get(row, "weight")))
            for row in own_rows
            if int(_row_get(row, "book_id") or 0) > 0
            and _as_float(_row_get(row, "weight")) > 0
        }
        if not own:
            return {}

        own_ids = tuple(own)
        placeholders = ",".join(["%s"] * len(own_ids))
        overlap_rows = self._rows(
            f"""
            SELECT user_id, book_id, SUM(weight) AS weight
            FROM user_reading_events
            WHERE user_id<>%s AND book_id IN ({placeholders})
            GROUP BY user_id, book_id
            HAVING SUM(weight)>0
            LIMIT 5000
            """,
            (uid, *own_ids),
        )
        overlaps: dict[int, dict[int, float]] = defaultdict(dict)
        for row in overlap_rows:
            peer_id = int(_row_get(row, "user_id") or 0)
            book_id = int(_row_get(row, "book_id") or 0)
            weight = max(0.0, _as_float(_row_get(row, "weight")))
            if peer_id > 0 and book_id in own and weight > 0:
                overlaps[peer_id][book_id] = weight

        # Live history overlap is the rule-based similarity. The nightly
        # LightFM job also publishes reader neighbours; they are merged below
        # so the advanced stage works even for a reader with one saved story.
        try:
            model_peers = model_recs.similar_reader_scores(self.fetch_all, uid)
        except Exception as exc:
            self.logger.debug("model similar readers unavailable: %s", exc)
            model_peers = {}
        peers = sorted(
            (
                peer_id for peer_id, books in overlaps.items()
                if len(books) >= 2
            ),
            key=lambda peer_id: sum(
                min(own[book_id], weight)
                for book_id, weight in overlaps[peer_id].items()
            ),
            reverse=True,
        )[:50]
        for peer_id in sorted(model_peers, key=model_peers.get, reverse=True):
            if peer_id not in peers:
                peers.append(peer_id)
            if len(peers) >= 100:
                break
        if not peers:
            return {}

        peer_placeholders = ",".join(["%s"] * len(peers))
        norm_rows = self._rows(
            f"""
            SELECT user_id, SUM(book_weight * book_weight) AS norm_sq
            FROM (
                SELECT user_id, book_id, SUM(weight) AS book_weight
                FROM user_reading_events
                WHERE user_id IN ({peer_placeholders}) AND book_id>0
                GROUP BY user_id, book_id
            ) peer_books
            GROUP BY user_id
            """,
            tuple(peers),
        )
        norms = {
            int(_row_get(row, "user_id") or 0): max(
                0.0, _as_float(_row_get(row, "norm_sq"))
            )
            for row in norm_rows
        }
        own_norm = math.sqrt(sum(weight * weight for weight in own.values()))
        if own_norm <= 0:
            return {}

        similarities: dict[int, float] = {}
        for peer_id in peers:
            peer_norm = math.sqrt(norms.get(peer_id, 0.0))
            if peer_norm <= 0:
                continue
            dot = sum(
                own[book_id] * weight
                for book_id, weight in overlaps[peer_id].items()
            )
            similarity = dot / (own_norm * peer_norm)
            if similarity > 0:
                similarities[peer_id] = similarity
        for peer_id, model_score in model_peers.items():
            if model_score > 0:
                similarities[peer_id] = max(
                    similarities.get(peer_id, 0.0), 0.8 * model_score
                )
        if not similarities:
            return {}

        peer_ids = tuple(similarities)
        peer_placeholders = ",".join(["%s"] * len(peer_ids))
        recommendation_rows = self._rows(
            f"""
            SELECT user_id, book_id, SUM(weight) AS weight
            FROM user_reading_events
            WHERE user_id IN ({peer_placeholders}) AND book_id>0
            GROUP BY user_id, book_id
            HAVING SUM(weight)>0
            LIMIT 10000
            """,
            peer_ids,
        )
        scores: dict[int, float] = defaultdict(float)
        for row in recommendation_rows:
            peer_id = int(_row_get(row, "user_id") or 0)
            book_id = int(_row_get(row, "book_id") or 0)
            weight = max(0.0, _as_float(_row_get(row, "weight")))
            if (
                book_id > 0
                and book_id not in own
                and book_id not in excluded_ids
                and weight > 0
            ):
                scores[book_id] += similarities.get(peer_id, 0.0) * math.log1p(weight)
        return dict(scores)

    # --------------------------------------------------------------- ranking
    def _score(
        self,
        candidates: list[dict],
        *,
        ctx: dict[str, Any],
        country_code: str,
        country_name: str,
        preferred_language: str,
        lfm_scores: dict[int, float],
        cold_start: bool = False,
        popularity_scores: dict[int, float] | None = None,
    ) -> list[dict[str, Any]]:
        weights = dict(
            self.config.get("ranking_weights") or regional_config.DEFAULT_RANKING_WEIGHTS
        )
        distribution = [
            (language, share)
            for language, share in regional_config.language_distribution(
                self.config,
                country_code,
                preferred_language,
                cold_start=cold_start,
            )
        ]
        available_languages = {
            regional_config.normalize_language(str(_row_get(book, "language") or ""))
            for book in candidates
        } - {""}
        if cold_start and regional_config.normalize_language(preferred_language) not in available_languages:
            distribution = regional_config.cold_start_distribution(
                self.config, "", country_code
            )
        available_distribution = [
            (language, share)
            for language, share in distribution
            if language in available_languages
        ]
        if available_distribution:
            available_total = sum(share for _language, share in available_distribution)
            distribution = [
                (language, share / available_total)
                for language, share in available_distribution
            ]
        elif available_languages:
            distribution = [
                (language, 1.0 / len(available_languages))
                for language in sorted(available_languages)
            ]
        language_share = {language: share for language, share in distribution}
        regional = self._regional_engagement(country_code, country_name)
        candidate_ids = [int(_row_get(book, "id") or 0) for book in candidates]
        tags_by_book = self._tags(candidate_ids)
        quality_scores = self._engagement_quality(candidate_ids)
        # Candidate generation stage: find books close to stories the reader
        # actually opened/saved/liked. This sparse TF-IDF implementation keeps
        # the backend self-contained and works without a model-training job.
        seed_weights: dict[int, float] = {}
        try:
            uid = int(ctx.get("uid") or 0)
            visitor_id = str(ctx.get("visitor_id") or "")
            if uid:
                for row in self._rows(
                    "SELECT book_id, SUM(weight) AS weight FROM user_reading_events "
                    "WHERE user_id=%s AND book_id>0 GROUP BY book_id "
                    "ORDER BY weight DESC LIMIT 30", (uid,)
                ):
                    bid = int(_row_get(row, "book_id") or 0)
                    seed_weights[bid] = max(0.1, _as_float(_row_get(row, "weight")))
                for table in ("library_entries", "book_likes"):
                    for row in self._rows(
                        f"SELECT book_id FROM {table} WHERE user_id=%s LIMIT 30", (uid,)
                    ):
                        bid = int(_row_get(row, "book_id") or 0)
                        if bid > 0:
                            seed_weights[bid] = max(seed_weights.get(bid, 0.0), 3.0)
                for sql, params, weight in (
                    (
                        "SELECT book_id FROM book_reviews WHERE user_id=%s AND rating>=4 "
                        "ORDER BY id DESC LIMIT 30", (uid,), 2.5,
                    ),
                    (
                        "SELECT book_id FROM chapter_comments WHERE user_id=%s "
                        "ORDER BY id DESC LIMIT 30", (uid,), 1.5,
                    ),
                ):
                    for row in self._rows(sql, params):
                        bid = int(_row_get(row, "book_id") or 0)
                        if bid > 0:
                            seed_weights[bid] = max(seed_weights.get(bid, 0.0), weight)
                for row in self._rows(
                    "SELECT book_id, SUM(CASE WHEN event_type='read' THEN 2.0 ELSE 1.0 END) AS weight "
                    "FROM recommendation_events WHERE user_id=%s AND event_type IN ('click', 'read') "
                    "GROUP BY book_id ORDER BY weight DESC LIMIT 30", (uid,)
                ):
                    bid = int(_row_get(row, "book_id") or 0)
                    if bid > 0:
                        seed_weights[bid] = max(
                            seed_weights.get(bid, 0.0), _as_float(_row_get(row, "weight"))
                        )
            elif visitor_id:
                for row in self._rows(
                    "SELECT book_id, SUM(weight) AS weight FROM visitor_reading_events "
                    "WHERE visitor_id=%s AND book_id>0 GROUP BY book_id "
                    "ORDER BY weight DESC LIMIT 30", (visitor_id,)
                ):
                    bid = int(_row_get(row, "book_id") or 0)
                    seed_weights[bid] = max(0.1, _as_float(_row_get(row, "weight")))
                for row in self._rows(
                    "SELECT book_id, SUM(CASE WHEN event_type='read' THEN 2.0 ELSE 1.0 END) AS weight "
                    "FROM recommendation_events WHERE visitor_id=%s AND event_type IN ('click', 'read') "
                    "GROUP BY book_id ORDER BY weight DESC LIMIT 30", (visitor_id,)
                ):
                    bid = int(_row_get(row, "book_id") or 0)
                    if bid > 0:
                        seed_weights[bid] = max(
                            seed_weights.get(bid, 0.0), _as_float(_row_get(row, "weight"))
                        )
        except Exception as exc:
            self.logger.debug("content recommendation history unavailable: %s", exc)
        recent_id = int((ctx.get("recent_book") or {}).get("book_id") or 0)
        if recent_id > 0:
            seed_weights[recent_id] = max(seed_weights.get(recent_id, 0.0), 2.0)
        seed_books: dict[int, Any] = {}
        missing_seed_ids = [bid for bid in seed_weights if bid not in set(candidate_ids)]
        for start in range(0, len(missing_seed_ids), 300):
            chunk = missing_seed_ids[start:start + 300]
            placeholders = ",".join(["%s"] * len(chunk))
            if not placeholders:
                continue
            for row in self._rows(
                "SELECT id, title, author, description, genre, primary_genre, "
                "secondary_genre FROM books WHERE id IN (" + placeholders + ")",
                tuple(chunk),
            ):
                seed_books[int(_row_get(row, "id") or 0)] = row
        seed_tag_ids = list(seed_books)
        for bid, names in self._tags(seed_tag_ids).items():
            tags_by_book[bid] = names

        def content_text(book: Any) -> str:
            bid = int(_row_get(book, "id") or 0)
            fields = [
                _row_get(book, "title"), _row_get(book, "author"),
                _row_get(book, "description"), _row_get(book, "genre"),
                _row_get(book, "primary_genre"), _row_get(book, "secondary_genre"),
                *sorted(tags_by_book.get(bid, set())),
            ]
            return " ".join(str(value or "") for value in fields)

        content_documents = {
            int(_row_get(book, "id") or 0): content_text(book) for book in candidates
        }
        content_documents.update({bid: content_text(book) for bid, book in seed_books.items()})
        content_scores = _tfidf_cosine_scores(content_documents, seed_weights)
        session_scores = self._session_association_scores(
            seed_weights, str(ctx.get("visitor_id") or "")
        )
        now = datetime.now(timezone.utc)
        boost_days = max(0, int(self.config.get("new_story_boost_days") or 0))
        boost = float(self.config.get("new_story_boost") or 0)
        search_terms = [
            str(term).strip().casefold()
            for term in (ctx.get("search_terms") or [])
            if str(term).strip()
        ][:15]
        # Searches express strong, recent intent. Let them guide about a
        # quarter of the active ranking while preserving the other sources.
        current_total = sum(max(0.0, _as_float(value)) for value in weights.values())
        current_search_weight = max(0.0, _as_float(weights.get("search")))
        if search_terms and current_search_weight > 0 and current_total > current_search_weight:
            target_search_weight = min(current_total * 0.25, current_total * 0.30)
            target_search_weight = max(current_search_weight, target_search_weight)
            other_total = current_total - current_search_weight
            if other_total > 0:
                scale = (current_total - target_search_weight) / other_total
                for name in list(weights):
                    if name != "search":
                        weights[name] = max(0.0, _as_float(weights[name])) * scale
                weights["search"] = target_search_weight
        search_term_weights = {
            term: max(0.5, 1.6 - (index * 0.08))
            for index, term in enumerate(search_terms)
        }
        genre_prefs = {
            str(name).strip().casefold(): float(weight)
            for name, weight in (ctx.get("genres") or {}).items()
            if str(name).strip()
        }
        tag_prefs = {
            str(name).strip().casefold(): float(weight)
            for name, weight in (ctx.get("tags") or {}).items()
            if str(name).strip()
        }
        language_prefs = {
            regional_config.normalize_language(str(name)): _as_float(weight)
            for name, weight in (ctx.get("languages") or {}).items()
            if str(name).strip()
        }
        # A language search ("tamil", "sinhala", ...) is an explicit language
        # preference, so it has to lift that language inside every shelf's
        # ranking - not only re-order the first couple of rows.
        search_language_pref = regional_config.normalize_language(
            str(ctx.get("search_language") or "")
        )
        if search_language_pref:
            # Scaled by how strongly the reader leans to that language, so one
            # stray search nudges the ranking while repeated searches dominate.
            search_share = _as_float(ctx.get("language_mix_share")) or 1.0
            language_prefs[search_language_pref] = (
                language_prefs.get(search_language_pref, 0.0)
                + 8.0 * search_share
            )
        # A search is a taste signal, not just a text match. Resolve each search
        # against the candidate catalogue and fold the genres/tags of matching
        # stories into the reader's affinity, so a search for "werewolf" lifts
        # Werewolves & Shifters everywhere instead of only stories whose title
        # contains the literal word (which used to leave every shelf unchanged).
        search_genre_weights: dict[str, float] = {}
        search_tag_weights: dict[str, float] = {}
        search_hits_by_book: dict[int, float] = {}
        if search_terms:
            for book in candidates:
                bid = int(_row_get(book, "id") or 0)
                if bid <= 0:
                    continue
                book_genre_names = {
                    str(_row_get(book, key) or "").strip().casefold()
                    for key in ("primary_genre", "secondary_genre", "genre")
                } - {""}
                book_tag_names = tags_by_book.get(bid, set())
                haystack = " ".join((
                    str(_row_get(book, "title") or ""),
                    str(_row_get(book, "author") or ""),
                    str(_row_get(book, "description") or ""),
                    str(_row_get(book, "language") or ""),
                    *book_genre_names,
                    *book_tag_names,
                )).casefold()
                hits = sum(
                    search_term_weights[term]
                    for term in search_terms
                    if _term_matches(term, haystack)
                )
                if not hits:
                    continue
                search_hits_by_book[bid] = hits
                for name in book_genre_names:
                    search_genre_weights[name] = search_genre_weights.get(name, 0.0) + hits
                for name in book_tag_names:
                    search_tag_weights[name] = search_tag_weights.get(name, 0.0) + 0.5 * hits
            if search_genre_weights:
                strongest = max(search_genre_weights.values()) or 1.0
                for name, weight in search_genre_weights.items():
                    genre_prefs[name] = genre_prefs.get(name, 0.0) + 6.0 * weight / strongest
            if search_tag_weights:
                strongest = max(search_tag_weights.values()) or 1.0
                for name, weight in search_tag_weights.items():
                    tag_prefs[name] = tag_prefs.get(name, 0.0) + 3.0 * weight / strongest
        max_genre_pref = max(genre_prefs.values(), default=1.0) or 1.0
        max_tag_pref = max(tag_prefs.values(), default=1.0) or 1.0
        max_language_pref = max(language_prefs.values(), default=1.0) or 1.0
        lfm_top = max(lfm_scores.values(), default=0.0) or 1.0
        source_genres: set[str] = set()
        source_tags: set[str] = set()
        source_language = ""
        source_id = 0
        source_book = ctx.get("recent_book")
        if source_book:
            source_id = int(source_book.get("book_id") or 0)
            source_language = str(source_book.get("language") or "").strip().casefold()
            source_genres = set()
            for raw_genre in (
                source_book.get("genre"),
                source_book.get("primary_genre"),
                source_book.get("secondary_genre"),
            ):
                value = str(raw_genre or "").strip().casefold()
                if not value:
                    continue
                source_genres.add(value)
                canonical = canonical_genre(value)
                if canonical:
                    source_genres.add(canonical.casefold())
            source_tags = tags_by_book.get(source_id, set())
            if source_id not in tags_by_book and source_id:
                source_tags = {
                    str(_row_get(row, "name") or "").strip().casefold()
                    for row in self._rows(
                        "SELECT t.name FROM tags t JOIN book_tags bt ON bt.tag_id=t.id WHERE bt.book_id=%s",
                        (source_id,),
                    )
                }

        components: dict[str, dict[int, float]] = {
            "regional": {}, "language": {}, "search": {}, "engagement": {},
            "freshness": {}, "genre": {}, "personalized": {}, "similar": {},
            "similar_readers": {}, "content": content_scores,
            "session": session_scores, "quality": {}, "new_writer": {},
        }
        # Advanced-stage collaborative signal: stories enjoyed by the reader's
        # nearest neighbours (live history overlap plus the trained LightFM
        # reader embeddings).
        reader_scores = {
            int(book_id): _as_float(score)
            for book_id, score in (ctx.get("similar_readers") or {}).items()
        }
        meta: dict[int, dict[str, Any]] = {}
        for book in candidates:
            bid = int(_row_get(book, "id") or 0)
            if bid <= 0:
                continue
            language = str(_row_get(book, "language") or "").strip().casefold()
            normalized_language = regional_config.normalize_language(language)
            primary_genre = str(
                _row_get(book, "primary_genre") or _row_get(book, "genre") or ""
            ).strip().casefold()
            secondary_genre = str(_row_get(book, "secondary_genre") or "").strip().casefold()
            legacy_genre = str(_row_get(book, "genre") or "").strip().casefold()
            genres: set[str] = set()
            for raw_genre in (
                _row_get(book, "primary_genre"),
                _row_get(book, "genre"),
                _row_get(book, "secondary_genre"),
            ):
                value = str(raw_genre or "").strip().casefold()
                if not value:
                    continue
                genres.add(value)
                canonical = canonical_genre(value)
                if canonical:
                    genres.add(canonical.casefold())
            if primary_genre not in genres and any(genres):
                # Legacy rows can hold the canonical genre only in `genre`.
                primary_genre = next(iter(genres))
            book_tags = tags_by_book.get(bid, set())
            genre_affinity = (
                genre_prefs.get(primary_genre, 0.0)
                + 0.35 * genre_prefs.get(secondary_genre, 0.0)
            ) / max_genre_pref
            genre_affinity = min(1.25, genre_affinity)
            tag_affinity = sum(tag_prefs.get(name, 0.0) for name in book_tags) / max_tag_pref
            language_affinity = language_prefs.get(normalized_language, 0.0) / max_language_pref
            search_hits = search_hits_by_book.get(bid, 0)
            freshness_at = _timestamp(_row_get(book, "created_at"), bid)
            age_days = max(0.0, (now.timestamp() - freshness_at) / 86400)
            freshness = max(0.0, 1.0 - min(age_days, 365.0) / 365.0)
            views = _as_float(_row_get(book, "view_count"))
            likes = _as_float(_row_get(book, "likes_count"))
            rating = _as_float(_row_get(book, "rating"))
            quality = quality_scores.get(bid, 0.0)
            author_age_days = 9999.0
            author_created = _row_get(book, "author_created_at")
            if author_created:
                author_ts = _timestamp(author_created, bid)
                if author_ts > 0:
                    author_age_days = max(0.0, (now.timestamp() - author_ts) / 86400)
            is_new_writer = bool(
                author_age_days <= NEW_WRITER_DAYS
                or (views < NEW_WRITER_MAX_VIEWS and age_days <= 120)
            )
            engagement = (
                1.2 * math.log1p(max(0.0, views))
                + 2.5 * math.log1p(max(0.0, likes))
                + rating
                + 3.2 * quality
            )
            components["regional"][bid] = regional.get(bid, 0.0)
            components["language"][bid] = max(
                language_share.get(normalized_language, 0.0),
                language_affinity,
            )
            components["search"][bid] = float(search_hits)
            # The nightly popularity table is the global "trending" baseline
            # from the WingSaga pipeline. It is an additive hint on top of the
            # live view/like counts, so shelves still react before the next job.
            popularity = (popularity_scores or {}).get(bid, 0.0)
            components["engagement"][bid] = engagement + 20.0 * max(0.0, popularity)
            components["quality"][bid] = quality
            components["new_writer"][bid] = 1.0 if is_new_writer else 0.0
            components["freshness"][bid] = freshness + (
                boost if boost_days and age_days <= boost_days else 0.0
            )
            components["genre"][bid] = genre_affinity
            components["similar_readers"][bid] = reader_scores.get(bid, 0.0)
            heuristic_personal = (
                0.35 * genre_affinity
                + 0.25 * tag_affinity
                + 0.20 * min(1.0, search_hits / 3.0)
                + 0.20 * language_affinity
            )
            if lfm_scores:
                # Keep the collaborative signal, but leave room for the
                # reader's live behaviour (searches, reads, saves) to reorder
                # shelves between model retrains.
                components["personalized"][bid] = (
                    0.8 * (lfm_scores.get(bid, 0.0) / lfm_top)
                    + 0.2 * heuristic_personal
                )
            else:
                components["personalized"][bid] = heuristic_personal
            similar = 0.0
            # Precomputed item embeddings from the nightly model are a much
            # stronger "more like this" signal than shared genres alone.
            if bid in (ctx.get("model_similar") or ()):
                similar += 1.0
            if source_id and bid != source_id:
                if source_genres.intersection(genres):
                    similar += 0.45
                if source_language and source_language == language:
                    similar += 0.2
                if source_tags and book_tags:
                    similar += 0.25 * min(1.0, len(source_tags & book_tags) / max(len(source_tags), 1))
                if source_book and _row_get(book, "user_id") == _row_get(source_book, "user_id"):
                    similar += 0.1
            components["similar"][bid] = similar
            meta[bid] = {
                "book": book,
                "language": normalized_language,
                "genres": genres,
                "tags": book_tags,
                "tag_affinity": tag_affinity,
                "age_days": age_days,
                "country_author": str(_row_get(book, "author_country") or "").strip(),
                # Item half of the learned click-model feature row.
                "author": int(_row_get(book, "user_id") or 0),
                "views": views,
                "likes": likes,
                "rating": rating,
                "quality": quality,
                "new_writer": is_new_writer,
            }

        normalized = {name: _normalize(values) for name, values in components.items()}
        # Signed-in readers are ranked by the trained click model (the port of
        # the reference ``predict_proba`` pipeline). Guests and readers without
        # a published model keep the heuristic ordering.
        click_payload = getattr(self, "_click_payload", None)
        click_profile: dict[str, Any] | None = None
        if click_payload:
            click_profile = click_model.reader_profile(
                genres=genre_prefs,
                tags=tag_prefs,
                languages=language_prefs,
                authors=ctx.get("authors") or (),
                search_terms=search_terms,
            )
        click_popularity_max = _as_float(click_payload.get("popularity_max")) if click_payload else 0.0
        weight_total = sum(float(value) for value in weights.values()) or 1.0
        # Candidate pool: every source contributes, duplicate stories are stored
        # once, and the fused score is the weighted source sum. Advanced
        # readers give a share of the collaborative component to neighbours.
        pool = reco_pipeline.CandidatePool()
        personalized_source = "lightfm" if lfm_scores else "behaviour"
        personalized_weight = float(weights.get("personalized", 0.0))
        reader_share = reco_pipeline.SIMILAR_READER_SHARE
        for bid in meta:
            base = normalized["personalized"].get(bid, 0.0)
            neighbour = normalized.get("similar_readers", {}).get(bid, 0.0)
            if neighbour > 0 and reader_share > 0:
                pool.add(bid, personalized_source, base * (1.0 - reader_share), personalized_weight)
                pool.add(bid, "similar_readers", neighbour, personalized_weight * reader_share)
            else:
                pool.add(bid, personalized_source, base, personalized_weight)
        for name, values in normalized.items():
            if name in {"personalized", "similar_readers"}:
                continue
            source = reco_pipeline.COMPONENT_SOURCES.get(name, name)
            weight = float(weights.get(name, 0.0))
            if weight <= 0:
                # Sources outside the configured ranking weights still explain
                # why a story is shown (for example item-embedding neighbours).
                for bid, value in values.items():
                    pool.note(bid, source, value)
                continue
            for bid, value in values.items():
                pool.add(bid, source, value, weight)
        fused, provenance, pipeline_stats = pool.fuse()
        self._pipeline_stats = pipeline_stats
        ranked: list[dict[str, Any]] = []
        for bid, info in meta.items():
            score = fused.get(bid, 0.0)
            # The reader's learned genres/likes must clearly lead the top of
            # the feed, not only add a tiny fraction to the fused score.
            if genre_prefs:
                # Make a reader's strongest genres visibly lead the feed.
                # Before this, engagement/freshness could outvote genre by a
                # wide margin and reading a Horror story left Horror at 0.
                score += 0.55 * normalized["genre"].get(bid, 0.0)
            if info.get("new_writer"):
                score += 0.055
            source_scores = dict(provenance.get(bid, {}))
            if info.get("tag_affinity", 0.0) > 0:
                source_scores["hashtags"] = max(
                    source_scores.get("hashtags", 0.0),
                    float(info["tag_affinity"]),
                )
            sources = reco_pipeline.top_sources(source_scores)
            # Small author-country bonus is a cold-start assist only.
            author_country = info["country_author"].casefold()
            if author_country and country_name and author_country == country_name.casefold():
                score += 0.04
            click_probability = 0.0
            if click_profile is not None:
                features = click_model.build_features(
                    click_profile,
                    {
                        "genres": info["genres"],
                        "tags": info["tags"],
                        "language": info["language"],
                        "author": info["author"],
                        "views": info["views"],
                        "likes": info["likes"],
                        "rating": info["rating"],
                        "age_days": info["age_days"],
                    },
                    popularity_max=click_popularity_max,
                )
                click_probability = click_model.predict_proba(click_payload, features)
                # The model leads; the heuristic keeps the collaborative,
                # regional and freshness hints the click features cannot see.
                heuristic = min(1.0, max(0.0, score / weight_total))
                score = (
                    click_model.MODEL_WEIGHT * click_probability
                    + (1.0 - click_model.MODEL_WEIGHT) * heuristic
                )
            ranked.append({
                "id": bid,
                "score": score,
                "click_probability": click_probability,
                "book": info["book"],
                "language": info["language"],
                "genres": info["genres"],
                "tags": info["tags"],
                "age_days": info["age_days"],
                "quality": info.get("quality", 0.0),
                "new_writer": bool(info.get("new_writer")),
                "sources": sources,
                "source_scores": {
                    name: round(value, 4) for name, value in source_scores.items()
                },
                "components": {name: values.get(bid, 0.0) for name, values in normalized.items()},
            })
        ranked.sort(key=lambda item: item["score"], reverse=True)
        return ranked

    def _card(self, book: Any) -> dict[str, Any]:
        raw_primary = _row_get(book, "primary_genre") or _row_get(book, "genre") or ""
        raw_secondary = _row_get(book, "secondary_genre") or ""
        language = str(_row_get(book, "language") or "").strip()
        normalized_language = regional_config.normalize_language(language)
        return {
            "id": _row_get(book, "id"),
            "user_id": _row_get(book, "user_id"),
            "author_user_id": _row_get(book, "user_id"),
            "title": _row_get(book, "title") or "",
            "author": _row_get(book, "author") or "",
            "description": str(_row_get(book, "description") or "")[:240],
            "cover_path": _row_get(book, "cover_path") or "",
            "accent_hex": _row_get(book, "accent_hex") or "#6C63FF",
            "section_name": _row_get(book, "section_name") or "featured",
            "status_text": _row_get(book, "status_text") or "",
            "rating": _as_float(_row_get(book, "rating")),
            "genre": canonical_genre(raw_primary) or raw_primary,
            "primary_genre": canonical_genre(raw_primary) or raw_primary,
            "secondary_genre": canonical_genre(raw_secondary) or raw_secondary,
            "is_completed": bool(int(_row_get(book, "is_completed") or 0)),
            "cta_label": "Read",
            "likes_count": int(_as_float(_row_get(book, "likes_count"))),
            "view_count": int(_as_float(_row_get(book, "view_count"))),
            "audience": _row_get(book, "audience") or "All Ages",
            "language": normalized_language or language,
            "language_label": language_label(normalized_language) if normalized_language else "",
            "author_country": _row_get(book, "author_country") or "",
        }

    def _search_language_group(self) -> set[str]:
        """The exact non-English language identified by the latest search."""
        language = regional_config.normalize_language(self._search_language)
        return {language} if language and language not in {"english", "other"} else set()

    def _pick(
        self,
        ranked: list[dict[str, Any]],
        *,
        limit: int,
        predicate=None,
        author_limit: int = 3,
        exclude_ids: set[int] | None = None,
        language_mix: bool = True,
    ) -> list[dict[str, Any]]:
        if limit <= 0:
            return []
        items: list[dict[str, Any]] = []
        author_counts: dict[str, int] = {}
        seen = set(exclude_ids or set())

        def append_from(entries: list[dict[str, Any]], amount: int) -> None:
            for entry in entries:
                if len(items) >= limit or amount <= 0:
                    break
                try:
                    bid = int(entry.get("id") or 0)
                except (TypeError, ValueError):
                    continue
                if bid <= 0 or bid in seen:
                    continue
                book = entry["book"]
                if not str(_row_get(book, "title") or "").strip():
                    continue
                author = str(_row_get(book, "user_id") or "")
                if author_counts.get(author, 0) >= author_limit:
                    continue
                author_counts[author] = author_counts.get(author, 0) + 1
                seen.add(bid)
                item = self._card(book)
                item["recommendation_score"] = round(float(entry["score"]), 4)
                item["click_probability"] = round(
                    float(entry.get("click_probability") or 0.0), 4
                )
                item["sources"] = list(entry.get("sources") or [])
                item["source_scores"] = dict(entry.get("source_scores") or {})
                items.append(item)
                amount -= 1

        eligible = [
            entry for entry in ranked if not predicate or predicate(entry)
        ]
        preferred_languages: set[str] = set()
        if language_mix:
            if self._search_language:
                preferred_languages |= self._search_language_group()
            preferred_languages |= self._reader_languages
        if preferred_languages:
            # Keep English at 65%; reserve the remaining 35% for the reader's
            # active non-English languages. Final per-row balancing applies
            # their individual decayed language weights.
            preferred_share = self._preferred_language_share(preferred_languages)
            preferred_target = int(round(limit * preferred_share))
            if preferred_share > 0 and preferred_target > 0:
                preferred = [
                    entry for entry in eligible
                    if entry.get("language") in preferred_languages
                ]
                # Prefer the latest exact language search for ranking order.
                # It does not change the equal language quotas applied later.
                if self._search_language:
                    primary = self._search_language
                    preferred = (
                        [entry for entry in preferred if entry.get("language") == primary]
                        + [entry for entry in preferred if entry.get("language") != primary]
                    )
                english = [
                    entry for entry in eligible if entry.get("language") == "english"
                ]
                other = [
                    entry for entry in eligible
                    if entry.get("language") not in preferred_languages | {"english"}
                ]
                append_from(preferred, preferred_target)
                append_from(english, limit - preferred_target)
                append_from(preferred, limit - len(items))
                append_from(english, limit - len(items))
                append_from(other, limit - len(items))
                return items

        for entry in eligible:
            if len(items) >= limit:
                break
            try:
                bid = int(entry.get("id") or 0)
            except (TypeError, ValueError):
                continue
            if bid <= 0:
                continue
            if bid in seen:
                continue
            book = entry["book"]
            if not str(_row_get(book, "title") or "").strip():
                continue
            author = str(_row_get(book, "user_id") or "")
            if author_counts.get(author, 0) >= author_limit:
                continue
            author_counts[author] = author_counts.get(author, 0) + 1
            seen.add(bid)
            item = self._card(book)
            item["recommendation_score"] = round(float(entry["score"]), 4)
            item["click_probability"] = round(
                float(entry.get("click_probability") or 0.0), 4
            )
            item["sources"] = list(entry.get("sources") or [])
            item["source_scores"] = dict(entry.get("source_scores") or {})
            items.append(item)
            if len(items) >= limit:
                break
        return items

    def _pick_india_blend(
        self,
        ranked: list[dict[str, Any]],
        *,
        limit: int,
        author_limit: int,
        exclude_ids: set[int],
    ) -> list[dict[str, Any]]:
        """Pick an India mix with weighted quotas and fill from available pools."""
        shares = {"english": 0.60, "hindi": 0.30, "other": 0.10}
        quotas = {language: int(limit * share) for language, share in shares.items()}
        remainders = {
            language: limit * share - quotas[language]
            for language, share in shares.items()
        }
        for language in sorted(shares, key=remainders.get, reverse=True)[
            :limit - sum(quotas.values())
        ]:
            quotas[language] += 1

        other_available = any(
            regional_config.normalize_language(entry.get("language", "")) in INDIA_OTHER_LANGUAGES
            and int(entry.get("id") or 0) not in exclude_ids
            for entry in ranked
        )
        if limit >= 6 and other_available and quotas["other"] == 0:
            quotas["other"] = 1
            if quotas["english"] > 1:
                quotas["english"] -= 1
            else:
                quotas["hindi"] -= 1

        selected: list[dict[str, Any]] = []
        seen = set(exclude_ids)

        def take(pool: str, amount: int) -> None:
            if amount <= 0:
                return
            if pool == "english":
                predicate = lambda entry: entry.get("language") == "english"
            elif pool == "hindi":
                predicate = lambda entry: entry.get("language") == "hindi"
            else:
                predicate = lambda entry: regional_config.normalize_language(
                    entry.get("language", "")
                ) in INDIA_OTHER_LANGUAGES
            items = self._pick(
                ranked,
                limit=amount,
                predicate=predicate,
                author_limit=author_limit,
                exclude_ids=seen,
            )
            selected.extend(items)
            seen.update(int(item["id"]) for item in items)

        for pool in ("english", "hindi", "other"):
            take(pool, quotas[pool])
        for pool in ("english", "hindi", "other"):
            take(pool, limit - len(selected))
        if len(selected) < limit:
            extra = self._pick(
                ranked,
                limit=limit - len(selected),
                author_limit=author_limit,
                exclude_ids=seen,
            )
            selected.extend(extra)
            seen.update(int(item["id"]) for item in extra)
        return selected[:limit]

    @staticmethod
    def _diversify_by_genre(ranked: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Round-robin genre queues so cold-start shelves introduce more than one genre."""
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for entry in ranked:
            book = entry.get("book") or {}
            genre = str(
                _row_get(book, "primary_genre")
                or _row_get(book, "genre")
                or "more"
            ).strip().casefold()
            groups[genre].append(entry)

        queues = [list(entries) for entries in groups.values()]
        diversified: list[dict[str, Any]] = []
        while queues:
            for queue in list(queues):
                if not queue:
                    queues.remove(queue)
                    continue
                diversified.append(queue.pop(0))
        return diversified

    def _prepare_click_model(self, uid: int) -> None:
        """Load the trained click model for a signed-in reader once per feed."""
        self._click_payload = None
        if uid <= 0:
            return
        try:
            self._click_payload = click_model.load_model(
                self.fetch_all, self.execute_write, self.use_sqlite, self.logger
            )
        except Exception as exc:
            self.logger.debug("click model unavailable: %s", exc)

    # -------------------------------------------------------------- sections
    def build_sections(
        self,
        *,
        uid: int = 0,
        visitor_id: str = "",
        country_code: str = "",
        country_name: str = "",
        language_preference: str = "",
        limit: int = 15,
        book_id: int | None = None,
        exposure_history: list[dict[str, Any]] | None = None,
        feed_session_id: str = "",
        exposure_window_hours: int = 24,
    ) -> dict[str, Any]:
        reco_store.ensure_tables(self.fetch_all, self.execute_write, self.use_sqlite, self.logger)
        visitor_store.ensure_tables(self.execute_write, self.use_sqlite, self.logger)
        ctx = self.reader_context(
            uid=uid,
            visitor_id=visitor_id,
            country_code=country_code,
            language_preference=language_preference,
        )
        if book_id:
            source_rows = self._rows(
                "SELECT id AS book_id, id, user_id, title, author, description, "
                "genre, COALESCE(NULLIF(primary_genre, ''), genre) AS primary_genre, "
                "COALESCE(NULLIF(secondary_genre, ''), '') AS secondary_genre, "
                "COALESCE(language, '') AS language FROM books WHERE id=%s LIMIT 1",
                (int(book_id),),
            )
            if source_rows:
                # On a story page, item-to-item similarity should follow the
                # story currently being viewed, ahead of the reader's last read.
                ctx["recent_book"] = source_rows[0]
        self._search_language = str(ctx.get("search_language") or "")
        self._reader_languages = self._reader_language_group(
            ctx.get("languages") or {}
        )
        self._language_weights = dict(ctx.get("languages") or {})
        self._language_mix_share = _as_float(ctx.get("language_mix_share"))
        self._prepare_click_model(uid)
        ranking_language = (
            self._search_language
            or ctx.get("language_preference")
            or language_preference
        )
        has_behavior = bool(ctx.get("has_behavior"))
        language_behavior = self._has_language_behavior(ctx)
        self._cold_start_english_only = not language_behavior
        english_only_new_user = self._english_only_for_reader(ctx)
        home_language_mix = (
            {"english": 1.0}
            if english_only_new_user
            else self._home_language_mix(ctx)
        )
        # Optional local Ollama expansion of the reader's current taste. It is a
        # small hint on top of the normal signals and is skipped for cold-start
        # readers; an unreachable model leaves the ranking unchanged.
        ollama_used = False
        if (
            (ctx.get("genres") or ctx.get("tags") or ctx.get("search_terms"))
            and reco_service.is_configured(self.settings)
            and reco_service.health(self.settings)
        ):
            expansion = reco_service.expand_interests(
                self.settings,
                genres=list(ctx.get("genres") or {}),
                tags=list(ctx.get("tags") or {}),
                searches=list(ctx.get("search_terms") or []),
                country_code=country_code,
                language=language_preference,
            )
            if expansion.get("genres") or expansion.get("tags"):
                genre_seed = max((ctx.get("genres") or {}).values(), default=1.0) or 1.0
                tag_seed = max((ctx.get("tags") or {}).values(), default=1.0) or 1.0
                for name in expansion.get("genres") or []:
                    ctx["genres"][name] = ctx["genres"].get(name, 0.0) + 0.6 * genre_seed
                for name in expansion.get("tags") or []:
                    ctx["tags"][name] = ctx["tags"].get(name, 0.0) + 0.6 * tag_seed
                ollama_used = True
        excluded = set(ctx.get("completed") or set())
        if book_id:
            excluded.add(int(book_id))
        candidates = self._candidates(
            uid,
            excluded,
            limit=1200,
            english_only=english_only_new_user,
        )
        fallback_distribution: list[tuple[str, float]] = []
        if english_only_new_user:
            candidates = [
                book for book in candidates
                if _verified_story_language(_row_get(book, "language")) == "english"
            ]
            if not candidates:
                # No English stories are public yet. Show the stories that do
                # exist instead of returning an empty homepage.
                english_only_new_user = False
                self._cold_start_english_only = False
                candidates = self._candidates(
                    uid,
                    excluded,
                    limit=1200,
                    english_only=False,
                )
                lang_counts: dict[str, int] = {}
                for book in candidates:
                    lang = _verified_story_language(_row_get(book, "language")) or "other"
                    if lang in {"", "other"}:
                        continue
                    lang_counts[lang] = lang_counts.get(lang, 0) + 1
                total_lang = sum(lang_counts.values()) or 1
                top_langs = sorted(
                    lang_counts.items(), key=lambda item: item[1], reverse=True
                )[:3]
                fallback_distribution = [
                    (lang, round(count / total_lang, 4))
                    for lang, count in top_langs
                ]
                home_language_mix = {
                    lang: round(count / total_lang, 4)
                    for lang, count in top_langs
                }
        candidates, exposure_fallback_level = self._exclude_recent_exposures(
            candidates,
            exposure_history or [],
            feed_session_id,
            exposure_window_hours,
            minimum_pool=300,
        )
        verified_english_inventory = sum(
            _verified_story_language(_row_get(book, "language")) == "english"
            for book in candidates
        )
        if exposure_fallback_level:
            self.logger.info(
                "recommendation exposures relaxed level=%s candidates=%s",
                exposure_fallback_level,
                len(candidates),
            )
        if not candidates:
            return {
                "sections": [],
                "ranked_ids": [],
                "country": country_name,
                "country_code": country_code,
                "personalized": False,
                "english_only_new_user": english_only_new_user,
                "language_mix": home_language_mix,
                "exposure_fallback_level": exposure_fallback_level,
                "quota_shortages": [{
                    "section": "feed",
                    "requested": limit,
                    "delivered": 0,
                    "required_english": (
                        limit if english_only_new_user else _english_quota(limit)
                    ),
                    "delivered_english": 0,
                    "short_by": (
                        limit if english_only_new_user else _english_quota(limit)
                    ),
                    "reason": "no_verified_english_inventory",
                }],
            }

        lfm_scores: dict[int, float] = {}
        user_key = f"u{uid}" if uid else (f"v{visitor_id}" if visitor_id else "")
        if user_key and reco_service.is_configured(self.settings) and reco_service.health(self.settings):
            lfm_scores = reco_service.personalized_scores(
                self.settings,
                user_key=user_key,
                country_code=country_code,
                language=ranking_language,
                limit=min(500, len(candidates)),
            )
        # The in-database nightly model leads; the microservice stays as an
        # additional collaborative signal when it is configured.
        ranked_model_scores = self._model_user_scores(uid)
        # Popular stories are a global source, so they also seed the first
        # visit and guest shelves (not only signed-in readers).
        popularity_scores = self._model_popularity()
        lfm_scores = self._merge_model_scores(lfm_scores, ranked_model_scores)
        self._attach_model_similar(ctx, uid)
        # Compute the advanced reader-neighbour signal once and reuse it both
        # in the main ranking and in the "readers like you" shelf.
        if uid:
            ctx["similar_readers"] = self._similar_reader_scores(uid, excluded)
        try:
            model_summary = model_recs.model_summary(self.fetch_all)
        except Exception as exc:
            self.logger.debug("model summary unavailable: %s", exc)
            model_summary = {}
        try:
            service_ready = bool(lfm_scores) or (
                reco_service.is_configured(self.settings)
                and reco_service.health(self.settings)
            )
        except Exception:
            service_ready = bool(lfm_scores)
        model_summary = {
            **model_summary,
            "service_ready": service_ready,
            "ready": bool(model_summary.get("ready")) or service_ready,
        }
        self._resolve_stage(
            ctx,
            model_summary=model_summary,
            # A trained internal LightFM service also proves the ML stage even
            # when the in-database nightly job has not published yet.
            user_scores=ranked_model_scores or lfm_scores,
            similar_readers=len(ctx.get("similar_readers") or {}),
            similar_stories=len(ctx.get("model_similar") or ()),
        )

        ranked = self._score(
            candidates,
            ctx=ctx,
            country_code=country_code,
            country_name=country_name,
            preferred_language=ranking_language,
            lfm_scores=lfm_scores,
            cold_start=self._cold_start_english_only,
            popularity_scores=popularity_scores,
        )
        enabled = self.config.get("sections") or {}
        author_limit = max(1, int(self.config.get("diversity_author_limit") or 3))
        personalized = bool(uid or visitor_id) and bool(
            ctx.get("genres")
            or ctx.get("tags")
            or ctx.get("languages")
            or ctx.get("search_terms")
        )
        sections: list[dict[str, Any]] = []
        used_story_ids: set[int] = set()

        country_tokens = {
            token.casefold()
            for token in (country_code, country_name)
            if str(token or "").strip()
        }

        def regional_score(entry: dict[str, Any]) -> float:
            components = entry["components"]
            author_country = str(
                _row_get(entry.get("book") or {}, "author_country") or ""
            ).strip().casefold()
            author_match = float(author_country in country_tokens)
            return (
                components.get("regional", 0.0) * 0.55
                + components.get("language", 0.0) * 0.25
                + author_match * 0.15
                + components.get("engagement", 0.0) * 0.05
            )

        def global_trending_score(entry: dict[str, Any]) -> float:
            components = entry["components"]
            return (
                components.get("engagement", 0.0) * 0.85
                + components.get("freshness", 0.0) * 0.15
            )

        distribution = (
            [("english", 1.0)]
            if english_only_new_user
            else (
                fallback_distribution
                or regional_config.language_distribution(
                    self.config,
                    country_code,
                    ranking_language,
                    cold_start=self._cold_start_english_only,
                )
            )
        )
        language_requests: list[tuple[str, float]] = []
        india_blended_enabled = (
            country_code.upper() == "IN" and bool(enabled.get("popular_language", True))
        )
        if country_code.upper() == "IN":
            shares = dict(distribution)
            language_requests = [
                ("hindi", shares.get("hindi", 0.30)),
                ("english", shares.get("english", 0.60)),
            ]
        else:
            for language, share in distribution:
                normalized_language = regional_config.normalize_language(language)
                if normalized_language in {"", "other"}:
                    continue
                if any(existing == normalized_language for existing, _ in language_requests):
                    continue
                language_requests.append((normalized_language, share))
                if len(language_requests) >= 3:
                    break

        # The extra first-visit shelves only exist for readers without
        # behaviour, so returning readers keep the same row sizing.
        cold_start_sections = (
            int(bool(enabled.get("global_popular_english", True)))
            + int(bool(enabled.get("new_rising", True)))
            if not has_behavior else 0
        )
        planned_sections = (
            int(bool(enabled.get("trending_country", True)))
            + int(bool(enabled.get("trending_global", True)))
            + int(bool(enabled.get("for_you", True)))
            + int(bool(enabled.get("because_you_read", True)) and int(bool(ctx.get("recent_book"))))
            + int(bool(enabled.get("readers_like_you", True)))
            + (len(language_requests) if enabled.get("popular_language", True) else 0)
            + int(india_blended_enabled)
            + int(bool(enabled.get("recently_published", True)))
            + int(bool(enabled.get("discover", True)))
            + cold_start_sections
        )
        requested_section_limit = max(1, min(int(limit or 1), 15))
        section_limit = (
            requested_section_limit
            if requested_section_limit == 15
            else max(
                1,
                min(
                    requested_section_limit,
                    len(ranked) // max(1, planned_sections),
                ),
            )
        )
        ranked_by_score = sorted(ranked, key=lambda entry: entry["score"], reverse=True)
        india_blended_items: list[dict[str, Any]] = []
        country_languages = {
            language for language, _share in distribution
            if language not in {"", "other"}
        }

        def country_relevant(entry: dict[str, Any]) -> bool:
            # Keep a country shelf to the languages configured for that
            # country, so e.g. a Sinhala story does not rank as
            # "Trending in India". Blank language is treated as unknown and
            # stays eligible; regions without a configured mix fall back to
            # all languages.
            if not country_languages:
                return True
            language = entry.get("language") or ""
            return language in country_languages or language == ""

        if enabled.get("trending_country", True):
            regional_ranked = sorted(ranked, key=regional_score, reverse=True)
            title = f"Trending in {country_name}" if country_name else "Trending across Wingsaga"

            items = self._pick(
                regional_ranked,
                limit=section_limit,
                predicate=lambda entry: country_relevant(entry)
                and entry["components"].get("regional", 0.0) > 0,
                author_limit=author_limit,
                exclude_ids=used_story_ids,
            )
            if len(items) < section_limit:
                item_ids = {int(item["id"]) for item in items}
                items.extend(self._pick(
                    regional_ranked,
                    limit=section_limit - len(items),
                    predicate=country_relevant,
                    author_limit=max(author_limit, section_limit),
                    exclude_ids=used_story_ids | item_ids,
                ))
            if len(items) < section_limit:
                item_ids = {int(item["id"]) for item in items}
                items.extend(self._pick(
                    regional_ranked,
                    limit=section_limit - len(items),
                    predicate=country_relevant,
                    author_limit=max(author_limit, section_limit),
                    exclude_ids=used_story_ids | item_ids,
                ))
            if items:
                used_story_ids.update(int(item["id"]) for item in items)
                sections.append({
                    "key": "trending_country",
                    "title": title,
                    "subtitle": (
                        f"Stories readers in {country_name} are opening most"
                        if country_name else "Popular on Wingsaga right now"
                    ),
                    "source": "region",
                    "items": items,
                })

        if india_blended_enabled:
            india_blended_items = self._pick(
                ranked_by_score,
                limit=section_limit,
                predicate=country_relevant,
                author_limit=author_limit,
                exclude_ids=used_story_ids,
            )
            used_story_ids.update(int(item["id"]) for item in india_blended_items)

        if enabled.get("global_popular_english", True) and not has_behavior:
            # Keep a dedicated English global shelf available alongside the
            # reader's country-based language discovery.
            english_ranked = sorted(
                ranked,
                key=lambda entry: (
                    entry["components"].get("engagement", 0.0) * 0.75
                    + entry["components"].get("freshness", 0.0) * 0.15
                    + entry["components"].get("language", 0.0) * 0.10
                ),
                reverse=True,
            )
            english_ranked = self._diversify_by_genre(english_ranked)
            items: list[dict[str, Any]] = []
            item_ids: set[int] = set()
            selected_genres: set[str] = set()
            for entry in english_ranked:
                if entry.get("language") != "english":
                    continue
                book = entry.get("book") or {}
                genre = str(
                    _row_get(book, "primary_genre")
                    or _row_get(book, "genre")
                    or "more"
                ).strip().casefold()
                if genre in selected_genres:
                    continue
                picked = self._pick(
                    [entry],
                    limit=1,
                    predicate=lambda candidate: candidate["language"] == "english",
                    author_limit=author_limit,
                    exclude_ids=used_story_ids | item_ids,
                    language_mix=False,
                )
                if picked:
                    items.extend(picked)
                    item_ids.add(int(picked[0]["id"]))
                    selected_genres.add(genre)
                if len(items) >= min(3, section_limit):
                    break
            target_genres = min(
                3,
                section_limit,
                len({
                    str(
                        _row_get(entry.get("book") or {}, "primary_genre")
                        or _row_get(entry.get("book") or {}, "genre")
                        or "more"
                    ).strip().casefold()
                    for entry in english_ranked
                    if entry.get("language") == "english"
                }),
            )
            if len(selected_genres) < target_genres:
                for entry in english_ranked:
                    if entry.get("language") != "english":
                        continue
                    book = entry.get("book") or {}
                    genre = str(
                        _row_get(book, "primary_genre")
                        or _row_get(book, "genre")
                        or "more"
                    ).strip().casefold()
                    if genre in selected_genres:
                        continue
                    picked = self._pick(
                        [entry],
                        limit=1,
                        predicate=lambda candidate: candidate["language"] == "english",
                        author_limit=max(author_limit, section_limit),
                        exclude_ids=item_ids,
                        language_mix=False,
                    )
                    if picked:
                        items.extend(picked)
                        item_ids.add(int(picked[0]["id"]))
                        selected_genres.add(genre)
                    if len(selected_genres) >= target_genres:
                        break
            if len(items) < section_limit:
                items.extend(self._pick(
                    english_ranked,
                    limit=section_limit - len(items),
                    predicate=lambda entry: entry["language"] == "english",
                    author_limit=max(author_limit, section_limit),
                    exclude_ids=used_story_ids | item_ids,
                    language_mix=False,
                ))
            if items:
                used_story_ids.update(int(item["id"]) for item in items)
                sections.append({
                    "key": "global_popular_english",
                    "title": "Globally Popular English Stories",
                    "subtitle": "The most-read English stories on Wingsaga right now",
                    "source": "global_popular_english",
                    "items": items,
                })

        if enabled.get("trending_global", True):
            # Diversify so a broadly loved genre cannot take every slot.
            global_ranked = self._diversify_by_genre(
                sorted(ranked, key=global_trending_score, reverse=True)
            )
            items = self._pick(
                global_ranked,
                limit=section_limit,
                author_limit=author_limit,
                exclude_ids=used_story_ids,
            )
            if items:
                used_story_ids.update(int(item["id"]) for item in items)
                sections.append({
                    "key": "trending_global",
                    "title": "Globally Trending Stories",
                    "subtitle": "Stories readers across Wingsaga are engaging with",
                    "source": "global_engagement",
                    "items": items,
                })

        if enabled.get("new_rising", True) and not has_behavior:
            # Fresh stories that are already gaining engagement, so a brand
            # new title with no readers is not titled "rising" on its own.
            rising_ranked = sorted(
                ranked,
                key=lambda entry: (
                    entry["components"].get("freshness", 0.0) * 0.55
                    + entry["components"].get("engagement", 0.0) * 0.35
                    + entry["components"].get("genre", 0.0) * 0.10
                ),
                reverse=True,
            )
            rising_items = self._pick(
                rising_ranked,
                limit=section_limit,
                predicate=lambda entry: entry["age_days"] <= 180,
                author_limit=author_limit,
                exclude_ids=used_story_ids,
            )
            if len(rising_items) < section_limit:
                item_ids = {int(item["id"]) for item in rising_items}
                rising_items.extend(self._pick(
                    rising_ranked,
                    limit=section_limit - len(rising_items),
                    predicate=lambda entry: entry["age_days"] <= 365,
                    author_limit=max(author_limit, section_limit),
                    exclude_ids=used_story_ids | item_ids,
                ))
            if rising_items:
                used_story_ids.update(int(item["id"]) for item in rising_items)
                sections.append({
                    "key": "new_rising",
                    "title": "New & Rising Stories",
                    "subtitle": "Fresh stories readers are starting to discover",
                    "source": "new_rising",
                    "items": rising_items,
                })

        if enabled.get("for_you", True):
            if personalized:
                reason = self._personal_reason(ctx)
                source = "personalized"
            elif country_name:
                reason = f"Popular with readers in {country_name}"
                source = "region"
            else:
                reason = "Trending across Wingsaga"
                source = "trending"
            for_you_ranked = ranked if personalized else self._diversify_by_genre(ranked)
            items = self._pick(
                for_you_ranked,
                limit=section_limit,
                predicate=country_relevant,
                author_limit=author_limit,
                exclude_ids=used_story_ids,
            )
            if len(items) < section_limit:
                item_ids = {int(item["id"]) for item in items}
                items.extend(self._pick(
                    for_you_ranked,
                    limit=section_limit - len(items),
                    predicate=country_relevant,
                    author_limit=max(author_limit, section_limit),
                    exclude_ids=used_story_ids | item_ids,
                ))
            if len(items) < section_limit:
                item_ids = {int(item["id"]) for item in items}
                items.extend(self._pick(
                    for_you_ranked,
                    limit=section_limit - len(items),
                    author_limit=max(author_limit, section_limit),
                    exclude_ids=used_story_ids | item_ids,
                ))
            if personalized and len(items) > 1:
                # Roughly 80% personalised and 20% exploration so the feed
                # does not loop on the same genres.
                try:
                    exploration_share = float(self.config.get("exploration_share") or 0.0)
                except (TypeError, ValueError):
                    exploration_share = 0.0
                explore_target = min(
                    len(items) - 1, int(round(len(items) * exploration_share))
                )
                if explore_target > 0:
                    top_genres = {
                        name for name, _weight in sorted(
                            (ctx.get("genres") or {}).items(),
                            key=lambda pair: pair[1],
                            reverse=True,
                        )[:3]
                    }
                    exploration_pool = [
                        entry for entry in ranked
                        if not (entry["genres"] & top_genres)
                    ]
                    exploration = self._pick(
                        exploration_pool,
                        limit=explore_target,
                        author_limit=max(author_limit, explore_target),
                        exclude_ids=used_story_ids | {
                            int(item["id"]) for item in items
                        },
                    )
                    if exploration:
                        items = items[: len(items) - len(exploration)] + exploration
            if items:
                used_story_ids.update(int(item["id"]) for item in items)
                sections.append({
                    "key": "for_you",
                    "title": "Recommended For You",
                    "subtitle": reason,
                    "source": source,
                    "items": items,
                })

        if enabled.get("because_you_read", True) and ctx.get("recent_book"):
            recent_title = str(ctx["recent_book"].get("title") or "").strip()
            similar_ranked = sorted(
                ranked,
                key=lambda entry: entry["components"].get("similar", 0.0) * 0.7
                + entry["components"].get("engagement", 0.0) * 0.3,
                reverse=True,
            )
            items = self._pick(
                similar_ranked,
                limit=section_limit,
                predicate=lambda entry: entry["id"] != int(ctx["recent_book"].get("book_id") or 0),
                author_limit=author_limit,
                exclude_ids=used_story_ids,
            )
            if items:
                used_story_ids.update(int(item["id"]) for item in items)
                sections.append({
                    "key": "because_you_read",
                    "title": f"Because you read {recent_title}" if recent_title else "Because you read",
                    "subtitle": "Similar genres, tags and authors",
                    "source": "similar",
                    "items": items,
                })

        if enabled.get("readers_like_you", True):
            similar_reader_scores = (
                ctx.get("similar_readers")
                or self._similar_reader_scores(uid, excluded)
            )
            # Use actual collaborative reader similarity for returning
            # accounts; regional and genre signals remain the cold-start path.
            like_you_ranked = sorted(
                ranked,
                key=lambda entry: (
                    similar_reader_scores.get(int(entry["id"]), 0.0)
                    if similar_reader_scores
                    else entry["components"].get("regional", 0.0) * 0.45
                    + entry["components"].get("genre", 0.0) * 0.30
                    + entry["components"].get("language", 0.0) * 0.15
                    + entry["components"].get("engagement", 0.0) * 0.10
                ),
                reverse=True,
            )
            like_you_items = self._pick(
                like_you_ranked,
                limit=section_limit,
                predicate=None if similar_reader_scores else country_relevant,
                author_limit=author_limit,
                exclude_ids=used_story_ids,
            )
            if len(like_you_items) < section_limit:
                item_ids = {int(item["id"]) for item in like_you_items}
                like_you_items.extend(self._pick(
                    like_you_ranked,
                    limit=section_limit - len(like_you_items),
                    predicate=None if similar_reader_scores else country_relevant,
                    author_limit=max(author_limit, section_limit),
                    exclude_ids=used_story_ids | item_ids,
                ))
            if len(like_you_items) < section_limit:
                item_ids = {int(item["id"]) for item in like_you_items}
                like_you_items.extend(self._pick(
                    like_you_ranked,
                    limit=section_limit - len(like_you_items),
                    author_limit=max(author_limit, section_limit),
                    exclude_ids=used_story_ids | item_ids,
                ))
            if like_you_items:
                used_story_ids.update(int(item["id"]) for item in like_you_items)
                sections.append({
                    "key": "readers_like_you",
                    "title": "Popular Among Readers Like You",
                    "subtitle": (
                        "Stories enjoyed by readers with similar reading histories"
                        if similar_reader_scores else
                        (
                            f"What {country_name} readers with similar taste enjoy"
                            if country_name else "Popular with readers like you"
                        )
                    ),
                    "source": "similar_readers" if similar_reader_scores else "region",
                    "items": like_you_items,
                })

        if enabled.get("popular_language", True) and language_requests:
            def pick_language_items(language: str) -> tuple[list[dict[str, Any]], int, int]:
                items = self._pick(
                    ranked_by_score,
                    limit=section_limit,
                    predicate=lambda entry: entry["language"] == language,
                    author_limit=author_limit,
                    exclude_ids=used_story_ids,
                )
                matching_count = len(items)
                english_count = 0
                used_story_ids.update(int(item["id"]) for item in items)

                if language == "english":
                    fallback_languages = [
                        lang for lang, _ in distribution
                        if lang not in {"english", "other"}
                    ]
                elif country_code.upper() == "IN":
                    fallback_languages = [
                        "english",
                        *sorted(INDIA_OTHER_LANGUAGES),
                    ]
                else:
                    fallback_languages = [
                        "english",
                        *(
                            lang for lang, _ in distribution
                            if lang not in {language, "english", "other"}
                        ),
                    ]

                for fallback_language in fallback_languages:
                    if len(items) >= section_limit:
                        break
                    before = len(items)
                    extra = self._pick(
                        ranked_by_score,
                        limit=section_limit - len(items),
                        predicate=lambda entry, lang=fallback_language: (
                            regional_config.normalize_language(entry["language"]) == lang
                        ),
                        author_limit=author_limit,
                        exclude_ids=used_story_ids,
                    )
                    items.extend(extra)
                    used_story_ids.update(int(item["id"]) for item in extra)
                    if fallback_language == "english":
                        english_count += len(items) - before

                if len(items) < section_limit:
                    extra = self._pick(
                        ranked_by_score,
                        limit=section_limit - len(items),
                        predicate=country_relevant,
                        author_limit=max(author_limit, section_limit),
                        exclude_ids=used_story_ids,
                    )
                    items.extend(extra)
                    used_story_ids.update(int(item["id"]) for item in extra)
                if len(items) < section_limit:
                    extra = self._pick(
                        ranked_by_score,
                        limit=section_limit - len(items),
                        author_limit=author_limit,
                        exclude_ids=used_story_ids,
                    )
                    items.extend(extra)
                    used_story_ids.update(int(item["id"]) for item in extra)
                return items, matching_count, english_count

            if india_blended_enabled:
                items = india_blended_items
                if items:
                    languages = sorted({
                        regional_config.normalize_language(item.get("language", ""))
                        for item in items
                        if regional_config.normalize_language(item.get("language", ""))
                    })
                    sections.append({
                        "key": "india_blended",
                        "title": "Popular Across India",
                        "subtitle": (
                            "A blended mix of "
                            + ", ".join(language_label(language) for language in languages)
                            + " stories, backfilled when a language pool is short."
                            if languages else
                            "Stories from across India, whatever their language."
                        ),
                        "source": "regional_popularity",
                        "languages": languages,
                        "items": items,
                    })

            for language, share in language_requests:
                label = language_label(language)
                items, matching_count, english_count = pick_language_items(language)
                if not items:
                    continue

                used_languages = sorted({
                    regional_config.normalize_language(item.get("language", ""))
                    for item in items
                    if regional_config.normalize_language(item.get("language", ""))
                })
                # Judge the label from what the row actually contains. The
                # catalogue may not have this language at all (or English may
                # already be used by earlier rows), so never title a row
                # "Popular in X" when no X story is in it.
                matching_count = sum(
                    1 for item in items
                    if regional_config.normalize_language(item.get("language", "")) == language
                )
                english_count = sum(
                    1 for item in items
                    if regional_config.normalize_language(item.get("language", "")) == "english"
                )
                no_language_stories = language != "english" and matching_count == 0
                if language == "english" and matching_count == 0:
                    sections.append({
                        "key": "language_english",
                        "title": "Available Stories",
                        "subtitle": (
                            "English stories are not available yet; "
                            "showing other available stories instead."
                        ),
                        "source": "language_fallback",
                        "language": "available",
                        "requested_language": "english",
                        "fallback_language": "available",
                        "weight": round(share, 3),
                        "items": items,
                    })
                elif no_language_stories:
                    fallback_language = "english" if english_count else "available"
                    sections.append({
                        "key": f"language_{language}_fallback",
                        "title": (
                            f"English Stories for {label} Readers"
                            if english_count
                            else f"Stories Available for {label} Readers"
                        ),
                        "subtitle": (
                            f"No {label} stories are available yet; "
                            "showing relevant English stories instead."
                            if english_count
                            else f"No {label} or English stories are available yet; "
                            "showing other available stories instead."
                        ),
                        "source": "language_fallback",
                        "language": fallback_language,
                        "requested_language": language,
                        "fallback_language": fallback_language,
                        "weight": round(share, 3),
                        "items": items,
                    })
                else:
                    title = f"Popular in {label}"
                    subtitle = (
                        f"{label} stories popular in {country_name}"
                        if country_name else f"Popular {label} stories"
                    )
                    if matching_count < len(items):
                        if language == "english":
                            title = "Popular in English & Other Languages"
                            subtitle = "English stories first, with other available stories filling the row."
                        else:
                            subtitle = (
                                f"Available {label} stories with English and regional picks to keep the row full."
                            )
                    sections.append({
                        "key": f"language_{language}",
                        "title": title,
                        "subtitle": subtitle,
                        "source": "language",
                        "language": language,
                        "languages": used_languages,
                        "weight": round(share, 3),
                        "items": items,
                    })

        if enabled.get("recently_published", True):
            fresh_ranked = sorted(ranked, key=lambda entry: entry["age_days"])
            fresh_items = self._pick(
                fresh_ranked,
                limit=section_limit,
                predicate=country_relevant,
                author_limit=max(author_limit, section_limit),
                exclude_ids=used_story_ids,
            )
            if len(fresh_items) < section_limit:
                item_ids = {int(item["id"]) for item in fresh_items}
                fresh_items.extend(self._pick(
                    fresh_ranked,
                    limit=section_limit - len(fresh_items),
                        predicate=country_relevant,
                    author_limit=max(author_limit, section_limit),
                    exclude_ids=used_story_ids | item_ids,
                ))
            if fresh_items:
                used_story_ids.update(int(item["id"]) for item in fresh_items)
                sections.append({
                    "key": "recently_published",
                    "title": "Recently Published",
                    "subtitle": "New stories from writers you might not know yet",
                    "source": "fresh",
                    "items": fresh_items,
                })

        if enabled.get("discover", True):
            discover_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for entry in ranked:
                genre = next(iter(sorted(entry["genres"])), "more")
                discover_groups[genre].append(entry)
            discover: list[dict[str, Any]] = []
            queues = [list(entries) for entries in discover_groups.values()]
            while queues:
                for queue in list(queues):
                    if not queue:
                        queues.remove(queue)
                        continue
                    discover.append(queue.pop(0))
            picked = self._pick(
                discover,
                limit=section_limit,
                author_limit=author_limit,
                exclude_ids=used_story_ids,
            )
            if picked:
                used_story_ids.update(int(item["id"]) for item in picked)
                sections.append({
                    "key": "discover",
                    "title": "Discover More Stories",
                    "subtitle": "Different genres and fresh voices",
                    "source": "discover",
                    "items": picked,
                })

        sections = [section for section in sections if section.get("items")]
        if sections:
            unique_candidate_ids = {
                int(entry["id"])
                for entry in ranked
                if int(entry.get("id") or 0) > 0
            }
            target_length = max(1, section_limit)

            # With a small catalogue it is better to show fewer, full shelves
            # than many short ones. Keep the highest-priority shelves so each
            # remaining row can be filled to the same length.
            if unique_candidate_ids:
                available_sections = max(1, len(unique_candidate_ids) // target_length)
                if len(sections) > available_sections:
                    def section_priority(section: dict[str, Any]) -> int:
                        key = str(section.get("key") or "")
                        return {
                            "for_you": 0,
                            "global_popular_english": 1,
                            "trending_global": 2,
                            "new_rising": 3,
                            "trending_country": 4,
                            "because_you_read": 5,
                            "india_blended": 6,
                            "language_english": 7,
                            "recently_published": 8,
                            "discover": 9,
                            "readers_like_you": 10,
                        }.get(
                            key,
                            8 if key.startswith("language_") else 11,
                        )

                    prioritized = sorted(
                        enumerate(sections),
                        key=lambda pair: (section_priority(pair[1]), pair[0]),
                    )
                    selected_indexes = {
                        index for index, _ in prioritized[:available_sections]
                    }
                    sections = [
                        section for index, section in enumerate(sections)
                        if index in selected_indexes
                    ]

            for section in sections:
                section["items"] = section["items"][:target_length]

            used_story_ids = {
                int(item["id"])
                for section in sections
                for item in section["items"]
            }
            for section in sections:
                fill_candidates = ranked
                fill_predicate = None
                if section.get("key") == "global_popular_english":
                    fill_candidates = self._diversify_by_genre(
                        [
                            entry for entry in ranked
                            if entry.get("language") == "english"
                        ]
                    )
                    fill_predicate = lambda entry: entry.get("language") == "english"
                missing = target_length - len(section["items"])
                if missing <= 0:
                    continue
                row_ids = {int(item["id"]) for item in section["items"]}
                extra = self._pick(
                    fill_candidates,
                    limit=missing,
                    predicate=fill_predicate,
                    author_limit=max(author_limit, target_length),
                    exclude_ids=(
                        row_ids
                        if section.get("key") == "global_popular_english"
                        else used_story_ids | row_ids
                    ),
                )
                used_story_ids.update(int(item["id"]) for item in extra)
                section["items"].extend(extra)

                missing = target_length - len(section["items"])
                if missing > 0:
                    # Last resort: the catalogue is smaller than the number of
                    # cards requested. Repeat ranked stories across rows (never
                    # twice within one row) so every row keeps an even length.
                    reuse = self._pick(
                        fill_candidates,
                        limit=missing,
                        predicate=fill_predicate,
                        author_limit=target_length,
                        exclude_ids=row_ids | {
                            int(item["id"]) for item in section["items"]
                        },
                    )
                    section["items"].extend(reuse)

        # Rebalance every home rail against the reader's active language
        # interests. Search language signals and reading history are combined;
        # without a non-English signal, every card stays English.
        active_languages = self._active_reader_languages(ctx)
        page_story_ids: set[int] = set()
        for section in sections:
            section_key = str(section.get("key") or "")
            section_predicate: Callable[[dict[str, Any]], bool] | None = None
            if section_key == "global_popular_english":
                section_predicate = lambda entry: entry.get("language") == "english"
            elif section_key == "trending_country":
                section_predicate = country_relevant
            elif section_key.startswith("language_"):
                target_language = regional_config.normalize_language(
                    str(section.get("fallback_language") or section.get("language") or "")
                )
                allowed_languages = {
                    regional_config.normalize_language(str(value))
                    for value in (section.get("languages") or ())
                    if regional_config.normalize_language(str(value))
                }
                if target_language and target_language != "available":
                    section_predicate = lambda entry, target=target_language: (
                        _verified_story_language(entry.get("language")) == target
                    )
                elif allowed_languages:
                    section_predicate = lambda entry, allowed=allowed_languages: (
                        _verified_story_language(entry.get("language"))
                    ) in allowed
            section_exclusions = page_story_ids
            section["items"] = self._balance_section_languages(
                list(section.get("items") or []), ranked, active_languages,
                target_length, exclude_ids=section_exclusions,
                predicate=section_predicate,
                language_mix=home_language_mix,
            )
            page_story_ids.update(
                int(item["id"]) for item in section["items"] if int(item.get("id") or 0) > 0
            )

        # Collapse non-renderable or within-row duplicate cards. Cross-row
        # repeats are intentionally allowed only when a row had to be
        # backfilled because the catalogue ran out of unique stories.
        final_sections: list[dict[str, Any]] = []
        for section in sections:
            row_ids: set[int] = set()
            items = []
            for item in section.get("items") or []:
                try:
                    story_id = int(item.get("id") or 0)
                except (TypeError, ValueError):
                    continue
                if story_id <= 0 or story_id in row_ids:
                    continue
                if not str(item.get("title") or "").strip():
                    continue
                row_ids.add(story_id)
                items.append(item)
            if items:
                section["items"] = items
                final_sections.append(section)
        if not has_behavior:
            # First visits lead with the reader's regional discovery shelf.
            cold_start_order = {
                "trending_country": 0,
                "global_popular_english": 1,
                "new_rising": 2,
                "trending_global": 3,
                "recently_published": 4,
                "discover": 5,
                "for_you": 6,
            }
            final_sections.sort(
                key=lambda section: cold_start_order.get(
                    str(section.get("key") or ""), 7
                )
            )
        quota_shortages = self._quota_shortages(
            final_sections,
            limit=limit,
            english_only=english_only_new_user,
            items_key="items",
        )
        if not final_sections and verified_english_inventory == 0:
            required_english = (
                limit if english_only_new_user else _english_quota(limit)
            )
            quota_shortages.append({
                "section": "feed",
                "requested": limit,
                "delivered": 0,
                "required_english": required_english,
                "delivered_english": 0,
                "short_by": required_english,
                "reason": "no_verified_english_inventory",
            })
        for section in final_sections:
            section["items"] = self._shuffle_row_languages(
                list(section.get("items") or [])
            )
        return {
            "sections": final_sections,
            "ranked_ids": [int(entry["id"]) for entry in ranked],
            "country": country_name,
            "country_code": country_code,
            "language": self._search_language or ctx.get("language_preference") or language_preference,
            "personalized": personalized,
            "behavioral": has_behavior,
            "language_behavior": language_behavior,
            "english_only_new_user": english_only_new_user,
            "language_mix": home_language_mix,
            "lightfm": bool(lfm_scores),
            "ollama": ollama_used,
            "stage": getattr(self, "_stage", None) or reco_pipeline.stage_payload("first_visit"),
            "sources": (getattr(self, "_pipeline_stats", {}) or {}).get("by_source", {}),
            "candidate_pool": getattr(self, "_pipeline_stats", {}) or {},
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "exposure_fallback_level": exposure_fallback_level,
            "quota_shortages": quota_shortages,
        }

    def build_home_feed(
        self,
        *,
        uid: int = 0,
        visitor_id: str = "",
        country_code: str = "",
        country_name: str = "",
        language_preference: str = "",
        exposure_history: list[dict[str, Any]] | None = None,
        feed_session_id: str = "",
        exposure_window_hours: int = 24,
    ) -> dict[str, Any]:
        """Return every ranked home shelf with language- and topic-aware mix.

        Topic shelves are allocated before broad shelves so their matching
        language candidates remain available. A story appears in at most one
        shelf on the page.
        """
        reco_store.ensure_tables(self.fetch_all, self.execute_write, self.use_sqlite, self.logger)
        visitor_store.ensure_tables(self.execute_write, self.use_sqlite, self.logger)
        ctx = self.reader_context(
            uid=uid,
            visitor_id=visitor_id,
            country_code=country_code,
            language_preference=language_preference,
        )
        self._search_language = str(ctx.get("search_language") or "")
        self._reader_languages = self._reader_language_group(
            ctx.get("languages") or {}
        )
        self._language_weights = dict(ctx.get("languages") or {})
        self._language_mix_share = _as_float(ctx.get("language_mix_share"))
        self._prepare_click_model(uid)
        ranking_language = (
            self._search_language
            or ctx.get("language_preference")
            or language_preference
        )
        language_behavior = self._has_language_behavior(ctx)
        self._cold_start_english_only = not language_behavior
        english_only_new_user = self._english_only_for_reader(ctx)
        home_language_mix = (
            {"english": 1.0}
            if english_only_new_user
            else self._home_language_mix(ctx)
        )
        ollama_used = False
        if (
            (ctx.get("genres") or ctx.get("tags") or ctx.get("search_terms"))
            and reco_service.is_configured(self.settings)
            and reco_service.health(self.settings)
        ):
            expansion = reco_service.expand_interests(
                self.settings,
                genres=list(ctx.get("genres") or {}),
                tags=list(ctx.get("tags") or {}),
                searches=list(ctx.get("search_terms") or []),
                country_code=country_code,
                language=ranking_language,
            )
            if expansion.get("genres") or expansion.get("tags"):
                genre_seed = max((ctx.get("genres") or {}).values(), default=1.0) or 1.0
                tag_seed = max((ctx.get("tags") or {}).values(), default=1.0) or 1.0
                for name in expansion.get("genres") or []:
                    ctx["genres"][name] = ctx["genres"].get(name, 0.0) + 0.6 * genre_seed
                for name in expansion.get("tags") or []:
                    ctx["tags"][name] = ctx["tags"].get(name, 0.0) + 0.6 * tag_seed
                ollama_used = True

        # Completed and currently-reading stories stay out of discovery, while
        # saved-for-later stories remain eligible for recommendation.
        excluded = set(ctx.get("completed") or set())
        if uid:
            try:
                for row in self._rows(
                    "SELECT book_id FROM library_entries WHERE user_id=%s "
                    "AND LOWER(COALESCE(reading_status, '')) IN "
                    "('reading', 'in progress', 'currently reading')",
                    (int(uid),),
                ):
                    excluded.add(int(_row_get(row, "book_id") or 0))
            except Exception as exc:
                self.logger.debug("home feed library exclusion: %s", exc)

        # A fresh account must be able to find English stories even when the
        # newest general candidate slice is dominated by other languages.
        candidates = self._candidates(
            uid,
            excluded,
            limit=1500,
            english_only=english_only_new_user,
        )
        if english_only_new_user:
            candidates = [
                book for book in candidates
                if _verified_story_language(_row_get(book, "language")) == "english"
            ]
            if not candidates:
                # No English stories are public yet. Show the stories that do
                # exist instead of returning an empty homepage.
                english_only_new_user = False
                self._cold_start_english_only = False
                candidates = self._candidates(
                    uid,
                    excluded,
                    limit=1500,
                    english_only=False,
                )
                lang_counts: dict[str, int] = {}
                for book in candidates:
                    lang = _verified_story_language(_row_get(book, "language")) or "other"
                    if lang in {"", "other"}:
                        continue
                    lang_counts[lang] = lang_counts.get(lang, 0) + 1
                total_lang = sum(lang_counts.values()) or 1
                top_langs = sorted(
                    lang_counts.items(), key=lambda item: item[1], reverse=True
                )[:3]
                home_language_mix = {
                    lang: round(count / total_lang, 4)
                    for lang, count in top_langs
                }
                self._language_mix_share = 1.0
        requested_home_count = sum(
            max(0, int(section.get("limit") or 15))
            for section in HOME_SECTIONS
        )
        required_home_english = (
            requested_home_count
            if english_only_new_user
            else _english_quota(requested_home_count)
        )
        candidates, exposure_fallback_level = self._exclude_recent_exposures(
            candidates,
            exposure_history or [],
            feed_session_id,
            exposure_window_hours,
            minimum_pool=requested_home_count,
        )
        verified_english_inventory = sum(
            _verified_story_language(_row_get(book, "language")) == "english"
            for book in candidates
        )
        if exposure_fallback_level:
            self.logger.info(
                "recommendation exposures relaxed level=%s candidates=%s",
                exposure_fallback_level,
                len(candidates),
            )
        empty = {
            "hero": [],
            "sections": [],
            "ranked_ids": [],
            "personalized": False,
            "english_only_new_user": english_only_new_user,
            "language_behavior": language_behavior,
            "language_mix": home_language_mix,
            "exposure_fallback_level": exposure_fallback_level,
            "quota_shortages": [{
                "section": "feed",
                "requested": requested_home_count,
                "delivered": 0,
                "required_english": required_home_english,
                "delivered_english": 0,
                "short_by": required_home_english,
                "reason": "no_verified_english_inventory",
            }],
            "ollama_used": ollama_used,
            "country": country_name,
            "country_code": country_code,
        }
        if not candidates:
            return empty

        lfm_scores: dict[int, float] = {}
        user_key = f"u{uid}" if uid else (f"v{visitor_id}" if visitor_id else "")
        if user_key and reco_service.is_configured(self.settings) and reco_service.health(self.settings):
            lfm_scores = reco_service.personalized_scores(
                self.settings,
                user_key=user_key,
                country_code=country_code,
                language=ranking_language,
                limit=min(500, len(candidates)),
            )
        # The in-database nightly model leads; the microservice stays as an
        # additional collaborative signal when it is configured.
        ranked_model_scores = self._model_user_scores(uid)
        # Popular stories are a global source, so they also seed the first
        # visit and guest shelves (not only signed-in readers).
        popularity_scores = self._model_popularity()
        lfm_scores = self._merge_model_scores(lfm_scores, ranked_model_scores)
        self._attach_model_similar(ctx, uid)
        # Compute the advanced reader-neighbour signal once and reuse it both
        # in the main ranking and in the "readers like you" shelf.
        if uid:
            ctx["similar_readers"] = self._similar_reader_scores(uid, excluded)
        try:
            model_summary = model_recs.model_summary(self.fetch_all)
        except Exception as exc:
            self.logger.debug("model summary unavailable: %s", exc)
            model_summary = {}
        try:
            service_ready = bool(lfm_scores) or (
                reco_service.is_configured(self.settings)
                and reco_service.health(self.settings)
            )
        except Exception:
            service_ready = bool(lfm_scores)
        model_summary = {
            **model_summary,
            "service_ready": service_ready,
            "ready": bool(model_summary.get("ready")) or service_ready,
        }
        self._resolve_stage(
            ctx,
            model_summary=model_summary,
            # A trained internal LightFM service also proves the ML stage even
            # when the in-database nightly job has not published yet.
            user_scores=ranked_model_scores or lfm_scores,
            similar_readers=len(ctx.get("similar_readers") or {}),
            similar_stories=len(ctx.get("model_similar") or ()),
        )

        ranked = self._score(
            candidates,
            ctx=ctx,
            country_code=country_code,
            country_name=country_name,
            preferred_language=ranking_language,
            lfm_scores=lfm_scores,
            cold_start=self._cold_start_english_only,
            popularity_scores=popularity_scores,
        )
        if not ranked:
            return empty

        personalized = bool(uid or visitor_id) and bool(
            ctx.get("genres")
            or ctx.get("tags")
            or ctx.get("languages")
            or ctx.get("search_terms")
        )
        hero: list[dict[str, Any]] = []
        used: set[int] = set()

        # The hero row is the editorial spotlight, filled in recommendation
        # order and topped up from the ranking so it is never short.
        featured_bucket = self.EDITORIAL_BUCKETS.get("featured", "")
        hero_ordered, _hero_predicate = self._shelf(ranked, mode="editorial", key="featured")
        hero_predicate = (
            (lambda entry: self._bucket(entry) == featured_bucket)
            if featured_bucket
            else None
        )
        hero = self._pick(
            hero_ordered,
            limit=HERO_LIMIT,
            predicate=hero_predicate,
            author_limit=1,
            exclude_ids=used,
        )
        if len(hero) < HERO_LIMIT:
            hero_ids = {int(item["id"]) for item in hero}
            hero.extend(self._pick(
                hero_ordered,
                limit=HERO_LIMIT - len(hero),
                author_limit=1,
                exclude_ids=used | hero_ids,
            ))
        used.update(int(item["id"]) for item in hero)
        # Balance the hero language mix before any shelf is built, so every
        # later shelf knows the exact hero books and never repeats them.
        active_languages = self._active_reader_languages(ctx)
        page_story_ids: set[int] = set()
        hero = self._balance_section_languages(
            hero,
            ranked,
            active_languages,
            len(hero),
            language_mix=home_language_mix,
        )
        for item in hero:
            story_id = int(item.get("id") or 0)
            if story_id > 0:
                page_story_ids.add(story_id)
                used.add(story_id)

        sections: list[dict[str, Any]] = []
        section_predicates: dict[str, Callable[[dict[str, Any]], bool] | None] = {}
        # A language search usually has a small catalogue (22 Sinhala, 18 Tamil
        # ...). Letting the first rows use all of it left the remaining rails
        # identical, which is what readers reported as "sections not updating".
        # Reserve a share of the matching stories for every row instead.
        language_group: set[str] = set()
        if self._search_language:
            language_group |= self._search_language_group()
        # Reading history counts as well as searches: a reader who mostly opens
        # Sinhala stories should see Sinhala in every row, not only after a
        # Sinhala title search.
        language_group |= self._reader_languages
        language_pool = (
            [entry for entry in ranked if entry.get("language") in language_group]
            if language_group else []
        )
        # Split the pool so the searched language always leads its share and
        # the related languages act as overflow only.
        primary_language = (
            self._search_language
            if self._search_language != "english"
            else ""
        )
        if primary_language:
            language_pool = (
                [entry for entry in language_pool if entry.get("language") == primary_language]
                + [entry for entry in language_pool if entry.get("language") != primary_language]
            )
        shelf_rows = sorted(
            enumerate(HOME_SECTIONS),
            key=lambda indexed_row: (
                -1 if indexed_row[1].get("strict") else
                0 if indexed_row[1].get("mode") in {"genre", "tag"} else
                1 if indexed_row[1].get("mode") in {"fresh", "completed"} else 2,
                indexed_row[0],
            ),
        )
        for index, row in shelf_rows:
            key = str(row.get("key") or "")
            mode = str(row.get("mode") or "personalized")
            limit = int(row.get("limit") or 15)
            genres = tuple(
                str(name).strip().casefold()
                for name in (row.get("genres") or ())
                if str(name).strip()
            )
            tags = tuple(
                str(name).strip().casefold()
                for name in (row.get("tags") or ())
                if str(name).strip()
            )
            ordered, predicate = self._shelf(
                ranked,
                mode=mode,
                key=key,
                genres=genres,
                tags=tags,
                completed_only=bool(row.get("completed_only")),
                for_home_feed=True,
            )
            items: list[dict[str, Any]] = []
            if row.get("strict"):
                # Strict topic rails must show matching tag stories first, so
                # they are built with the genre/tag rails (before the generic
                # fresh/personalized rails can consume their stories).
                fallback_genres = {
                    str(genre).strip().casefold()
                    for genre in (row.get("fallback_genres") or ())
                    if str(genre).strip()
                }
                fallback_any_completed = bool(row.get("fallback_any_completed"))
                if fallback_genres or fallback_any_completed:
                    tag_predicate = predicate

                    def predicate_with_topic_fallback(
                        entry: dict[str, Any],
                        *,
                        tags_predicate=tag_predicate,
                        allowed_genres=fallback_genres,
                        completed_fallback=fallback_any_completed,
                        completed_only=bool(row.get("completed_only")),
                    ) -> bool:
                        if tags_predicate is not None and tags_predicate(entry):
                            return True
                        book = entry.get("book") or {}
                        is_completed = bool(
                            _row_get(book, "is_completed")
                            or str(_row_get(book, "status_text") or "").casefold()
                            == "completed"
                        )
                        if completed_only and not is_completed:
                            return False
                        if completed_fallback and is_completed:
                            return True
                        genres = {
                            str(value).strip().casefold()
                            for value in (entry.get("genres") or ())
                            if str(value).strip()
                        }
                        for field in ("genre", "primary_genre", "secondary_genre"):
                            value = str(_row_get(book, field) or "").strip().casefold()
                            if value:
                                genres.add(value)
                        return bool(genres & allowed_genres)

                    predicate = predicate_with_topic_fallback
                    ordered = [
                        entry for entry in ordered
                        if tag_predicate is not None and tag_predicate(entry)
                    ] + [
                        entry for entry in ranked
                        if predicate(entry)
                        and (tag_predicate is None or not tag_predicate(entry))
                    ]
            row_language_pool = [
                entry for entry in language_pool
                if predicate is None or predicate(entry)
            ]
            if row_language_pool:
                # The reader's language share decides how many story slots each
                # row reserves, so a stronger signal always means more of that
                # language (never fewer, as the old "spread the pool evenly"
                # quota could produce).
                quota = max(
                    1,
                    min(
                        limit,
                        int(round(
                            limit * self._preferred_language_share(language_group)
                        )),
                    ),
                )
                # Rotate the searched language and the related languages
                # separately, so each row starts on different stories without
                # pushing the primary language behind the overflow pool.
                if primary_language and row_language_pool:
                    primary_pool = [
                        entry for entry in row_language_pool
                        if entry.get("language") == primary_language
                    ]
                    related_pool = [
                        entry for entry in row_language_pool
                        if entry.get("language") != primary_language
                    ]
                else:
                    primary_pool, related_pool = row_language_pool, []
                primary_offset = (index * 3) % len(primary_pool) if primary_pool else 0
                related_offset = (index * 2) % len(related_pool) if related_pool else 0
                rotated = (
                    primary_pool[primary_offset:] + primary_pool[:primary_offset]
                    + related_pool[related_offset:] + related_pool[:related_offset]
                )
                fresh = [
                    entry for entry in rotated
                    if int(entry.get("id") or 0) not in used
                ]
                if primary_language:
                    pool = (
                        [entry for entry in fresh if entry.get("language") == primary_language]
                        + [entry for entry in fresh if entry.get("language") != primary_language]
                    )
                else:
                    pool = fresh
                row_quota = quota
                if pool:
                    picked = self._pick(
                        pool,
                        limit=row_quota,
                        author_limit=max(2, row_quota),
                        # Never reuse a story already placed on the page by
                        # an earlier shelf or the hero row.
                        exclude_ids=used,
                        # The pool is already the reader's language, so the
                        # quota alone decides the mix.
                        language_mix=False,
                    )
                    items.extend(picked)
                    used.update(int(item["id"]) for item in items)
            if len(items) < limit:
                fill_ordered = ordered
                if language_pool:
                    # The reserved stories already carry the preferred
                    # language, so fill the rest of the row with English (then
                    # other languages) to keep the usual mix.
                    english_first = [
                        entry for entry in ordered
                        if entry.get("language") == "english"
                    ]
                    other_languages = [
                        entry for entry in ordered
                        if entry.get("language") not in language_group
                        and entry.get("language") != "english"
                    ]
                    fill_ordered = english_first + other_languages
                items.extend(self._pick(
                    fill_ordered,
                    limit=limit - len(items),
                predicate=predicate,
                    author_limit=2,
                    exclude_ids=used,
                    language_mix=not language_pool,
                ))
            used.update(int(item["id"]) for item in items)
            # Top up from the same shelf order, then from the whole ranking,
            # so the row is always full; the global dedupe set keeps stories
            # unique across the page.
            if len(items) < limit:
                extra = self._pick(
                    ordered,
                    limit=limit - len(items),
                    predicate=predicate,
                    author_limit=2,
                    exclude_ids=used,
                    language_mix=not language_pool,
                )
                used.update(int(item["id"]) for item in extra)
                items.extend(extra)
            if len(items) < limit:
                extra = self._pick(
                    ranked,
                    limit=limit - len(items),
                    predicate=predicate,
                    author_limit=max(2, limit),
                    exclude_ids=used,
                    language_mix=not language_pool,
                )
                used.update(int(item["id"]) for item in extra)
                items.extend(extra)
            # Recommended For You keeps ~20% exploration outside the reader's
            # top genres, so the feed never locks into a single lane.
            if key == "recommended_for_you" and personalized and len(items) >= 5:
                items = self._mix_exploration(items, ranked, ctx, used)
            if not items:
                continue
            sections.append({
                "key": row["key"],
                "title": row["title"],
                "subtitle": row.get("subtitle") or "",
                "four_pack": bool(row.get("four_pack")),
                "books": items,
            })
            section_predicates[key] = predicate

        section_limits = {
            str(row.get("key") or ""): int(row.get("limit") or 15)
            for row in HOME_SECTIONS
        }
        # Every book already placed on the page (hero + all shelves). The
        # language balance below must keep a shelf's own books but never pull
        # a story that is already used by another shelf, otherwise the same
        # card can repeat across rails.
        all_display_ids = set(used)
        for section in sections:
            own_ids = {
                int(item.get("id") or 0)
                for item in (section.get("books") or [])
                if int(item.get("id") or 0) > 0
            }
            section["books"] = self._balance_section_languages(
                list(section.get("books") or []),
                ranked,
                active_languages,
                section_limits.get(str(section.get("key") or ""), 15),
                exclude_ids=all_display_ids - own_ids,
                predicate=section_predicates.get(str(section.get("key") or "")),
                language_mix=home_language_mix,
            )
            all_display_ids.update(
                int(item.get("id") or 0)
                for item in section["books"]
                if int(item.get("id") or 0) > 0
            )
        page_story_ids = set(all_display_ids)
        # Headline shelves must never be starved to zero by topic shelves that
        # consumed the whole verified-English inventory. Reallocate into any
        # missing/short Recommended For You or Trending Now rail, first from the
        # unused ranking, then from the largest over-filled shelf while keeping
        # the donor's English quota intact.
        mix_other = any(
            regional_config.normalize_language(str(name)) not in {"", "english", "other"}
            and _as_float(weight) > 0
            for name, weight in (home_language_mix or {}).items()
        )
        used_ids = set(page_story_ids)
        for section in sections:
            for item in section.get("books") or []:
                used_ids.add(int(item.get("id") or 0))

        def _entry_card(entry: dict[str, Any]) -> dict[str, Any] | None:
            book = entry.get("book")
            if not book:
                return None
            card = self._card(book)
            card["recommendation_score"] = round(_as_float(entry.get("score")), 4)
            card["click_probability"] = round(_as_float(entry.get("click_probability")), 4)
            card["sources"] = list(entry.get("sources") or [])
            card["source_scores"] = dict(entry.get("source_scores") or {})
            return card

        def _english_count(items: list[dict[str, Any]]) -> int:
            return sum(
                _verified_story_language(item.get("language")) == "english"
                for item in items
            )

        def _quota_ok(items: list[dict[str, Any]]) -> bool:
            if not items:
                return True
            if not mix_other:
                return _english_count(items) == len(items)
            return _english_count(items) >= _english_quota(len(items))

        for definition in HOME_SECTIONS:
            key = str(definition.get("key") or "")
            if key not in {"recommended_for_you", "trending_now"}:
                continue
            target = int(definition.get("limit") or 15)
            existing = next((row for row in sections if row.get("key") == key), None)
            books = list(existing.get("books") or []) if existing else []
            if len(books) >= target:
                continue
            have_ids = {int(item.get("id") or 0) for item in books}
            for entry in ranked:
                if len(books) >= target:
                    break
                story_id = int(entry.get("id") or 0)
                if story_id <= 0 or story_id in used_ids or story_id in have_ids:
                    continue
                card = _entry_card(entry)
                if card is None or not _quota_ok(books + [card]):
                    continue
                books.append(card)
                used_ids.add(story_id)
                have_ids.add(story_id)
            if len(books) < target:
                for donor in sorted(
                    sections,
                    key=lambda row: len(row.get("books") or []),
                    reverse=True,
                ):
                    if len(books) >= target:
                        break
                    donor_key = str(donor.get("key") or "")
                    if donor_key == key or donor_key in {"recommended_for_you", "trending_now"}:
                        continue
                    donor_books = list(donor.get("books") or [])
                    while len(books) < target and len(donor_books) > 1:
                        pick_index = None
                        for candidate_index in range(len(donor_books) - 1, -1, -1):
                            candidate = donor_books[candidate_index]
                            remaining = donor_books[:candidate_index] + donor_books[candidate_index + 1:]
                            if not _quota_ok(remaining):
                                continue
                            if not _quota_ok(books + [candidate]):
                                continue
                            pick_index = candidate_index
                            break
                        if pick_index is None:
                            break
                        candidate = donor_books.pop(pick_index)
                        books.append(candidate)
                        story_id = int(candidate.get("id") or 0)
                        if story_id:
                            used_ids.add(story_id)
                            have_ids.add(story_id)
                    donor["books"] = donor_books
            if books:
                if existing is not None:
                    existing["books"] = books
                else:
                    sections.append({
                        "key": key,
                        "title": definition["title"],
                        "subtitle": definition.get("subtitle") or "",
                        "four_pack": bool(definition.get("four_pack")),
                        "books": books,
                    })
        # Explicit new-writer exposure: give new authors a small share of the
        # headline discovery rails while preserving the English quota.
        new_writer_ids = {
            int(entry.get("id") or 0)
            for entry in ranked
            if entry.get("new_writer") and int(entry.get("id") or 0) > 0
        }
        if new_writer_ids:
            for target_key in ("recommended_for_you", "new_releases", "trending_now"):
                target_section = next(
                    (row for row in sections if row.get("key") == target_key), None
                )
                if not target_section:
                    continue
                target_books = list(target_section.get("books") or [])
                target_slots = max(1, int(round(len(target_books) * 0.15)))
                current_new = sum(
                    1 for item in target_books
                    if int(item.get("id") or 0) in new_writer_ids
                )
                if current_new >= target_slots:
                    continue
                fresh_new = [
                    entry for entry in ranked
                    if int(entry.get("id") or 0) in new_writer_ids
                    and int(entry.get("id") or 0) not in used_ids
                ]
                for entry in fresh_new:
                    if current_new >= target_slots:
                        break
                    card = _entry_card(entry)
                    if card is None:
                        continue
                    replaced = False
                    for index in range(len(target_books) - 1, -1, -1):
                        existing_book = target_books[index]
                        if int(existing_book.get("id") or 0) in new_writer_ids:
                            continue
                        trial = target_books[:index] + target_books[index + 1:] + [card]
                        if not _quota_ok(trial):
                            continue
                        target_books = trial
                        used_ids.add(int(card.get("id") or 0))
                        current_new += 1
                        replaced = True
                        break
                    if not replaced:
                        break
                target_section["books"] = target_books
        sections = [section for section in sections if section.get("books")]
        section_order = {
            str(row.get("key") or ""): index
            for index, row in enumerate(HOME_SECTIONS)
        }
        sections.sort(
            key=lambda section: section_order.get(str(section.get("key") or ""), len(section_order))
        )
        sections = [section for section in sections if section["books"]]
        quota_shortages = []
        for section in sections:
            section_limit = section_limits.get(str(section.get("key") or ""), 15)
            quota_shortages.extend(self._quota_shortages(
                [section],
                limit=section_limit,
                english_only=english_only_new_user,
                items_key="books",
            ))
        if not sections and verified_english_inventory == 0:
            quota_shortages.append({
                "section": "feed",
                "requested": requested_home_count,
                "delivered": 0,
                "required_english": required_home_english,
                "delivered_english": 0,
                "short_by": required_home_english,
                "reason": "no_verified_english_inventory",
            })
        hero = self._shuffle_row_languages(hero)
        for section in sections:
            section["books"] = self._shuffle_row_languages(
                list(section.get("books") or [])
            )
        return {
            "hero": hero,
            "sections": sections,
            "ranked_ids": [int(entry["id"]) for entry in ranked],
            "personalized": personalized,
            "english_only_new_user": english_only_new_user,
            "language_behavior": language_behavior,
            "language_mix": home_language_mix,
            "reason": self._personal_reason(ctx),
            "ollama_used": ollama_used,
            "stage": getattr(self, "_stage", None) or reco_pipeline.stage_payload("first_visit"),
            "sources": (getattr(self, "_pipeline_stats", {}) or {}).get("by_source", {}),
            "candidate_pool": getattr(self, "_pipeline_stats", {}) or {},
            "exposure_fallback_level": exposure_fallback_level,
            "quota_shortages": quota_shortages,
            "country": country_name,
            "country_code": country_code,
        }

    # Editorial shelves prefer their curated pool first, then the ranking order.
    EDITORIAL_BUCKETS = {
        "featured": "wingsaga_featured",
        "editors_picks": "wingsaga_editors_picks",
    }

    @staticmethod
    def _bucket(entry: dict[str, Any]) -> str:
        book = entry.get("book")
        return str(_row_get(book, "section_name") or "").strip().casefold()

    def _shelf(
        self,
        ranked: list[dict[str, Any]],
        *,
        mode: str,
        key: str = "",
        genres: tuple[str, ...] = (),
        tags: tuple[str, ...] = (),
        completed_only: bool = False,
        for_home_feed: bool = False,
    ) -> tuple[list[dict[str, Any]], Callable[[dict[str, Any]], bool] | None]:
        """Order the shared ranking for one home-shelf intent.

        Returns the shelf order plus the shelf's eligibility predicate. Callers
        top a short shelf up from the same order and then from the whole
        ranking, so a shelf can never render fewer cards than its limit.
        """
        mode = str(mode or "personalized").strip().lower()

        def normalize_genre_set(values: Any) -> set[str]:
            normalized: set[str] = set()
            for value in values or ():
                raw = str(value or "").strip()
                if not raw:
                    continue
                normalized.add(raw.casefold())
                canonical = canonical_genre(raw)
                if canonical:
                    normalized.add(canonical.casefold())
            return normalized

        wanted = normalize_genre_set(genres)
        wanted_tags = {str(tag).strip().casefold() for tag in tags if str(tag).strip()}

        def parts(entry: dict[str, Any]) -> dict[str, float]:
            return entry.get("components") or {}

        if mode == "fresh":
            score_weight = 0.65 if for_home_feed else 0.35
            return (
                sorted(
                    ranked,
                    key=lambda entry: float(entry.get("score", 0.0)) * score_weight
                    + parts(entry).get("freshness", 0.0) * (1.0 - score_weight),
                    reverse=True,
                ),
                (
                    None
                    if for_home_feed
                    else lambda entry: float(entry.get("age_days", 9999.0)) <= 120.0
                ),
            )

        if mode == "completed":
            return (
                sorted(
                    ranked,
                    key=lambda entry: float(entry.get("score", 0.0))
                    + (0.5 if int(_row_get(entry.get("book"), "is_completed") or 0) else 0.0),
                    reverse=True,
                ),
                lambda entry: bool(int(_row_get(entry.get("book"), "is_completed") or 0)),
            )

        if mode == "tag" and wanted_tags:
            def tag_match(entry: dict[str, Any]) -> bool:
                entry_tags = {
                    str(tag).strip().casefold()
                    for tag in (entry.get("tags") or ())
                    if str(tag).strip()
                }
                if not entry_tags.intersection(wanted_tags):
                    return False
                return not completed_only or bool(
                    int(_row_get(entry.get("book"), "is_completed") or 0)
                )

            return (
                sorted(
                    ranked,
                    key=lambda entry: float(entry.get("score", 0.0))
                    + (0.15 if tag_match(entry) else 0.0),
                    reverse=True,
                ),
                tag_match,
            )

        if mode == "similar":
            return (
                sorted(
                    ranked,
                    key=lambda entry: float(entry.get("score", 0.0)) * 0.65
                    + parts(entry).get("similar", 0.0) * 0.35,
                    reverse=True,
                ),
                None,
            )

        if mode == "trending":
            # Trending means readers finish it, return to it and rate it well.
            # Raw views are only one small input so unknown 0-view stories do
            # not appear in the trending rows. Stories with almost no reads
            # must never enter Trending.
            min_views = float(self.config.get("trending_min_views") or TRENDING_MIN_VIEWS)
            eligible = [
                entry for entry in ranked
                if _as_float(_row_get(entry.get("book") or {}, "view_count")) >= min_views
            ]
            if len(eligible) < 5:
                eligible = ranked
            return (
                sorted(
                    eligible,
                    key=lambda entry: float(entry.get("score", 0.0)) * 0.18
                    + parts(entry).get("quality", 0.0) * 0.24
                    + parts(entry).get("engagement", 0.0) * 0.42
                    + parts(entry).get("freshness", 0.0) * 0.11
                    + parts(entry).get("regional", 0.0) * 0.05,
                    reverse=True,
                ),
                None,
            )

        if mode == "engagement":
            score_weight = 0.65 if for_home_feed else 0.20
            engagement_weight = 0.25 if for_home_feed else 0.55
            regional_weight = 0.10 if for_home_feed else 0.25
            return (
                sorted(
                    ranked,
                    key=lambda entry: float(entry.get("score", 0.0)) * score_weight
                    + parts(entry).get("quality", 0.0) * 0.12
                    + parts(entry).get("engagement", 0.0) * engagement_weight
                    + parts(entry).get("regional", 0.0) * regional_weight,
                    reverse=True,
                ),
                None,
            )

        if mode == "genre" and wanted:
            def entry_genre_set(entry: dict[str, Any]) -> set[str]:
                values = list(entry.get("genres") or ())
                book = entry.get("book") or {}
                for field_name in ("genre", "primary_genre", "secondary_genre"):
                    value = _row_get(book, field_name)
                    if value:
                        values.append(value)
                return normalize_genre_set(values)

            def affinity(entry: dict[str, Any]) -> float:
                entry_genres = entry_genre_set(entry)
                if not entry_genres:
                    return 0.0
                return len(entry_genres & wanted) / max(1, len(wanted))

            score_weight = 0.55 if for_home_feed else 0.25
            affinity_weight = 0.30 if for_home_feed else 0.60
            return (
                sorted(
                    ranked,
                    key=lambda entry: float(entry.get("score", 0.0)) * score_weight
                    + affinity(entry) * affinity_weight
                    + parts(entry).get("genre", 0.0) * 0.15,
                    reverse=True,
                ),
                lambda entry: bool(entry_genre_set(entry) & wanted),
            )

        if mode == "editorial":
            bucket = self.EDITORIAL_BUCKETS.get(key, "")
            if bucket:
                score_weight = 0.70 if for_home_feed else 0.40
                return (
                    sorted(
                        ranked,
                        key=lambda entry: float(entry.get("score", 0.0)) * score_weight
                        + (1.0 - score_weight if self._bucket(entry) == bucket else 0.0),
                        reverse=True,
                    ),
                    (
                        None
                        if for_home_feed
                        else lambda entry: self._bucket(entry) == bucket
                    ),
                )

        # ``personalized`` (and any unknown mode) keeps the reader's own order.
        return ranked, None

    def _mix_exploration(
        self,
        items: list[dict[str, Any]],
        ranked: list[dict[str, Any]],
        ctx: dict[str, Any],
        used: set[int],
    ) -> list[dict[str, Any]]:
        """Replace ~20% of a personalised row with outside-genre stories."""
        top_genres = {
            name for name, _weight in sorted(
                (ctx.get("genres") or {}).items(),
                key=lambda pair: pair[1],
                reverse=True,
            )[:3]
        }
        if not top_genres:
            return items
        target = max(1, int(round(len(items) * 0.2)))
        exploring = [
            entry for entry in ranked
            if not (set(entry.get("genres") or ()) & top_genres)
        ]
        picked = self._pick(
            exploring,
            limit=target,
            author_limit=3,
            exclude_ids=used,
        )
        if not picked:
            return items
        # Keep the strongest head, then append the exploration picks.
        keep = max(1, len(items) - len(picked))
        return items[:keep] + picked

    def _personal_reason(self, ctx: dict[str, Any]) -> str:
        search_language = str(ctx.get("search_language") or "")
        if search_language:
            return f"{language_label(search_language)} stories from your search"
        genres = ctx.get("genres") or {}
        if genres:
            top = max(genres, key=genres.get)
            if top:
                return f"Because you like {top.title()}"
        terms = ctx.get("search_terms") or []
        if terms:
            return f"Based on your search for {terms[0].title()}"
        return "Based on the stories you engage with"
