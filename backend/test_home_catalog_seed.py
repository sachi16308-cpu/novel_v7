import sqlite3
import unittest

from app.home_catalog_seed import SINHALA_BOOK_COUNT, _seed_sinhala_books, build_sinhala_seed_specs
from app.sinhala_cover_images import UNSPLASH_PHOTO_IDS


class SinhalaHomeCatalogSeedTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript(
            """
            CREATE TABLE books (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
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
                audience TEXT NOT NULL,
                language TEXT NOT NULL,
                view_count INTEGER NOT NULL,
                content_warnings TEXT NOT NULL
            );
            CREATE TABLE chapters (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                story_id INTEGER NOT NULL,
                chapter_number INTEGER NOT NULL,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                sort_order INTEGER NOT NULL,
                submission_status TEXT NOT NULL
            );
            CREATE TABLE tags (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                description TEXT NOT NULL
            );
            CREATE TABLE book_tags (
                book_id INTEGER NOT NULL,
                tag_id INTEGER NOT NULL,
                UNIQUE(book_id, tag_id)
            );
            """
        )

    def tearDown(self):
        self.connection.close()

    def _execute_write(self, query, params=()):
        cursor = self.connection.cursor()
        cursor.execute(query.replace("%s", "?"), params)
        self.connection.commit()
        return cursor.lastrowid, cursor.rowcount

    def _fetch_all(self, query, params=()):
        cursor = self.connection.cursor()
        cursor.execute(query.replace("%s", "?"), params)
        return [dict(row) for row in cursor.fetchall()]

    def test_seed_specs_have_complete_metadata_and_unique_unsplash_covers(self):
        specs = build_sinhala_seed_specs()

        self.assertEqual(SINHALA_BOOK_COUNT, len(specs))
        self.assertEqual(SINHALA_BOOK_COUNT, len({spec["title"] for spec in specs}))
        self.assertEqual(SINHALA_BOOK_COUNT, len({spec["cover_path"] for spec in specs}))
        self.assertEqual(SINHALA_BOOK_COUNT, len(set(UNSPLASH_PHOTO_IDS[:SINHALA_BOOK_COUNT])))
        for spec in specs:
            self.assertTrue(spec["description"].strip())
            self.assertTrue(spec["genre"].strip())
            self.assertEqual(3, len(spec["tags"]))
            self.assertTrue(spec["audience"])
            self.assertIsNotNone(spec["content_warnings"])
            self.assertTrue(spec["cover_path"].startswith("https://images.unsplash.com/"))

    def test_seed_inserts_all_books_metadata_tags_and_chapters_idempotently(self):
        authors = [
            {"id": index + 1, "name": f"Sinhala Author {index + 1}", "language": "sinhala"}
            for index in range(4)
        ]
        result = _seed_sinhala_books(
            self._execute_write,
            self._fetch_all,
            set(),
            authors,
            start_index=1,
            USE_SQLITE=True,
        )

        books = self._fetch_all(
            "SELECT * FROM books WHERE language=%s ORDER BY id", ("sinhala",)
        )
        self.assertEqual(SINHALA_BOOK_COUNT, result["books"])
        self.assertEqual(SINHALA_BOOK_COUNT, len(books))
        self.assertTrue(all(
            book["title"]
            and book["author"]
            and book["description"]
            and book["cover_path"]
            and book["genre"]
            and book["primary_genre"]
            and book["secondary_genre"]
            and book["audience"]
            and book["status_text"] in {"Published", "Completed"}
            and book["content_warnings"] is not None
            for book in books
        ))
        self.assertEqual(
            SINHALA_BOOK_COUNT,
            len({book["cover_path"] for book in books}),
        )
        self.assertTrue(all(
            self._fetch_all(
                "SELECT COUNT(*) AS count FROM chapters WHERE story_id=%s",
                (book["id"],),
            )[0]["count"] >= 4
            for book in books
        ))
        self.assertTrue(all(
            self._fetch_all(
                "SELECT COUNT(*) AS count FROM book_tags WHERE book_id=%s",
                (book["id"],),
            )[0]["count"] == 3
            for book in books
        ))

        existing_titles = {book["title"].casefold() for book in books}
        again = _seed_sinhala_books(
            self._execute_write,
            self._fetch_all,
            existing_titles,
            authors,
            start_index=1,
            USE_SQLITE=True,
        )
        self.assertEqual(0, again["books"])
        self.assertEqual(0, again["chapters"])


if __name__ == "__main__":
    unittest.main()
