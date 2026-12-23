import sqlite3
import unittest
from collections import Counter
from pathlib import Path

from app.recommendation_demo_seed import SEED_STORIES, seed_recommendation_catalog


class RecommendationDemoSeedTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript(
            """
            CREATE TABLE app_users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE,
                provider TEXT NOT NULL,
                display_name TEXT NOT NULL,
                country TEXT
            );
            CREATE TABLE books (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                title TEXT NOT NULL,
                author TEXT NOT NULL,
                description TEXT NOT NULL,
                cover_path TEXT NOT NULL,
                accent_hex TEXT NOT NULL,
                section_name TEXT NOT NULL,
                status_text TEXT NOT NULL,
                rating REAL NOT NULL,
                genre TEXT NOT NULL,
                primary_genre TEXT NOT NULL,
                secondary_genre TEXT NOT NULL,
                is_completed INTEGER NOT NULL,
                cta_label TEXT NOT NULL,
                sort_order INTEGER NOT NULL,
                language TEXT,
                content_warnings TEXT,
                audience TEXT
            );
            CREATE TABLE chapters (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                story_id INTEGER NOT NULL,
                chapter_number INTEGER NOT NULL,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                sort_order INTEGER NOT NULL,
                submission_status TEXT NOT NULL DEFAULT 'draft',
                UNIQUE(story_id, chapter_number),
                FOREIGN KEY (story_id) REFERENCES books(id) ON DELETE CASCADE
            );
            CREATE TABLE tags (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE
            );
            CREATE TABLE book_tags (
                book_id INTEGER NOT NULL,
                tag_id INTEGER NOT NULL,
                PRIMARY KEY (book_id, tag_id),
                FOREIGN KEY (book_id) REFERENCES books(id) ON DELETE CASCADE,
                FOREIGN KEY (tag_id) REFERENCES tags(id) ON DELETE CASCADE
            );
            """
        )

    def tearDown(self):
        self.connection.close()

    def fetch_all(self, query, params=()):
        cursor = self.connection.execute(query.replace("%s", "?"), params)
        return [dict(row) for row in cursor.fetchall()]

    def execute_write(self, query, params=()):
        cursor = self.connection.execute(query.replace("%s", "?"), params)
        self.connection.commit()
        return cursor.lastrowid, cursor.rowcount

    def test_seed_creates_diverse_published_stories_and_is_idempotent(self):
        report = seed_recommendation_catalog(
            self.fetch_all, self.execute_write, use_sqlite=True
        )

        self.assertEqual(report["stories_added"], len(SEED_STORIES))
        self.assertEqual(report["authors_added"], len(SEED_STORIES))
        self.assertEqual(report["chapters_added"], len(SEED_STORIES) * 5)
        self.assertEqual(
            self.fetch_all("SELECT COUNT(*) AS count FROM books")[0]["count"],
            len(SEED_STORIES),
        )
        self.assertEqual(
            self.fetch_all("SELECT COUNT(*) AS count FROM chapters")[0]["count"],
            len(SEED_STORIES) * 5,
        )
        self.assertEqual(
            self.fetch_all(
                "SELECT COUNT(*) AS count FROM books WHERE content_warnings IS NOT NULL"
            )[0]["count"],
            len(SEED_STORIES),
        )
        self.assertGreater(
            self.fetch_all(
                "SELECT COUNT(DISTINCT country) AS count FROM app_users"
            )[0]["count"],
            5,
        )
        seeded_languages = {
            story["language"].casefold()
            for story in SEED_STORIES
        }
        self.assertTrue({
            "hindi", "bengali", "urdu", "marathi", "punjabi", "gujarati",
            "bhojpuri", "odia", "sindhi", "nepali", "magahi", "sinhala",
            "tamil",
        }.issubset(seeded_languages))
        self.assertTrue(all(
            story["title"].strip()
            and story["description"].strip()
            and len(story["chapters"]) == 5
            and all(title.strip() and content.strip() for title, content in story["chapters"])
            for story in SEED_STORIES
        ))
        expanded_stories = [
            story for story in SEED_STORIES
            if story["key"].startswith("multilingual-")
        ]
        self.assertEqual(len(expanded_stories), 208)
        self.assertEqual(
            Counter(story["language"] for story in expanded_stories),
            Counter({
                "Hindi": 16, "Bengali": 16, "Urdu": 16, "Marathi": 16,
                "Punjabi": 16, "Gujarati": 16, "Bhojpuri": 16, "Odia": 16,
                "Sindhi": 16, "Nepali": 16, "Magahi": 16, "Sinhala": 16,
                "Tamil": 16,
            }),
        )
        self.assertTrue(all(
            story["cover"]
            and story["genre"]
            and story["secondary_genre"]
            and story["audience"] == "All Ages"
            and "content_warnings" in story
            and len(story["tags"]) == 3
            for story in expanded_stories
        ))
        self.assertEqual(
            len({story["cover"] for story in SEED_STORIES}),
            len(SEED_STORIES),
        )
        cover_root = (
            Path(__file__).resolve().parents[1]
            / "story_card_images"
            / "recommendation_seeds"
        )
        self.assertTrue(all(
            (cover_root / story["cover"]).is_file()
            for story in SEED_STORIES
        ))
        self.assertEqual(
            self.fetch_all(
                "SELECT COUNT(*) AS count FROM books WHERE audience='All Ages'"
            )[0]["count"],
            len(SEED_STORIES),
        )
        self.assertEqual(
            self.fetch_all(
                "SELECT COUNT(*) AS count FROM chapters WHERE submission_status='published'"
            )[0]["count"],
            len(SEED_STORIES) * 5,
        )
        self.assertGreater(
            self.fetch_all(
                "SELECT COUNT(*) AS count FROM book_tags"
            )[0]["count"],
            len(SEED_STORIES),
        )
        rerun = seed_recommendation_catalog(
            self.fetch_all, self.execute_write, use_sqlite=True
        )
        self.assertEqual(rerun["stories_added"], 0)
        self.assertEqual(rerun["authors_added"], 0)
        self.assertEqual(rerun["chapters_added"], 0)
        self.assertEqual(rerun["tag_links_added"], 0)
        self.assertEqual(rerun["covers_updated"], 0)

    def test_seed_replaces_existing_cover_paths(self):
        seed_recommendation_catalog(
            self.fetch_all, self.execute_write, use_sqlite=True
        )
        self.connection.execute(
            "UPDATE books SET cover_path='reused-cover.jpg' WHERE id=1"
        )
        self.connection.commit()

        report = seed_recommendation_catalog(
            self.fetch_all, self.execute_write, use_sqlite=True
        )

        expected_cover = (
            "story_card_images/recommendation_seeds/"
            + SEED_STORIES[0]["cover"]
        )
        self.assertEqual(report["covers_updated"], 1)
        self.assertEqual(
            self.fetch_all("SELECT cover_path FROM books WHERE id=1")[0]["cover_path"],
            expected_cover,
        )

    def test_seed_restores_a_missing_chapter_without_duplicate_content(self):
        seed_recommendation_catalog(self.fetch_all, self.execute_write, use_sqlite=True)
        self.connection.execute(
            "DELETE FROM chapters WHERE story_id=1 AND chapter_number=3"
        )
        self.connection.commit()

        report = seed_recommendation_catalog(
            self.fetch_all, self.execute_write, use_sqlite=True
        )

        self.assertEqual(report["stories_added"], 0)
        self.assertEqual(report["chapters_added"], 1)
        self.assertEqual(
            self.fetch_all(
                "SELECT COUNT(*) AS count FROM chapters WHERE story_id=1"
            )[0]["count"],
            5,
        )

    def test_seed_resolves_existing_case_insensitive_tag_names(self):
        self.connection.execute("DROP TABLE tags")
        self.connection.execute(
            """
            CREATE TABLE tags (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE
            )
            """
        )
        self.connection.executemany(
            "INSERT INTO tags (name) VALUES (?)",
            [("Adventure",), ("Family",), ("Mystery",)],
        )
        self.connection.commit()

        report = seed_recommendation_catalog(
            self.fetch_all, self.execute_write, use_sqlite=True
        )

        self.assertEqual(report["stories_added"], len(SEED_STORIES))
        self.assertGreater(
            self.fetch_all("SELECT COUNT(*) AS count FROM book_tags")[0]["count"],
            len(SEED_STORIES),
        )


if __name__ == "__main__":
    unittest.main()
