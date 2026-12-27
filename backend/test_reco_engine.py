import copy
import logging
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app.services import regional_config
from app.services.home_sections import HOME_SECTIONS
from app.services.reco_engine import (
    ENGLISH_HOME_SHARE,
    LANGUAGE_MIX_CAP,
    LANGUAGE_REPEAT_CAP,
    RecommendationEngine,
    _decayed_weight,
    _english_quota,
    _tfidf_cosine_scores,
    language_mix_share,
    search_language,
)


class RecommendationEngineSectionTests(unittest.TestCase):
    def make_engine(self, stories, *, has_language_behavior=False):
        engine = RecommendationEngine.__new__(RecommendationEngine)
        engine.fetch_all = lambda *args, **kwargs: []
        engine.execute_write = lambda *args, **kwargs: (0, 0)
        engine.use_sqlite = True
        engine.logger = logging.getLogger("test.reco_engine")
        engine.settings = lambda: None
        engine._search_language = ""
        engine._cold_start_english_only = False
        engine._reader_languages = set()
        engine.config = copy.deepcopy(regional_config.DEFAULT_CONFIG)
        context = {
            "completed": set(),
            "genres": {},
            "tags": {},
            "languages": {},
            "search_terms": [],
            "recent_book": None,
            "language_preference": "",
            # Most tests describe a returning reader. Cold-start defaults are
            # covered explicitly below.
            "has_behavior": True,
            "has_language_behavior": has_language_behavior,
        }
        ranked = []
        for index, story in enumerate(stories, start=1):
            genre = story.get("genre", "Fantasy")
            language = regional_config.normalize_language(story.get("language", "English"))
            book = {
                "id": index,
                "user_id": story.get("user_id", index),
                "title": story.get("title", f"Story {index}"),
                "author": f"Author {index}",
                "description": "",
                "cover_path": "",
                "author_country": story.get("author_country", ""),
                "genre": genre,
                "primary_genre": genre,
                "secondary_genre": "",
                "language": story.get("language", "English"),
                "is_completed": story.get("is_completed", True),
            }
            ranked.append({
                "id": index,
                "score": float(len(stories) - index),
                "book": book,
                "language": language,
                "genres": {genre.casefold()},
                "tags": set(story.get("tags", {
                    "arranged-marriage",
                    "forced-proximity",
                    "new-realms",
                    "instant-escape",
                    "old-flames",
                    "second-chance",
                    "new-beginnings",
                })),
                "age_days": float(index),
                "components": {
                    "regional": float(story.get("regional", 0.0)),
                    "engagement": float(story.get("engagement", 0.0)),
                    "freshness": float(story.get("freshness", 0.0)),
                    "genre": 0.0,
                    "language": 0.0,
                    "personalized": 0.0,
                    "search": 0.0,
                    "similar": 0.0,
                },
            })

        engine.reader_context = lambda **kwargs: context
        engine._candidates = lambda uid, excluded, limit=None, **kwargs: [
            entry["book"] for entry in ranked
            if int(entry["id"]) not in excluded
        ][:limit]
        engine._score = lambda candidates, **kwargs: ranked
        return engine

    def test_candidate_pool_combines_recent_and_popular_and_can_filter_english(self):
        queries = []

        def fetch_all(query, params=()):
            queries.append((query, params))
            if "ORDER BY COALESCE" in query:
                return [{"id": 3}, {"id": 2}]
            return [{"id": 5}, {"id": 4}]

        engine = RecommendationEngine.__new__(RecommendationEngine)
        engine.fetch_all = fetch_all
        engine.logger = logging.getLogger("test.reco_engine.candidates")

        candidates = engine._candidates(0, set(), limit=4, english_only=True)

        self.assertEqual([5, 4, 3, 2], [row["id"] for row in candidates])
        self.assertEqual(2, len(queries))
        self.assertTrue(all("b.language" in query for query, _params in queries))
        self.assertIn("view_count", queries[1][0])
        self.assertIn("b.id NOT IN", queries[1][0])

    def test_tfidf_similarity_tokenizes_non_latin_story_text(self):
        documents = {
            1: "මැජික් ආදර කතාව",
            2: "මැජික් ආදර කතාවක්",
            3: "விண்வெளி அறிவியல் கதை",
        }

        scores = _tfidf_cosine_scores(documents, {1: 1.0})

        self.assertGreater(scores.get(2, 0.0), 0.0)
        self.assertNotIn(3, scores)

    def test_requested_languages_are_normalized_and_detected_for_recommendations(self):
        requested = {
            "hindi", "bengali", "urdu", "marathi", "punjabi", "gujarati",
            "bhojpuri", "odia", "sindhi", "nepali", "magahi", "sinhala",
        }
        india_languages = set(
            regional_config.DEFAULT_COUNTRIES["IN"]["languages"]
        )
        self.assertTrue(requested.difference({"sinhala", "nepali"}).issubset(india_languages))
        self.assertIn("sinhala", regional_config.DEFAULT_COUNTRIES["LK"]["languages"])
        self.assertIn("nepali", regional_config.DEFAULT_COUNTRIES["NP"]["languages"])
        self.assertEqual("odia", regional_config.normalize_language("odla"))
        self.assertEqual("bhojpuri", regional_config.normalize_language("Bhojpurl"))
        self.assertEqual("punjabi", regional_config.normalize_language("Panjabi"))
        self.assertEqual("gujarati", regional_config.normalize_language("Gujarathi"))
        for language in requested:
            with self.subTest(language=language):
                self.assertEqual(language, search_language([f"{language} stories"]))

        self.assertEqual("bengali", search_language(["বাংলা গল্প"]))
        self.assertEqual("punjabi", search_language(["ਪੰਜਾਬੀ ਕਹਾਣੀ"]))
        self.assertEqual("gujarati", search_language(["ગુજરાતી વાર્તા"]))
        self.assertEqual("odia", search_language(["ଓଡ଼ିଆ କାହାଣୀ"]))

    def test_similar_reader_scores_recommend_unseen_stories_from_nearest_readers(self):
        engine = self.make_engine([])

        def fetch_all(sql, params):
            if "SELECT book_id, SUM(weight) AS weight" in sql:
                return [
                    {"book_id": 1, "weight": 3.0},
                    {"book_id": 2, "weight": 1.0},
                ]
            if "SELECT user_id, book_id, SUM(weight) AS weight" in sql:
                if "user_id<>" in sql:
                    return [
                        {"user_id": 22, "book_id": 1, "weight": 3.0},
                        {"user_id": 22, "book_id": 2, "weight": 1.0},
                    ]
                return [
                    {"user_id": 22, "book_id": 1, "weight": 3.0},
                    {"user_id": 22, "book_id": 2, "weight": 1.0},
                    {"user_id": 22, "book_id": 3, "weight": 2.0},
                ]
            if "AS norm_sq" in sql:
                return [{"user_id": 22, "norm_sq": 14.0}]
            return []

        engine.fetch_all = fetch_all

        scores = engine._similar_reader_scores(11, {3})

        self.assertEqual(scores, {})
        scores = engine._similar_reader_scores(11, set())
        self.assertGreater(scores[3], 0)
        self.assertNotIn(1, scores)
        self.assertNotIn(2, scores)

    def test_readers_like_you_section_uses_collaborative_scores_when_available(self):
        engine = self.make_engine([{} for _ in range(5)])
        engine.config["sections"] = {
            key: key == "readers_like_you"
            for key in engine.config["sections"]
        }
        engine.reader_context = lambda **kwargs: {
            "completed": set(),
            "genres": {},
            "tags": {},
            "languages": {},
            "search_terms": [],
            "recent_book": None,
            "language_preference": "",
            "has_behavior": True,
        }
        engine._similar_reader_scores = lambda uid, excluded_ids: {3: 5.0, 4: 2.0}

        result = engine.build_sections(uid=11, limit=3)

        section = next(
            item for item in result["sections"]
            if item["key"] == "readers_like_you"
        )
        self.assertEqual(section["source"], "similar_readers")
        self.assertEqual([item["id"] for item in section["items"][:2]], [3, 4])

    def test_account_favourite_genres_seed_personalized_reader_context(self):
        engine = self.make_engine([])
        del engine.reader_context
        engine.fetch_all = lambda sql, params: (
            [{"prefs_json": '{"favourite_genres": ["Mystery"]}'}]
            if "SELECT prefs_json" in sql
            else []
        )

        with (
            patch(
                "app.services.reco_engine.reco_store.get_user_preferences",
                return_value=({}, {}),
            ),
            patch(
                "app.services.reco_engine.reco_store.completed_book_ids",
                return_value=set(),
            ),
        ):
            context = engine.reader_context(
                uid=7,
                visitor_id="",
                country_code="",
                language_preference="",
            )

        self.assertEqual(3.0, context["genres"]["mystery"])

    def test_cold_start_defaults_to_english_global_shelves(self):
        genres = ("Fantasy", "Romance", "Mystery", "Science Fiction")
        stories = [
            {"language": "English", "genre": genres[(index - 1) % len(genres)]}
            for index in range(32)
        ]
        engine = self.make_engine(stories)
        engine.reader_context = lambda **kwargs: {
            "completed": set(),
            "genres": {},
            "tags": {},
            "search_terms": [],
            "recent_book": None,
            "language_preference": "",
            "is_new_account": True,
            "has_behavior": False,
        }
        base_score = engine._score
        engine._score = lambda candidates, **kwargs: [
            entry for entry in base_score(candidates, **kwargs)
            if any(int(candidate.get("id") or 0) == int(entry.get("id") or 0) for candidate in candidates)
        ]
        result = engine.build_sections(
            uid=8,
            country_code="LK",
            country_name="Sri Lanka",
            limit=12,
        )
        sections = result["sections"]
        ids = [item["id"] for section in sections for item in section["items"]]
        sections_by_key = {section["key"]: section for section in sections}

        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(section["items"] for section in sections))
        self.assertTrue(all(item["title"].strip() for section in sections for item in section["items"]))
        # Fresh accounts see the English global experience for their first
        # week, regardless of the country mix inferred from IP.
        self.assertIn("global_popular_english", sections_by_key)
        self.assertEqual(
            sections_by_key["global_popular_english"]["title"],
            "Globally Popular English Stories",
        )
        self.assertIn("new_rising", sections_by_key)
        self.assertNotIn("language_sinhala", sections_by_key)
        self.assertNotIn("language_sinhala_fallback", sections_by_key)
        self.assertNotIn("language_tamil_fallback", sections_by_key)
        self.assertTrue(all(
            item["language"].casefold() == "english"
            for item in sections_by_key["global_popular_english"]["items"]
        ))
        self.assertGreaterEqual(len({item["genre"] for item in sections_by_key["for_you"]["items"]}), 3)
        self.assertEqual(len({len(section["items"]) for section in sections}), 1)

    def test_cold_start_excludes_non_english_stories_from_all_shelves(self):
        stories = (
            [{"language": "English"} for _ in range(120)]
            + [{"language": "Sinhala"} for _ in range(120)]
        )
        engine = self.make_engine(stories)
        engine.reader_context = lambda **kwargs: {
            "completed": set(),
            "genres": {},
            "tags": {},
            "search_terms": [],
            "search_language": "",
            "recent_book": None,
            "language_preference": "sinhala",
            "has_behavior": False,
            "has_language_behavior": False,
            "is_new_account": True,
        }
        base_score = engine._score
        engine._score = lambda candidates, **kwargs: [
            entry for entry in base_score(candidates, **kwargs)
            if any(int(candidate.get("id") or 0) == int(entry.get("id") or 0) for candidate in candidates)
        ]

        result = engine.build_sections(
            uid=8,
            country_code="LK",
            country_name="Sri Lanka",
            limit=12,
        )

        self.assertTrue(result["sections"])
        self.assertTrue(all(
            item["language"].casefold() == "english"
            for section in result["sections"]
            for item in section["items"]
        ))

    def test_global_popular_english_shelf_balances_story_genres(self):
        genres = ["Romance"] * 18 + ["Fantasy"] * 8 + ["Mystery"] * 8
        engine = self.make_engine(
            [{"language": "English", "genre": genre} for genre in genres]
        )
        engine.reader_context = lambda **kwargs: {
            "completed": set(),
            "genres": {},
            "tags": {},
            "languages": {},
            "search_terms": [],
            "recent_book": None,
            "language_preference": "",
            "has_behavior": False,
        }

        result = engine.build_sections(limit=15)
        popular = next(
            section for section in result["sections"]
            if section["key"] == "global_popular_english"
        )

        self.assertGreaterEqual(
            len({item["genre"] for item in popular["items"]}),
            3,
        )

    def test_home_feed_sections_are_built_from_recommendation_ranked_candidates(self):
        stories = []
        for definition in HOME_SECTIONS:
            if definition.get("mode") == "genre":
                genre = definition["genres"][0]
                stories.extend(
                    {
                        "language": "English",
                        "genre": genre,
                        "tags": set(),
                        "is_completed": True,
                    }
                    for _ in range(20)
                )
            elif definition.get("strict"):
                stories.extend(
                    {
                        "language": "English",
                        "genre": "Other",
                        "tags": {definition["tags"][0]},
                        "is_completed": True,
                    }
                    for _ in range(20)
                )
        stories.extend(
            {
                "language": "English",
                "genre": "Other",
                "tags": set(),
                "is_completed": True,
            }
            for _ in range(300)
        )
        for index, story in enumerate(stories):
            story.update(
                user_id=index + 1,
                title=f"Candidate Story {index + 1}",
            )
        engine = self.make_engine(stories)
        result = engine.build_home_feed(country_code="LK", country_name="Sri Lanka")

        sections = result["sections"]
        candidate_ids = set(range(1, len(stories) + 1))
        displayed = result["hero"] + [
            book for section in sections for book in section["books"]
        ]
        displayed_ids = [item["id"] for item in displayed]

        section_order = {row["key"]: index for index, row in enumerate(HOME_SECTIONS)}
        self.assertEqual(
            [section["key"] for section in sections],
            sorted(
                (section["key"] for section in sections),
                key=section_order.__getitem__,
            ),
        )
        self.assertEqual(
            {definition["key"] for definition in HOME_SECTIONS},
            {section["key"] for section in sections},
        )
        section_limits = {row["key"]: int(row.get("limit") or 15) for row in HOME_SECTIONS}
        self.assertTrue(all(
            len(section["books"]) == section_limits[section["key"]]
            for section in sections
        ))
        self.assertTrue(all(
            len(section["books"])
            == len({item["id"] for item in section["books"]})
            for section in sections
        ))
        self.assertTrue(all(item["id"] in candidate_ids for item in displayed))
        self.assertTrue(all("recommendation_score" in item for item in displayed))
        self.assertEqual(len(displayed_ids), len(set(displayed_ids)))

    def test_behavior_language_mix_is_applied_by_story_shelf_picker(self):
        stories = (
            [{"language": "Sinhala"} for _ in range(30)]
            + [{"language": "Tamil"} for _ in range(30)]
            + [{"language": "English"} for _ in range(40)]
        )
        engine = self.make_engine(stories)
        engine._reader_languages = {"sinhala", "tamil"}

        for limit in (10, 12, 15):
            items = engine._pick(
                engine._score([], ctx={}, country_code="", country_name="",
                              preferred_language="", lfm_scores={}),
                limit=limit,
            )
            preferred_count = sum(
                item["language"].casefold() in {"sinhala", "tamil"}
                for item in items
            )
            self.assertEqual(round(limit * LANGUAGE_MIX_CAP), preferred_count)
            self.assertEqual(limit, len(items))

    def test_language_mix_requires_meaningful_non_english_signals(self):
        self.assertEqual(0.0, language_mix_share({}))
        self.assertEqual(
            0.0, language_mix_share({"sinhala": 0.0, "english": 12.0})
        )
        self.assertEqual(0.0, language_mix_share({"sinhala": 1.0}))
        self.assertEqual(
            0.0, language_mix_share({}, search_counts={"sinhala": 1})
        )
        self.assertEqual(
            LANGUAGE_MIX_CAP,
            language_mix_share({"sinhala": 3.0, "english": 99.0}),
        )
        self.assertEqual(
            LANGUAGE_MIX_CAP,
            language_mix_share({}, search_counts={"sinhala": 3}),
        )

    def test_active_search_languages_share_the_non_english_forty_percent(self):
        one = language_mix_share({}, search_counts={"sinhala": 3})
        several = language_mix_share(
            {}, search_counts={"sinhala": 3, "tamil": 3, "hindi": 3}
        )
        self.assertEqual(LANGUAGE_MIX_CAP, one)
        self.assertEqual(LANGUAGE_MIX_CAP, several)

    def test_home_language_mix_is_english_only_until_non_english_activity(self):
        engine = self.make_engine([])
        fresh_context = {
            "uid": 1,
            "is_new_account": True,
            "languages": {},
            "language_search_counts": {},
            "has_interaction_history": False,
        }
        self.assertEqual({"english": 1.0}, engine._home_language_mix(fresh_context))
        engine._search_language = "english"
        self.assertEqual({"english": 1.0}, engine._home_language_mix(fresh_context))
        engine._search_language = ""
        searched_new_reader = {
            **fresh_context,
            "has_interaction_history": True,
            "has_language_activity": True,
            "has_language_behavior": True,
            "language_search_counts": {"sinhala": 3.0},
        }
        self.assertFalse(engine._english_only_for_reader(searched_new_reader))
        self.assertEqual(
            {"english": ENGLISH_HOME_SHARE, "sinhala": LANGUAGE_MIX_CAP},
            engine._home_language_mix(searched_new_reader),
        )
        self.assertEqual(
            {"english": ENGLISH_HOME_SHARE, "sinhala": LANGUAGE_MIX_CAP},
            engine._home_language_mix({
                **fresh_context,
                "is_new_account": False,
                "has_interaction_history": True,
                "languages": {"sinhala": 3.0},
            }),
        )
        three_language_mix = engine._home_language_mix({
            **fresh_context,
            "is_new_account": False,
            "has_interaction_history": True,
            "languages": {"sinhala": 3.0, "tamil": 3.0, "hindi": 3.0},
        })
        self.assertEqual({"english", "hindi", "sinhala", "tamil"}, set(three_language_mix))
        self.assertAlmostEqual(ENGLISH_HOME_SHARE, three_language_mix["english"])
        for language in ("hindi", "sinhala", "tamil"):
            self.assertAlmostEqual(LANGUAGE_MIX_CAP / 3, three_language_mix[language])

    def test_language_mix_weights_frequent_search_languages_more(self):
        engine = self.make_engine([])
        mix = engine._home_language_mix({
            "uid": 1,
            "has_interaction_history": True,
            "languages": {"sinhala": 1.0, "tamil": 3.0},
            "language_search_counts": {"sinhala": 1.0, "tamil": 3.0},
        })

        self.assertAlmostEqual(ENGLISH_HOME_SHARE, mix["english"])
        self.assertAlmostEqual(LANGUAGE_MIX_CAP * 0.25, mix["sinhala"])
        self.assertAlmostEqual(LANGUAGE_MIX_CAP * 0.75, mix["tamil"])

    def test_language_activity_decays_so_recent_taste_wins(self):
        today = datetime.now(timezone.utc).date()
        old = (today - timedelta(days=90)).isoformat()
        recent = today.isoformat()

        # Ninety-day-old Sinhala reading barely counts next to today's English.
        old_sinhala = _decayed_weight(10.0, old, 14)
        recent_english = _decayed_weight(10.0, recent, 14)
        self.assertLess(old_sinhala, 0.2)
        self.assertAlmostEqual(10.0, recent_english, 3)
        self.assertEqual(
            0.0,
            language_mix_share({"sinhala": old_sinhala, "english": recent_english}),
        )
        self.assertEqual(
            LANGUAGE_MIX_CAP,
            language_mix_share({
                "sinhala": _decayed_weight(10.0, recent, 14),
                "english": recent_english,
            }),
        )
        # Unknown dates keep their full weight instead of being dropped.
        self.assertEqual(4.0, _decayed_weight(4.0, "", 14))
        self.assertEqual(4.0, _decayed_weight(4.0, "not-a-date", 14))

    def test_recent_searches_outweigh_old_ones(self):
        today = datetime.now(timezone.utc).date()
        engine = self.make_engine([])
        counts = engine._language_search_counts([
            ("Sinhala books", (today - timedelta(days=120)).isoformat(), 8),
            ("Tamil books", today.isoformat(), 5),
        ])

        self.assertGreater(counts.get("tamil", 0.0), 0.9)
        self.assertLess(counts.get("sinhala", 0.0), 0.05)
        self.assertEqual(
            LANGUAGE_MIX_CAP,
            language_mix_share({}, search_counts=counts),
        )
        self.assertGreater(counts["tamil"], counts["sinhala"])

    def test_searched_language_leads_every_shelf_without_sibling_dilution(self):
        # "Tamil books" must stay Tamil-first on every rail even though the
        # legacy related-language group also contains Sinhala.
        stories = (
            [{"language": "Tamil", "user_id": index + 1} for index in range(200)]
            + [{"language": "Sinhala", "user_id": index + 201} for index in range(200)]
            + [{"language": "English", "user_id": index + 401} for index in range(400)]
        )
        engine = self.make_engine(stories)
        for entry in engine._score([], ctx={}):
            entry["age_days"] = 0
        context = {
            "completed": set(),
            "genres": {},
            "tags": {},
            "search_terms": ["tamil novels"],
            "search_language": "tamil",
            "language_search_counts": {"tamil": 3.0},
            "languages": {"tamil": 3.0},
            "recent_book": None,
            "language_preference": "",
            "has_behavior": True,
        }
        engine.reader_context = lambda **kwargs: context

        result = engine.build_home_feed(country_code="LK", country_name="Sri Lanka")

        self.assertTrue(result["sections"])
        for section in result["sections"]:
            languages = [item["language"].casefold() for item in section["books"]]
            english_required = (3 * len(languages) + 4) // 5
            self.assertLessEqual(
                languages.count("tamil"),
                len(languages) - english_required,
                section["key"],
            )
            self.assertGreaterEqual(
                languages.count("english"), english_required, section["key"]
            )

    def test_story_shelf_picker_reserves_the_readers_language_ratio(self):
        stories = (
            [{"language": "Sinhala"} for _ in range(40)]
            + [{"language": "English"} for _ in range(60)]
        )
        engine = self.make_engine(stories)
        engine._reader_languages = {"sinhala"}
        engine._language_weights = {"sinhala": 30.0, "english": 70.0}
        engine._language_mix_share = 0.3
        ranked = engine._score(
            [], ctx={}, country_code="", country_name="",
            preferred_language="", lfm_scores={},
        )

        items = engine._pick(ranked, limit=10, author_limit=10)
        sinhala_count = sum(
            item["language"].casefold() == "sinhala" for item in items
        )
        self.assertEqual(4, sinhala_count)
        self.assertEqual(10, len(items))

    def test_reading_history_alone_reserves_language_stories_on_every_shelf(self):
        stories = [
            {
                "language": "Sinhala" if index % 2 else "English",
                "genre": ("Fantasy", "Romance", "Mystery")[index % 3],
            }
            for index in range(400)
        ]
        engine = self.make_engine(stories)
        for entry in engine._score([], ctx={}):
            entry["age_days"] = 0
        context = {
            "completed": set(),
            "genres": {},
            "tags": {},
            "languages": {"sinhala": 60.0, "english": 40.0},
            "search_terms": [],
            "search_language": "",
            "language_mix_share": 0.4,
            "recent_book": None,
            "language_preference": "",
            "has_behavior": True,
        }
        engine.reader_context = lambda **kwargs: context

        result = engine.build_home_feed(country_code="LK", country_name="Sri Lanka")

        self.assertTrue(result["sections"])
        for section in result["sections"]:
            languages = [book["language"].casefold() for book in section["books"]]
            self.assertIn("sinhala", languages, section["key"])
            self.assertIn("english", languages, section["key"])

    def test_read_language_affinity_changes_the_personalized_rank(self):
        stories = [
            {"language": "Sinhala", "title": "Sinhala Story"},
            {"language": "English", "title": "English Story"},
        ]
        engine = self.make_engine(stories)
        engine._regional_engagement = lambda *args, **kwargs: {}
        engine._tags = lambda *args, **kwargs: {}
        candidates = [
            {
                "id": index,
                "user_id": index,
                "title": story["title"],
                "description": "",
                "language": story["language"],
                "primary_genre": "Fantasy",
                "secondary_genre": "",
                "genre": "Fantasy",
                "view_count": 1,
                "likes_count": 1,
                "rating": 4,
            }
            for index, story in enumerate(stories, start=1)
        ]
        score = RecommendationEngine._score.__get__(
            engine, RecommendationEngine
        )

        ranked = score(
            candidates,
            ctx={"languages": {"sinhala": 5.0}, "genres": {}, "tags": {},
                 "search_terms": [], "recent_book": None},
            country_code="",
            country_name="",
            preferred_language="",
            lfm_scores={},
        )

        self.assertEqual("Sinhala Story", ranked[0]["book"]["title"])

    def test_every_home_feed_shelf_uses_the_reader_language_mix(self):
        stories = (
            [{"language": "Sinhala", "user_id": index + 1} for index in range(350)]
            + [{"language": "English", "user_id": index + 351} for index in range(350)]
        )
        engine = self.make_engine(stories)
        context = {
            "completed": set(),
            "genres": {},
            "tags": {},
            "languages": {},
            "search_terms": ["sinhala books"],
            "search_language": "sinhala",
            "language_search_counts": {"sinhala": 3.0},
            "languages": {"sinhala": 3.0},
            "recent_book": None,
            "language_preference": "",
            "has_behavior": True,
        }
        engine.reader_context = lambda **kwargs: context

        result = engine.build_home_feed(uid=1, country_code="LK", country_name="Sri Lanka")

        section_order = {row["key"]: index for index, row in enumerate(HOME_SECTIONS)}
        self.assertEqual(
            [row["key"] for row in result["sections"]],
            sorted(
                (row["key"] for row in result["sections"]),
                key=section_order.__getitem__,
            ),
        )
        for section in result["sections"]:
            books = section["books"]
            preferred = sum(
                regional_config.normalize_language(book["language"]) == "sinhala"
                for book in books
            )
            self.assertGreaterEqual(
                (len(books) - preferred) / len(books),
                0.6,
                msg=f"Sinhala search mix missing from {section['key']}",
            )

    def test_shelf_intents_do_not_override_the_personalized_rank(self):
        engine = self.make_engine([])
        ranked = [
            {
                "id": 1,
                "score": 0.9,
                "age_days": 10,
                "genres": {"fantasy"},
                "components": {
                    "freshness": 0.0,
                    "engagement": 0.0,
                    "regional": 0.0,
                    "genre": 0.0,
                },
                "book": {"id": 1, "section_name": "other", "is_completed": 1},
            },
            {
                "id": 2,
                "score": 0.2,
                "age_days": 10,
                "genres": {"fantasy"},
                "components": {
                    "freshness": 1.0,
                    "engagement": 1.0,
                    "regional": 1.0,
                    "genre": 1.0,
                },
                "book": {"id": 2, "section_name": "featured", "is_completed": 1},
            },
        ]

        for mode, key, genres in (
            ("fresh", "", ()),
            ("engagement", "", ()),
            ("genre", "", ("fantasy",)),
            ("editorial", "featured", ()),
            ("completed", "", ()),
        ):
            ordered, _predicate = engine._shelf(
                ranked, mode=mode, key=key, genres=genres, for_home_feed=True
            )
            self.assertEqual(1, ordered[0]["id"], msg=f"{mode} shelf lost reader ranking")

    def test_language_shelf_reserves_english_quota_and_uses_matching_stories(self):
        stories = [
            {"language": "English", "genre": "Fantasy" if index % 2 else "Mystery"}
            for index in range(18)
        ]
        stories.extend(
            {"language": "Sinhala", "genre": "Romance"}
            for _ in range(4)
        )
        engine = self.make_engine(stories, has_language_behavior=True)
        ranked = engine._score([], ctx={})
        items = engine._balance_section_languages(
            [],
            ranked,
            {"sinhala"},
            12,
            language_mix={"english": 0.6, "sinhala": 0.4},
        )
        languages = [item["language"].casefold() for item in items]
        self.assertEqual(12, len(items))
        self.assertEqual(8, languages.count("english"))
        self.assertEqual(4, languages.count("sinhala"))

    def test_tag_shelf_filters_to_related_recommendations(self):
        stories = [
            {"tags": {"arranged-marriage"}},
            {"tags": {"forced-proximity"}},
            {"tags": {"new-realms"}},
            {"tags": set()},
        ]
        engine = self.make_engine(stories)
        ordered, predicate = engine._shelf(
            engine._score([], ctx={}),
            mode="tag",
            tags=("arranged-marriage", "forced-proximity"),
        )

        self.assertEqual([1, 2, 3, 4], [entry["id"] for entry in ordered])
        self.assertEqual([True, True, False, False], [predicate(entry) for entry in ordered])

    def test_strict_home_shelf_does_not_backfill_unrelated_stories(self):
        stories = [
            {"tags": {"arranged-marriage"} if index % 2 else {"forced-proximity"}}
            for index in range(8)
        ]
        stories.extend({"tags": set()} for _ in range(192))
        engine = self.make_engine(stories)

        result = engine.build_home_feed(country_code="LK", country_name="Sri Lanka")
        arranged = next(
            (
                section for section in result["sections"]
                if section["key"] == "arranged_by_force"
            ),
            None,
        )
        if arranged is None:
            self.assertFalse(any(story["tags"] for story in stories))
            return
        matching_ids = {
            index + 1 for index, story in enumerate(stories)
            if story["tags"] & {"arranged-marriage", "forced-proximity"}
        }

        self.assertTrue(arranged["books"])
        self.assertTrue(all(book["id"] in matching_ids for book in arranged["books"]))

    def test_search_language_detects_native_scripts_and_explicit_names(self):
        self.assertEqual(
            "sinhala",
            search_language([chr(0x0D85)]),
        )
        self.assertEqual("tamil", search_language(["Tamil books"]))
        self.assertEqual("hindi", search_language(["Hindi books"]))
        self.assertEqual("hindi", search_language([chr(0x0939)]))
        self.assertEqual(
            "sinhala",
            search_language(["mystery stories", "Sinhala books"]),
        )
        self.assertEqual("", search_language(["fantasy novels"]))

    def test_search_language_from_exact_book_title_uses_book_language(self):
        engine = self.make_engine([])
        engine.fetch_all = lambda sql, params: (
            [{"language": "Hindi"}]
            if params[0].casefold() == "a lost story" else []
        )

        self.assertEqual(
            "hindi",
            engine._search_language_from_titles(["A Lost Story"]),
        )

    def test_search_language_mix_reaches_every_general_home_shelf(self):
        stories = [
            {
                "language": "Sinhala" if index % 2 else "English",
                "genre": ("Fantasy", "Romance", "Mystery")[index % 3],
            }
            for index in range(400)
        ]
        engine = self.make_engine(stories)
        context = {
            "completed": set(),
            "genres": {},
            "tags": {},
            "search_terms": ["sinhala books"],
            "search_language": "sinhala",
            "language_search_counts": {"sinhala": 3.0},
            "languages": {"sinhala": 3.0},
            "recent_book": None,
            "language_preference": "",
            "has_behavior": True,
        }
        engine.reader_context = lambda **kwargs: context

        result = engine.build_sections(
            country_code="LK",
            country_name="Sri Lanka",
            limit=12,
        )

        general_sections = [
            section for section in result["sections"]
            if not section["key"].startswith("language_")
        ]
        self.assertTrue(general_sections)
        for section in general_sections:
            languages = [
                item["language"].casefold() for item in section["items"]
            ]
            english_required = (3 * len(languages) + 4) // 5
            self.assertGreaterEqual(
                sum(language == "sinhala" for language in languages),
                len(languages) - english_required,
                section["key"],
            )
            self.assertGreaterEqual(
                sum(language == "english" for language in languages),
                english_required,
                section["key"],
            )

    def test_language_search_reaches_every_home_shelf(self):
        # A small non-English catalogue used to be consumed by the first two
        # rows, leaving the other rails identical. Every shelf has to reflect
        # the searched language.
        genres = ("Fantasy", "Romance", "Mystery", "Horror", "Action")
        stories = [
            {
                "language": "Sinhala" if index % 18 == 0 else "English",
                "genre": genres[index % len(genres)],
                "user_id": index + 1,
            }
            for index in range(400)
        ]
        engine = self.make_engine(stories)
        context = {
            "completed": set(),
            "genres": {},
            "tags": {},
            "search_terms": ["sinhala"],
            "search_language": "sinhala",
            "language_search_counts": {"sinhala": 3.0},
            "languages": {"sinhala": 3.0},
            "recent_book": None,
            "language_preference": "",
            "has_behavior": True,
        }
        engine.reader_context = lambda **kwargs: context

        result = engine.build_home_feed(
            country_code="LK", country_name="Sri Lanka"
        )

        self.assertTrue(result["sections"])
        all_ids: list[int] = []
        for section in result["sections"]:
            languages = [item["language"].casefold() for item in section["books"]]
            self.assertGreaterEqual(
                languages.count("english"),
                (3 * len(languages) + 4) // 5,
                section["key"],
            )
            all_ids.extend(int(item["id"]) for item in section["books"])
        all_ids.extend(int(item["id"]) for item in result["hero"])
        self.assertTrue(any(
            item["language"].casefold() == "sinhala"
            for item in result["hero"]
        ) or any(
            item["language"].casefold() == "sinhala"
            for section in result["sections"]
            for item in section["books"]
        ))
        self.assertEqual(len(all_ids), len(set(all_ids)))
        self.assertIn("search", result["reason"].casefold())

        # Sparse language inventory is spread without repeating stories.
        sparse_stories = [
            {
                "language": "Sinhala" if index < 12 else "English",
                "genre": genres[index % len(genres)],
                "user_id": index + 1,
            }
            for index in range(400)
        ]
        sparse_engine = self.make_engine(sparse_stories)
        sparse_engine.reader_context = lambda **kwargs: context
        sparse = sparse_engine.build_home_feed(
            country_code="LK", country_name="Sri Lanka"
        )
        sparse_ids = [
            int(item["id"])
            for section in sparse["sections"]
            for item in section["books"]
        ]
        sparse_ids.extend(int(item["id"]) for item in sparse["hero"])
        for section in sparse["sections"]:
            self.assertEqual(len(section["books"]), len({
                int(item["id"]) for item in section["books"]
            }))
        self.assertEqual(len(sparse_ids), len(set(sparse_ids)))
        self.assertTrue(any(
            item["language"].casefold() == "sinhala"
            for section in sparse["sections"]
            for item in section["books"]
        ))

    def test_website_home_feed_keeps_language_mix_in_every_shelf(self):
        genres = (
            "Fantasy", "Romance", "Mystery", "Science Fiction",
            "Horror", "Action", "Contemporary Romance",
            "Dark Romance", "LGBTQ+", "Werewolves & Shifters",
        )
        for search_language_value, preferred_languages in (
            ("sinhala", {"sinhala"}),
            ("tamil", {"tamil"}),
            ("hindi", {"hindi"}),
            ("bengali", {"bengali"}),
            ("urdu", {"urdu"}),
            ("marathi", {"marathi"}),
            ("punjabi", {"punjabi"}),
            ("gujarati", {"gujarati"}),
            ("bhojpuri", {"bhojpuri"}),
            ("odia", {"odia"}),
            ("sindhi", {"sindhi"}),
            ("nepali", {"nepali"}),
            ("magahi", {"magahi"}),
        ):
            with self.subTest(search_language=search_language_value):
                story_languages = ("English", search_language_value.title())
                stories = []
                for language in story_languages:
                    for genre in genres:
                        stories.extend(
                            {
                                "language": language,
                                "genre": genre,
                                "tags": set(),
                                "is_completed": True,
                            }
                            for _ in range(25)
                        )
                    for tag in (
                        "arranged-marriage",
                        "new-realms",
                        "instant-escape",
                        "old-flames",
                    ):
                        stories.extend(
                            {
                                "language": language,
                                "genre": "Other",
                                "tags": {tag},
                                "is_completed": True,
                            }
                            for _ in range(25)
                        )
                for index, story in enumerate(stories):
                    story["user_id"] = index + 1
                engine = self.make_engine(stories)
                for entry in engine._score([], ctx={}):
                    entry["age_days"] = 0
                context = {
                    "completed": set(),
                    "genres": {},
                    "tags": {},
                    "search_terms": [f"{search_language_value} novels"],
                    "search_language": search_language_value,
                    "language_search_counts": {search_language_value: 3.0},
                    "languages": {search_language_value: 3.0},
                    "is_new_account": True,
                    "has_interaction_history": True,
                    "has_language_activity": True,
                    "has_language_behavior": True,
                    "recent_book": None,
                    "language_preference": "",
                    "has_behavior": True,
                }
                engine.reader_context = lambda **kwargs: context

                result = engine.build_home_feed(
                    uid=8,
                    country_code="IN",
                    country_name="India",
                )

                self.assertFalse(result["english_only_new_user"])
                self.assertEqual(ENGLISH_HOME_SHARE, result["language_mix"]["english"])
                self.assertTrue(result["sections"])
                shelves = [{"key": "hero", "books": result["hero"]}]
                shelves.extend(result["sections"])
                seen_ids = set()
                found_preferred_language = False
                for section in shelves:
                    books = section["books"]
                    row_languages = [
                        book["language"].casefold() for book in books
                    ]
                    if len(set(row_languages)) > 1:
                        self.assertNotEqual(
                            row_languages[0],
                            row_languages[1],
                            section["key"],
                        )
                    english_count = sum(
                        book["language"].casefold() == "english" for book in books
                    )
                    self.assertGreaterEqual(
                        english_count,
                        (3 * len(books) + 4) // 5,
                        section["key"],
                    )
                    if section["key"] == "india_blended":
                        self.assertNotIn("mix", section)
                    for book in books:
                        self.assertNotIn(int(book["id"]), seen_ids, section["key"])
                        seen_ids.add(int(book["id"]))
                        if book["language"].casefold() in preferred_languages:
                            found_preferred_language = True
                self.assertTrue(found_preferred_language, search_language_value)

    def test_website_cold_start_feed_uses_only_english_books(self):
        genres = ("Fantasy", "Romance", "Mystery", "Science Fiction")
        stories = [
            {
                "language": "English" if index % 2 else "Sinhala",
                "genre": genres[index % len(genres)],
                "user_id": index + 1,
            }
            for index in range(800)
        ]
        engine = self.make_engine(stories)
        context = {
            "completed": set(),
            "genres": {},
            "tags": {},
            "search_terms": [],
            "search_language": "",
            "recent_book": None,
            "language_preference": "",
            "has_behavior": False,
            "is_new_account": True,
        }
        engine.reader_context = lambda **kwargs: context
        base_score = engine._score
        engine._score = lambda candidates, **kwargs: [
            entry for entry in base_score(candidates, **kwargs)
            if any(int(candidate.get("id") or 0) == int(entry.get("id") or 0) for candidate in candidates)
        ]

        result = engine.build_home_feed(uid=8, country_code="LK", country_name="Sri Lanka")
        self.assertTrue(result["english_only_new_user"])
        self.assertEqual({"english": 1.0}, result["language_mix"])
        books = result["hero"] + [
            book for section in result["sections"] for book in section["books"]
        ]

        self.assertTrue(books)
        self.assertTrue(all(book["language"].casefold() == "english" for book in books))

    def test_tamil_search_blends_tamil_and_sinhala_with_english(self):
        stories = (
            [{"language": "Tamil"} for _ in range(40)]
            + [{"language": "Sinhala"} for _ in range(40)]
            + [{"language": "English"} for _ in range(40)]
        )
        engine = self.make_engine(stories)
        engine._search_language = "tamil"
        ranked = engine._score(
            engine._candidates(0, set()),
            ctx={},
            country_code="",
            country_name="",
            preferred_language="",
            lfm_scores={},
        )

        items = engine._pick(ranked, limit=10, author_limit=10)
        preferred_count = sum(
            item["language"].casefold() in {"tamil", "sinhala"} for item in items
        )
        english_count = sum(item["language"].casefold() == "english" for item in items)
        self.assertEqual(4, preferred_count)
        self.assertEqual(6, english_count)

    def test_india_feed_uses_shared_english_quota_without_fixed_mix_metadata(self):
        languages = ["English"] * 6 + ["Hindi"] * 3 + ["Tamil"]
        stories = [
            {
                "language": languages[index % len(languages)],
                "genre": ("Fantasy", "Romance", "Mystery")[index % 3],
                "author_country": "India",
            }
            for index in range(120)
        ]

        result = self.make_engine(stories, has_language_behavior=True).build_sections(
            country_code="IN",
            country_name="India",
            limit=12,
        )
        sections = result["sections"]
        ids = [item["id"] for section in sections for item in section["items"]]

        self.assertEqual(len(ids), len(set(ids)))
        for section in sections:
            books = section["items"]
            english_count = sum(item["language"].casefold() == "english" for item in books)
            self.assertGreaterEqual(
                english_count,
                (3 * len(books) + 4) // 5,
                section["key"],
            )

    def test_india_language_fallback_backfills_rows_without_cross_row_duplicates(self):
        stories = [
            {"language": "English", "genre": "Fantasy", "author_country": "India"}
            for _ in range(60)
        ]
        result = self.make_engine(stories, has_language_behavior=True).build_sections(
            country_code="IN",
            country_name="India",
            limit=12,
        )
        sections = result["sections"]
        sections_by_key = {section["key"]: section for section in sections}
        ids = [item["id"] for section in sections for item in section["items"]]

        hindi_fallback = sections_by_key["language_hindi_fallback"]["items"]
        popular_english = sections_by_key["language_english"]["items"]
        self.assertTrue(all(len(section["items"]) == 6 for section in sections))
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(item["language"].casefold() == "english" for item in hindi_fallback))
        self.assertFalse(
            {item["id"] for item in hindi_fallback}
            & {item["id"] for item in popular_english}
        )
        self.assertEqual(len(sections_by_key["india_blended"]["items"]), 6)

    def test_india_feed_does_not_count_unknown_language_as_english(self):
        stories = (
            [{"language": "English", "genre": "Fantasy"} for _ in range(27)]
            + [{"language": "Tamil", "genre": "Romance"} for _ in range(10)]
            + [{"language": "Sinhala", "genre": "Mystery"} for _ in range(14)]
            + [{"language": "", "genre": "Fantasy"} for _ in range(91)]
        )
        result = self.make_engine(stories, has_language_behavior=True).build_sections(
            country_code="IN",
            country_name="India",
            limit=12,
        )
        self.assertTrue(all(
            item["language"].casefold() not in {"", "unknown", "other"}
            for section in result["sections"]
            for item in section["items"]
        ))

    def test_india_regional_and_global_trending_use_distinct_rankings(self):
        stories = [
            {
                "language": "English",
                "author_country": "India" if index < 8 else "United States",
                "regional": 10 if index < 8 else 0,
                "engagement": 1 if index < 8 else (100 if index < 16 else 0),
            }
            for index in range(72)
        ]
        engine = self.make_engine(stories)
        engine.config["sections"]["popular_language"] = False
        result = engine.build_sections(
            country_code="IN",
            country_name="India",
            limit=8,
        )
        sections_by_key = {section["key"]: section for section in result["sections"]}
        regional_ids = {item["id"] for item in sections_by_key["trending_country"]["items"]}
        global_ids = {item["id"] for item in sections_by_key["trending_global"]["items"]}

        self.assertEqual(len(regional_ids), 8)
        self.assertEqual(len(global_ids), 8)
        self.assertFalse(regional_ids & global_ids)
        self.assertEqual(regional_ids, set(range(1, 9)))
        self.assertEqual(global_ids, set(range(9, 17)))

    def test_backfill_relaxes_author_limit_to_keep_rows_balanced(self):
        stories = [
            {"language": "English", "genre": "Fantasy", "user_id": 1}
            for _ in range(72)
        ]
        result = self.make_engine(stories, has_language_behavior=True).build_sections(
            country_code="IN",
            country_name="India",
            limit=12,
        )
        sections = result["sections"]
        row_lengths = {len(section["items"]) for section in sections}
        ids = [item["id"] for section in sections for item in section["items"]]

        self.assertEqual(len(sections), 9)
        self.assertEqual(row_lengths, {8})
        self.assertEqual(len(ids), len(set(ids)))

    def test_fifteen_card_sections_preserve_priority_when_inventory_is_limited(self):
        stories = [
            {"language": "English", "genre": "Fantasy"}
            for _ in range(134)
        ]
        engine = self.make_engine(stories)
        context = {
            "completed": set(),
            "genres": {},
            "tags": {},
            "search_terms": [],
            "recent_book": {"book_id": 999, "title": "A story"},
            "language_preference": "",
        }
        engine.reader_context = lambda **kwargs: context

        result = engine.build_sections(
            country_code="LK",
            country_name="Sri Lanka",
            limit=15,
        )
        sections = result["sections"]
        keys = {section["key"] for section in sections}
        ids = [item["id"] for section in sections for item in section["items"]]

        self.assertEqual(len(sections), 8)
        self.assertNotIn("readers_like_you", keys)
        self.assertIn("for_you", keys)
        self.assertIn("because_you_read", keys)
        self.assertIn("global_popular_english", keys)
        self.assertIn("new_rising", keys)
        self.assertTrue(all(len(section["items"]) == 15 for section in sections))
        self.assertEqual(len(ids), len(set(ids)))

    def test_unknown_only_catalogue_reports_english_quota_shortage(self):
        stories = [
            {"language": "", "genre": ("Fantasy", "Romance")[index % 2]}
            for index in range(180)
        ]
        result = self.make_engine(stories, has_language_behavior=True).build_sections(
            country_code="IN",
            country_name="India",
            limit=15,
        )
        self.assertEqual([], result["sections"])
        self.assertEqual(
            "no_verified_english_inventory",
            result["quota_shortages"][0]["reason"],
        )
        self.assertEqual(10, result["quota_shortages"][0]["required_english"])

    def test_india_home_feed_enforces_the_common_english_quota(self):
        stories = (
            [{"language": "Sinhala", "genre": "Fantasy", "regional": 50} for _ in range(20)]
            + [{"language": "English", "genre": "Romance", "regional": 1} for _ in range(20)]
        )
        result = self.make_engine(
            stories,
            has_language_behavior=True,
        ).build_home_feed(country_code="IN", country_name="India")

        self.assertTrue(result["sections"])
        for section in result["sections"]:
            books = section["books"]
            self.assertGreaterEqual(
                sum(item["language"].casefold() == "english" for item in books),
                (3 * len(books) + 4) // 5,
                section["key"],
            )

    def test_fifteen_card_rows_backfill_even_when_catalogue_is_small(self):
        stories = [
            {"language": "English", "genre": ("Fantasy", "Romance")[index % 2]}
            for index in range(40)
        ]
        result = self.make_engine(stories).build_sections(
            country_code="IN",
            country_name="India",
            limit=15,
        )
        sections = result["sections"]

        # Only two full shelves fit the unique catalogue, and each is still
        # backfilled to the requested 15 cards rather than left short.
        self.assertEqual(len(sections), 2)
        self.assertTrue(all(len(section["items"]) == 15 for section in sections))
        for section in sections:
            self.assertEqual(
                len({item["id"] for item in section["items"]}),
                len(section["items"]),
            )

    def test_every_section_has_fifteen_cards_with_enough_english_stock(self):
        stories = [
            {"language": "English", "genre": "Fantasy"}
            for _ in range(180)
        ]
        result = self.make_engine(stories).build_sections(
            country_code="LK",
            country_name="Sri Lanka",
            limit=15,
        )
        sections = result["sections"]
        ids = [item["id"] for section in sections for item in section["items"]]

        self.assertTrue(sections)
        self.assertTrue(all(len(section["items"]) == 15 for section in sections))
        # With enough inventory, every row is full and no story repeats across
        # rows.
        self.assertEqual(len(ids), len(set(ids)))

    def test_exposure_exclusion_keeps_candidates_and_relaxes_for_sparse_catalogues(self):
        now = datetime.now(timezone.utc)
        candidates = [{"id": story_id} for story_id in range(1, 11)]
        recent_history = [
            {
                "story_id": story_id,
                "feed_session_id": "prior-session",
                "served_at": now.isoformat(),
            }
            for story_id in (1, 2)
        ]
        filtered, level = RecommendationEngine._exclude_recent_exposures(
            candidates,
            recent_history,
            "current-session",
            minimum_pool=8,
        )
        self.assertEqual(0, level)
        self.assertEqual(set(range(3, 11)), {item["id"] for item in filtered})

        sparse_history = [
            {
                "story_id": story_id,
                "feed_session_id": "current-session",
                "served_at": (now - timedelta(days=6)).isoformat(),
            }
            for story_id in range(1, 9)
        ]
        relaxed, level = RecommendationEngine._exclude_recent_exposures(
            candidates,
            sparse_history,
            "current-session",
            minimum_pool=8,
        )
        self.assertEqual(3, level)
        self.assertEqual(set(range(1, 11)), {item["id"] for item in relaxed})

    def test_quota_shortage_is_reported_instead_of_filling_with_other_languages(self):
        shortages = RecommendationEngine._quota_shortages(
            [
                {
                    "key": "fantasy",
                    "books": [
                        {"language": "English"},
                        {"language": "Sinhala"},
                        {"language": ""},
                    ],
                }
            ],
            limit=3,
            english_only=False,
            items_key="books",
        )
        self.assertEqual(
            [{
                "section": "fantasy",
                "requested": 3,
                "delivered": 3,
                "required_english": 2,
                "delivered_english": 1,
                "short_by": 1,
            }],
            shortages,
        )

    def test_english_quota_rounds_up_for_small_and_odd_shelves(self):
        self.assertEqual(
            {1: 1, 2: 2, 3: 2, 7: 5, 11: 8, 30: 20, 15: 10},
            {size: _english_quota(size) for size in (1, 2, 3, 7, 11, 30, 15)},
        )
        # The quota must keep a margin above the 60% minimum on every shelf.
        for size in range(1, 41):
            self.assertGreaterEqual(_english_quota(size) / size, 0.65)

    def test_row_language_shuffle_only_reorders_and_interleaves_existing_books(self):
        engine = self.make_engine([])
        books = (
            [{"id": index, "language": "English"} for index in range(1, 6)]
            + [{"id": index, "language": "Sinhala"} for index in range(6, 9)]
            + [{"id": index, "language": "Tamil"} for index in range(9, 11)]
        )
        shuffled = engine._shuffle_row_languages(books)

        self.assertEqual(
            {item["id"] for item in books},
            {item["id"] for item in shuffled},
        )
        self.assertEqual(
            [item["id"] for item in books if item["language"] == "English"],
            [item["id"] for item in shuffled if item["language"] == "English"],
        )
        self.assertEqual(
            [item["id"] for item in books if item["language"] == "Sinhala"],
            [item["id"] for item in shuffled if item["language"] == "Sinhala"],
        )
        self.assertEqual(
            [item["id"] for item in books if item["language"] == "Tamil"],
            [item["id"] for item in shuffled if item["language"] == "Tamil"],
        )
        self.assertEqual(3, len({
            item["language"] for item in shuffled[:3]
        }))
        english_only = [{"id": 20 + index, "language": "English"} for index in range(3)]
        self.assertEqual(
            english_only,
            engine._shuffle_row_languages(english_only),
        )

if __name__ == "__main__":
    unittest.main()
