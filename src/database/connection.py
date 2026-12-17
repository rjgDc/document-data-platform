"""Manage PostgreSQL connections and vector type registration."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from pgvector.psycopg import register_vector
from psycopg import Connection
from psycopg.rows import DictRow, dict_row

from src.config import DatabaseConfig


class ConnectionManager:
    """Provide configured PostgreSQL connections.

    Connections use explicit transaction boundaries and
    dictionary-based query results.
    """

    def __init__(self, config: DatabaseConfig) -> None:
        """Initialize the manager with database settings."""
        self._config = config

    @contextmanager
    def connect(self) -> Iterator[Connection[DictRow]]:
        """Open a PostgreSQL connection and register vector types.

        The connection is automatically closed when leaving
        the context.

        Autocommit is enabled. Operations that must succeed
        atomically must use an explicit transaction block.

        Yields:
            A configured PostgreSQL connection.
        """
        with psycopg.connect(
            host=self._config.host,
            port=self._config.port,
            dbname=self._config.dbname,
            user=self._config.user,
            password=self._config.password,
            connect_timeout=5,
            autocommit=True,
            row_factory=dict_row,
        ) as connection:
            register_vector(connection)

            yield connection