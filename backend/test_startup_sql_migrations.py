import os
import unittest
from unittest.mock import patch

from app import startup_tasks


class _Cursor:
    def __init__(self):
        self.statements = []
        self.with_rows = False

    def execute(self, statement):
        self.statements.append(statement)

    def close(self):
        pass


class _Connection:
    def __init__(self):
        self.cursor_instance = _Cursor()

    def cursor(self):
        return self.cursor_instance

    def commit(self):
        pass

    def close(self):
        pass


class StartupSqlMigrationTests(unittest.TestCase):
    def test_recommendation_catalog_seed_runs_when_enabled(self):
        from app import main
        from app import recommendation_demo_seed

        report = {"stories_added": 0}
        result = {}
        with (
            patch.dict(os.environ, {"AUTO_RUN_RECOMMENDATION_SEED": "true"}),
            patch.object(main, "_live_use_sqlite", return_value=True),
            patch.object(main, "fetch_all") as fetch_all,
            patch.object(main, "execute_write") as execute_write,
            patch.object(
                recommendation_demo_seed,
                "seed_recommendation_catalog",
                return_value=report,
            ) as seed_catalog,
        ):
            startup_tasks._run_recommendation_seed(result, on_vercel=False)

        seed_catalog.assert_called_once_with(
            fetch_all,
            execute_write,
            use_sqlite=True,
        )
        self.assertEqual(report, result["recommendation_seed"])

    def test_recommendation_catalog_seed_can_be_disabled(self):
        result = {}
        with patch.dict(os.environ, {"AUTO_RUN_RECOMMENDATION_SEED": "false"}):
            startup_tasks._run_recommendation_seed(result, on_vercel=False)

        self.assertTrue(result["recommendation_seed"]["skipped"])

    def test_recommendation_schema_migration_runs_but_reset_scripts_do_not(self):
        connection = _Connection()
        with (
            patch.object(startup_tasks, "USE_SQLITE", False),
            patch.object(startup_tasks, "get_connection", return_value=connection),
        ):
            report = startup_tasks._apply_safe_sql_scripts()

        self.assertFalse(report["errors"])
        self.assertIn(
            "applied",
            {
                entry["status"]
                for entry in report["files"]
                if entry["file"] == "06_recommendation_exposures.sql"
            },
        )
        self.assertTrue(
            any(
                "CREATE TABLE IF NOT EXISTS recommendation_exposures" in statement
                for statement in connection.cursor_instance.statements
            )
        )
        self.assertFalse(
            any("DROP DATABASE" in statement.upper() for statement in connection.cursor_instance.statements)
        )
        self.assertIn(
            "skipped_initialization_or_manual_only",
            {
                entry["status"]
                for entry in report["files"]
                if entry["file"] == "setup.sql"
            },
        )


if __name__ == "__main__":
    unittest.main()
