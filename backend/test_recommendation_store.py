import logging
import sqlite3
import unittest

from app.services import recommendation_store, visitor


class ReadingEventPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        recommendation_store._READY = False
        visitor._READY = False

    def tearDown(self):
        self.connection.close()
        recommendation_store._READY = False
        visitor._READY = False

    def execute_write(self, query, params=()):
        cursor = self.connection.execute(query.replace("%s", "?"), params)
        self.connection.commit()
        return cursor.lastrowid, cursor.rowcount

    def fetch_all(self, query, params=()):
        return [
            dict(row)
            for row in self.connection.execute(query.replace("%s", "?"), params)
        ]

    def test_user_chapter_read_time_accumulates_with_a_daily_cap(self):
        for duration_weight, progress in ((2.0, 20), (2.5, 65), (2.5, 40), (2.0, 90)):
            recommendation_store.record_reading_event(
                7,
                12,
                "chapter_read",
                chapter_number=3,
                progress_percent=progress,
                weight=duration_weight,
                genre="Fantasy",
                fetch_all=self.fetch_all,
                execute_write=self.execute_write,
                use_sqlite=True,
                logger=logging.getLogger(__name__),
            )

        rows = self.fetch_all(
            "SELECT weight, progress_percent FROM user_reading_events "
            "WHERE user_id=? AND book_id=?",
            (7, 12),
        )
        self.assertEqual(1, len(rows))
        self.assertEqual(8.0, rows[0]["weight"])
        self.assertEqual(90, rows[0]["progress_percent"])

    def test_anonymous_chapter_read_time_accumulates_with_a_daily_cap(self):
        for duration_weight in (2.0, 2.5, 2.5, 2.0):
            visitor.record_reading_event(
                "visitor-1234567890",
                12,
                "chapter_read",
                chapter_number=3,
                weight=duration_weight,
                genre="Fantasy",
                fetch_all=self.fetch_all,
                execute_write=self.execute_write,
                use_sqlite=True,
                logger=logging.getLogger(__name__),
            )

        rows = self.fetch_all(
            "SELECT weight FROM visitor_reading_events "
            "WHERE visitor_id=? AND book_id=?",
            ("visitor-1234567890", 12),
        )
        self.assertEqual(1, len(rows))
        self.assertEqual(8.0, rows[0]["weight"])

    def test_recommendation_exposures_are_persisted_and_deduplicated_per_generation(self):
        exposures = [
            {"id": 21, "language": "English", "section_key": "hero"},
            {"id": 22, "language": "Sinhala", "section_key": "for_you"},
        ]
        args = {
            "user_id": 7,
            "feed_session_id": "session-123456789012",
            "request_id": "request-1234567890",
            "generation_id": "generation-1234567890",
            "exposures": exposures,
            "execute_write": self.execute_write,
            "use_sqlite": True,
            "logger": logging.getLogger(__name__),
        }
        self.assertEqual(2, visitor.record_recommendation_exposures(**args))
        self.assertEqual(0, visitor.record_recommendation_exposures(**args))

        rows = visitor.recent_recommendation_exposures(
            user_id=7,
            fetch_all=self.fetch_all,
            execute_write=self.execute_write,
            use_sqlite=True,
            logger=logging.getLogger(__name__),
        )
        self.assertEqual({21, 22}, {row["story_id"] for row in rows})
        persisted = self.fetch_all(
            "SELECT section_key FROM recommendation_exposures WHERE user_id=?",
            (7,),
        )
        self.assertEqual(
            {"hero", "for_you"},
            {row["section_key"] for row in persisted},
        )


if __name__ == "__main__":
    unittest.main()
