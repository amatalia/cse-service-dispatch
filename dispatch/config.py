"""Runtime settings, read from the environment (see .env.example)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass


class ConfigError(RuntimeError):
    """The environment is not usable. The message is safe to log."""


def _choice(env: Mapping[str, str], name: str, default: str, allowed: tuple[str, ...]) -> str:
    value = env.get(name, "").strip().lower() or default
    if value not in allowed:
        raise ConfigError(f"{name} must be one of {', '.join(allowed)} (got {value!r})")
    return value


def _positive_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    if not raw.isdigit() or int(raw) == 0:
        raise ConfigError(f"{name} must be a whole number greater than zero (got {raw!r})")
    return int(raw)


@dataclass(frozen=True)
class Settings:
    environment: str  # dev | production
    database_url: str
    mail_source: str  # fixture | graph
    fixture_dir: str
    poll_interval_seconds: int
    max_attempts: int

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        settings = cls(
            environment=_choice(env, "ENVIRONMENT", "dev", ("dev", "production")),
            database_url=env.get("DATABASE_URL", "").strip() or "sqlite:///./dispatch-dev.db",
            mail_source=_choice(env, "MAIL_SOURCE", "fixture", ("fixture", "graph")),
            fixture_dir=env.get("FIXTURE_DIR", "").strip() or "tests/fixtures/emails",
            poll_interval_seconds=_positive_int(env, "POLL_INTERVAL_SECONDS", 60),
            max_attempts=_positive_int(env, "MAX_ATTEMPTS", 5),
        )
        if settings.environment == "production" and settings.database_url.startswith("sqlite"):
            raise ConfigError("production requires Postgres; set DATABASE_URL")
        return settings

    @property
    def sqlalchemy_url(self) -> str:
        """Railway hands out postgres:// or postgresql:// URLs; use the psycopg 3 driver."""
        url = self.database_url
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix) :]
        return url
