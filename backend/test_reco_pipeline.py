import copy
import logging
import unittest

from app.services import reco_pipeline, regional_config
from app.services.reco_engine import RecommendationEngine


class StageTests(unittest.TestCase):
    def test_first_visit_without_signals(self):
        self.assertEqual(reco_pipeline.detect_stage(), "first_visit")
        self.assertEqual(
            reco_pipeline.detect_stage(uid=7, has_behavior=False),
            "first_visit",
        )

    def test_behaviour_stage_collects_but_has_no_affinity(self):
        stage = reco_pipeline.detect_stage(
            uid=7,
            has_behavior=True,
            stats={"events": 12, "library": 2, "likes": 1, "completions": 1},
        )
        self.assertEqual(stage, "behaviour")

    def test_basic_personalisation_uses_genres_or_searches(self):
        self.assertEqual(
            reco_pipeline.detect_stage(
                uid=7,
                has_behavior=True,
                genre_signals=2,
                stats={"events": 4},
            ),
            "basic",
        )
        self.assertEqual(
            reco_pipeline.detect_stage(
                uid=7,
                has_behavior=True,
                searches=1,
                stats={"events": 1},
            ),
            "basic",
        )

    def test_machine_learning_requires_a_trained_model_with_the_reader(self):
        stage = reco_pipeline.detect_stage(
            uid=7,
            has_behavior=True,
            genre_signals=1,
            stats={"events": 4},
            model={"ready": True, "user_ready": True},
        )
        self.assertEqual(stage, "machine_learning")

    def test_advanced_requires_similar_readers_and_stories(self):
        stage = reco_pipeline.detect_stage(
            uid=7,
            has_behavior=True,
            genre_signals=1,
            stats={"events": 4},
            model={
                "ready": True,
                "user_ready": True,
                "similar_readers": 4,
                "similar_stories": 5,
            },
        )
        self.assertEqual(stage, "advanced")

    def test_stage_metadata(self):
        payload = reco_pipeline.stage_payload("advanced", behaviour={"events": 3})
        self.assertEqual(payload["label"], "Advanced recommendations")
        self.assertEqual(payload["order"], 5)
        self.assertEqual(reco_pipeline.next_stage("basic"), "machine_learning")


class CandidatePoolTests(unittest.TestCase):
    def test_duplicate_story_is_stored_once_with_both_sources(self):
        pool = reco_pipeline.CandidatePool()
        pool.add(10, "lightfm", 0.9, 0.4)
        pool.add(10, "country_trending", 1.0, 0.22)
        pool.add(11, "popular", 0.5, 0.1)
        fused, provenance, stats = pool.fuse()

        self.assertEqual(set(fused), {10, 11})
        self.assertAlmostEqual(fused[10], 0.9 * 0.4 + 1.0 * 0.22)
        self.assertEqual(set(provenance[10]), {"lightfm", "country_trending"})
        self.assertEqual(stats["candidates"], 2)
        self.assertEqual(stats["duplicates_merged"], 1)
        self.assertEqual(stats["by_source"]["popular"], 1)

    def test_note_explains_without_changing_the_score(self):
        pool = reco_pipeline.CandidatePool()
        pool.add(5, "genre", 0.5, 0.1)
        pool.note(5, "hashtags", 0.8)
        fused, provenance, _stats = pool.fuse()

        self.assertAlmostEqual(fused[5], 0.05)
        self.assertIn("hashtags", provenance[5])
        self.assertEqual(
            reco_pipeline.top_sources(provenance[5]),
            ["hashtags", "genre"],
        )

    def test_zero_and_invalid_entries_are_ignored(self):
        pool = reco_pipeline.CandidatePool()
        pool.add(0, "popular", 1.0, 1.0)
        pool.add(3, "popular", 0.0, 1.0)
        pool.add(4, "popular", 1.0, 0.0)
        fused, provenance, stats = pool.fuse()

        self.assertEqual(fused, {})
        self.assertEqual(provenance, {})
        self.assertEqual(stats["candidates"], 0)


class EngineSignalTests(unittest.TestCase):
    def make_engine(self):
        engine = RecommendationEngine.__new__(RecommendationEngine)
        engine.fetch_all = lambda *args, **kwargs: []
        engine.execute_write = lambda *args, **kwargs: (0, 0)
        engine.use_sqlite = True
        engine.logger = logging.getLogger("test.reco_pipeline")
        engine.settings = lambda: None
        engine._search_language = ""
        engine._cold_start_english_only = False
        engine._reader_languages = set()
        engine._click_payload = None
        engine.config = copy.deepcopy(regional_config.DEFAULT_CONFIG)
        return engine

    def test_followed_hashtags_are_normalised_and_unique(self):
        engine = self.make_engine()
        engine._rows = lambda sql, params=(): [
            {"name": "Werewolves"},
            {"name": " werewolves "},
            {"name": "Dark Romance"},
        ]

        self.assertEqual(
            engine._followed_hashtags(5),
            ["werewolves", "dark romance"],
        )

    def test_behaviour_stats_read_reading_time_chapters_and_completions(self):
        engine = self.make_engine()
        engine._rows = lambda sql, params=(): [
            {
                "events": 9,
                "books_read": 4,
                "chapters_read": 7,
                "reading_weight": 12.5,
                "event_completions": 1,
                "library": 3,
                "library_completions": 2,
                "likes": 2,
            }
        ]

        stats = engine._behaviour_stats(5)

        self.assertEqual(stats["events"], 9)
        self.assertEqual(stats["chapters_read"], 7)
        self.assertEqual(stats["completions"], 3)
        self.assertEqual(stats["reading_minutes"], 25)

    def test_score_keeps_source_provenance_per_story(self):
        engine = self.make_engine()
        books = [
            {
                "id": 1, "user_id": 11, "title": "One", "author": "A",
                "genre": "Fantasy", "primary_genre": "Fantasy",
                "secondary_genre": "", "language": "English",
                "view_count": 100, "likes_count": 4, "rating": 4.5,
                "created_at": "2026-12-01", "author_country": "LK",
            },
            {
                "id": 2, "user_id": 12, "title": "Two", "author": "B",
                "genre": "Romance", "primary_genre": "Romance",
                "secondary_genre": "", "language": "English",
                "view_count": 10, "likes_count": 1, "rating": 3.5,
                "created_at": "2024-01-01", "author_country": "IN",
            },
        ]
        engine._tags = lambda ids: {}
        engine._regional_engagement = lambda *args: {1: 9.0}

        ranked = engine._score(
            books,
            ctx={
                "authors": set(),
                "genres": {"fantasy": 2.0},
                "tags": {},
                "languages": {},
                "search_terms": [],
                "similar_readers": {2: 1.0},
            },
            country_code="LK",
            country_name="Sri Lanka",
            preferred_language="english",
            lfm_scores={},
            cold_start=False,
            popularity_scores={1: 1.0, 2: 0.2},
        )

        self.assertEqual(len(ranked), 2)
        self.assertEqual(len({entry["id"] for entry in ranked}), 2)
        for entry in ranked:
            self.assertTrue(entry["sources"])
            self.assertTrue(entry["source_scores"])
        by_id = {entry["id"]: entry for entry in ranked}
        self.assertIn("country_trending", by_id[1]["sources"])
        self.assertIn("similar_readers", by_id[2]["sources"])
        self.assertGreater(engine._pipeline_stats["source_assignments"], 0)


if __name__ == "__main__":
    unittest.main()
