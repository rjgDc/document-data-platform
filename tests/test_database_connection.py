"""Integration tests for PostgreSQL and pgvector connectivity."""

from pgvector import Vector

from src.config import DatabaseConfig
from src.database.connection import ConnectionManager


def test_database_connection() -> None:
    """Verify connectivity, required tables and vector support."""
    config = DatabaseConfig.from_env()
    manager = ConnectionManager(config)

    with manager.connect() as connection:

        result = connection.execute(
            """
            SELECT current_database() AS database_name
            """
        ).fetchone()

        assert result is not None
        assert result["database_name"] == config.dbname

        tables = connection.execute(
            """
            SELECT table_schema, table_name
            FROM information_schema.tables
            WHERE table_schema IN (
                'bronze', 'silver', 'gold'
            )
            """
        ).fetchall()

        existing_tables = {
            (row["table_schema"], row["table_name"])
            for row in tables
        }

        required_tables = {
            ("bronze", "raw_documents"),
            ("silver", "documents"),
            ("gold", "chunks"),
        }

        assert required_tables.issubset(existing_tables)

        vector_result = connection.execute(
            """
            SELECT %s::vector <-> %s::vector AS distance
            """,
            (
                Vector([1.0, 2.0, 3.0]),
                Vector([1.0, 2.0, 4.0]),
            ),
        ).fetchone()

        assert vector_result is not None
        assert vector_result["distance"] == 1.0