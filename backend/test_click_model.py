"""Tests for the learned click model that ranks the home-feed shelves."""
import json
import logging
import unittest

from app.services import click_model


class ClickModelFeatureTests(unittest.TestCase):
    def test_reader_match_features_prefer_aligned_story(self):
        profile = click_model.reader_profile(
            genres={"Fantasy": 4.0, "Romance": 1.0},
            tags={"werewolf": 2.0},
            languages={"sinhala": 3.0, "english": 1.0},
            authors={7},
            search_terms=["werewolf"],
        )
        aligned = click_model.build_features(
            profile,
            {
                "genres": {"fantasy"},
                "tags": {"werewolf"},
                "language": "sinhala",
                "author": 7,
                "views": 100,
                "likes": 10,
                "rating": 4.5,
                "age_days": 10,
                "title": "Werewolf Curse",
            },
            popularity_max=1000,
        )
        unrelated = click_model.build_features(
            profile,
            {
                "genres": {"business"},
                "tags": {"finance"},
                "language": "english",
                "author": 99,
                "views": 0,
                "likes": 0,
                "rating": 0,
                "age_days": 900,
                "title": "Market Report",
            },
            popularity_max=1000,
        )
        for name in (
            "genre_match",
            "tag_match",
            "language_match",
            "search_match",
            "author_match",
            "popularity",
            "freshness",
            "quality",
        ):
            self.assertGreater(aligned[name], unrelated[name], name)
        self.assertGreaterEqual(min(aligned.values()), 0.0)
        self.assertLessEqual(max(aligned.values()), 1.0)

    def test_genre_affinity_is_normalised_across_the_profile(self):
        profile = click_model.reader_profile(genres={"Fantasy": 10.0, "Mystery": 2.0})
        self.assertEqual(profile["genres"]["fantasy"], 1.0)
        self.assertAlmostEqual(profile["genres"]["mystery"], 0.2)


class ClickModelTrainingTests(unittest.TestCase):
    def setUp(self):
        click_model._CACHE["payload"] = None
        click_model._CACHE["loaded_at"] = 0.0

    def test_logistic_model_learns_the_genre_signal(self):
        rows = []
        for index in range(40):
            rows.append(
                (
                    {
                        "genre_match": 0.9,
                        "tag_match": 0.5,
                        "language_match": 0.8,
                        "search_match": 0.0,
                        "author_match": 0.0,
                        "popularity": 0.4,
                        "freshness": 0.6,
                        "quality": 0.8,
                    },
                    1.0,
                )
            )
            rows.append(
                (
                    {
                        "genre_match": 0.05,
                        "tag_match": 0.05,
                        "language_match": 0.1,
                        "search_match": 0.0,
                        "author_match": 0.0,
                        "popularity": 0.3,
                        "freshness": 0.5,
                        "quality": 0.5,
                    },
                    0.0,
                )
            )
        payload = click_model.fit_model(rows)
        self.assertEqual(payload["features"], click_model.FEATURE_NAMES)
        self.assertGreater(payload["weights"]["genre_match"], 0.0)
        self.assertGreater(payload["auc"], 0.9)
        positive = click_model.predict_proba(payload, rows[0][0])
        negative = click_model.predict_proba(payload, rows[1][0])
        self.assertGreater(positive, negative)

    def test_train_publishes_and_serves_weights(self):
        books = [
            {
                "id": 1,
                "user_id": 11,
                "title": "Moon Wolf",
                "description": "werewolf fantasy",
                "primary_genre": "Fantasy",
                "secondary_genre": "",
                "genre": "Fantasy",
                "language": "English",
                "view_count": 500,
                "rating": 4.6,
                "status_text": "Ongoing",
                "first_chapter_at": "2026-11-01 10:00:00",
            },
            {
                "id": 2,
                "user_id": 12,
                "title": "City Ledger",
                "description": "business finance",
                "primary_genre": "Business",
                "secondary_genre": "",
                "genre": "Business",
                "language": "English",
                "view_count": 5,
                "rating": 3.0,
                "status_text": "Ongoing",
                "first_chapter_at": "2024-01-01 10:00:00",
            },
            {
                "id": 3,
                "user_id": 13,
                "title": "Sinhala Saga",
                "description": "fantasy adventure",
                "primary_genre": "Fantasy",
                "secondary_genre": "",
                "genre": "Fantasy",
                "language": "Sinhala",
                "view_count": 40,
                "rating": 4.0,
                "status_text": "Ongoing",
                "first_chapter_at": "2026-10-01 10:00:00",
            },
        ]
        events = [
            {"user_id": uid, "book_id": 1, "event_type": "chapter_read", "weight": 2.0}
            for uid in range(101, 141)
        ]

        def fetch_all(query, params=()):
            value = query.strip()
            if "FROM user_reading_events" in value:
                return events
            if "FROM library_entries" in value:
                return []
            if "FROM book_likes GROUP BY book_id" in value:
                return [{"book_id": 1, "likes": 20}]
            if "FROM book_likes" in value:
                return []
            if "FROM book_tags bt" in value:
                return [{"book_id": 1, "name": "werewolf"}]
            if "FROM user_search_history" in value:
                return [{"user_id": 101, "term": "moon wolf"}]
            if "FROM books b" in value:
                return books
            if "SELECT payload FROM reco_click_model" in value:
                published = state.get("payload")
                return [{"payload": json.dumps(published)}] if published else []
            return []

        state = {}

        def execute_write(query, params=()):
            if "INSERT INTO reco_click_model" in query:
                state["payload"] = json.loads(params[1])
            return (0, 0)

        payload = click_model.train(
            fetch_all, execute_write, True, logging.getLogger("test.click_model")
        )
        self.assertIsNotNone(payload)
        self.assertIn("payload", state)
        self.assertEqual(state["payload"]["samples"], payload["samples"])
        self.assertGreater(state["payload"]["positives"], 0)
        self.assertGreater(payload["popularity_max"], 0)

        click_model._CACHE["payload"] = None
        click_model._CACHE["loaded_at"] = 0.0
        loaded = click_model.load_model(
            fetch_all, execute_write, True, logging.getLogger("test.click_model")
        )
        self.assertEqual(loaded["version"], payload["version"])
        self.assertEqual(click_model.version(loaded), click_model.version(payload))

    def test_train_declines_without_enough_behaviour(self):
        def fetch_all(query, params=()):
            if "FROM books b" in query:
                return [
                    {
                        "id": 1,
                        "user_id": 2,
                        "title": "Only Story",
                        "primary_genre": "Fantasy",
                        "language": "English",
                    }
                ]
            return []

        payload = click_model.train(
            fetch_all,
            lambda *args, **kwargs: (0, 0),
            True,
            logging.getLogger("test.click_model"),
        )
        self.assertIsNone(payload)


if __name__ == "__main__":
    unittest.main()
