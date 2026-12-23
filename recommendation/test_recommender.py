import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from app import data_loader, recommender
from app.training_readiness import assess_training_readiness


class LightFMReadinessTests(unittest.TestCase):
    def test_training_waits_for_interaction_user_and_item_minimums(self):
        interactions = [
            ("u1", 1, 1.0),
            ("u1", 2, 1.0),
        ]
        result = assess_training_readiness(
            interactions,
            min_interactions=3,
            min_users=2,
            min_items=2,
        )

        self.assertFalse(result["ready"])
        self.assertEqual(2, result["interactions_count"])
        self.assertEqual(1, result["users_count"])
        self.assertEqual(2, result["interacted_items_count"])

    def test_training_becomes_ready_when_all_minimums_are_met(self):
        result = assess_training_readiness(
            [("u1", 1, 1.0), ("u2", 2, 1.0), ("u3", 3, 1.0)],
            min_interactions=3,
            min_users=3,
            min_items=3,
        )

        self.assertTrue(result["ready"])


class RatingFeedbackTests(unittest.TestCase):
    def test_review_ratings_are_positive_interactions_with_rating_confidence(self):
        def fake_query(sql, _params=()):
            if "FROM book_reviews" in sql:
                self.assertIn("COALESCE(rating,0)>=3", sql)
                return [
                    {"user_id": 7, "book_id": 101, "weight": 3},
                    {"user_id": 7, "book_id": 102, "weight": 5},
                ]
            return []

        with patch.object(data_loader, "_safe_query", side_effect=fake_query):
            interactions = data_loader.load_interactions()

        self.assertIn(("u7", 101, 3.0), interactions)
        self.assertIn(("u7", 102, 5.0), interactions)

    def test_lightfm_training_receives_interaction_confidence_weights(self):
        class FakeMatrix:
            def tocsr(self):
                return self

        class FakeDataset:
            def fit(self, **_kwargs):
                pass

            def build_interactions(self, _interactions):
                return interaction_matrix, sample_weights

            def build_item_features(self, _features):
                return object()

            def build_user_features(self, _features):
                return object()

            def mapping(self):
                return {"u1": 0}, {}, {101: 0, 102: 1}, {}

        class FakeLightFM:
            fit_kwargs = None

            def __init__(self, **_kwargs):
                pass

            def fit(self, _interactions, **kwargs):
                type(self).fit_kwargs = kwargs

        interaction_matrix = FakeMatrix()
        sample_weights = object()
        FakeLightFM.fit_kwargs = None
        rows = [("u1", 101, 3.0), ("u1", 102, 5.0)]
        stories = {
            101: {"genres": {"fantasy"}, "language": "en", "tags": set()},
            102: {"genres": {"romance"}, "language": "en", "tags": set()},
        }

        with tempfile.TemporaryDirectory() as temp_dir:
            model_path = Path(temp_dir) / "model.pkl"
            status_path = Path(temp_dir) / "status.json"
            original_cache = dict(recommender._CACHE)
            recommender._CACHE.update({"loaded_at": 0.0, "bundle": None})
            try:
                with (
                    patch.object(recommender, "HAS_LIGHTFM", True),
                    patch.object(recommender, "LightFM", FakeLightFM),
                    patch.object(recommender, "Dataset", FakeDataset),
                    patch.object(recommender, "_MODEL_FILE", model_path),
                    patch.object(recommender, "_STATUS_FILE", status_path),
                    patch.object(recommender.pickle, "dumps", return_value=b"model"),
                    patch.object(data_loader, "load_interactions", return_value=rows),
                    patch.object(data_loader, "load_stories", return_value=stories),
                    patch.object(data_loader, "load_user_countries", return_value={}),
                    patch.object(data_loader, "load_visitor_languages", return_value={}),
                    patch.object(data_loader, "counts", return_value={}),
                    patch.object(recommender.settings, "min_interactions", 2),
                    patch.object(recommender.settings, "min_users", 1),
                    patch.object(recommender.settings, "min_items", 2),
                ):
                    result = recommender.train()
            finally:
                recommender._CACHE.update(original_cache)

        self.assertEqual(result["status"], "ready")
        self.assertIs(FakeLightFM.fit_kwargs["sample_weight"], sample_weights)


if __name__ == "__main__":
    unittest.main()
