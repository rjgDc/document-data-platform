"""Central configuration for the Document Data Platform."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _required_env(name: str) -> str:
    """Return a required environment variable.

    Raises:
        ValueError: If the variable is missing or empty.
    """
    value = os.getenv(name)

    if value is None or not value.strip():
        raise ValueError(f"Missing environment variable: {name}")

    return value


@dataclass(frozen=True, slots=True)
class DatabaseConfig:
    """Store validated PostgreSQL connection settings."""

    host: str
    port: int
    dbname: str
    user: str
    password: str = field(repr=False)

    @classmethod
    def from_env(cls) -> DatabaseConfig:
        """Create database settings from environment variables.

        Existing environment variables take precedence
        over values loaded from the local .env file.

        Raises:
            ValueError: If required settings are missing
                or the port is invalid.
        """
        load_dotenv(
            PROJECT_ROOT / ".env",
            override=False,
        )

        port = int(os.getenv("POSTGRES_PORT", "5433"))

        if not 1 <= port <= 65535:
            raise ValueError("Invalid PostgreSQL port")

        return cls(
            host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
            port=port,
            dbname=_required_env("POSTGRES_DB"),
            user=_required_env("POSTGRES_USER"),
            password=_required_env("POSTGRES_PASSWORD"),
        )