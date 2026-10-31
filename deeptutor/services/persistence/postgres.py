"""PostgreSQL persistence foundation for DeepTutor's account/security domain.

This module is intentionally small and domain-focused.  It does not replace the
existing JSON account store by default; production PostgreSQL mode must be
explicitly configured and verified.  All credentials are kept out of logs and
diagnostic output.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
from typing import Any, Iterator

from sqlalchemy import create_engine as sa_create_engine
from sqlalchemy import text
from sqlalchemy.engine import Engine

MIGRATION_LOCK_KEY = 4606046
ACCOUNTS_TABLE = "dt_accounts"
MIGRATIONS_TABLE = "dt_schema_migrations"

MIGRATIONS: list[tuple[str, str]] = [
    (
        "0001_accounts",
        f"""
        CREATE TABLE IF NOT EXISTS {MIGRATIONS_TABLE} (
            version TEXT PRIMARY KEY,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS {ACCOUNTS_TABLE} (
            id TEXT PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            disabled BOOLEAN NOT NULL DEFAULT FALSE,
            avatar TEXT NOT NULL DEFAULT '',
            preset TEXT NOT NULL DEFAULT 'standard',
            token_version INTEGER NOT NULL DEFAULT 0,
            book_permission JSONB,
            learner_profile JSONB
        );

        CREATE INDEX IF NOT EXISTS idx_dt_accounts_username ON {ACCOUNTS_TABLE} (username);
        CREATE INDEX IF NOT EXISTS idx_dt_accounts_disabled ON {ACCOUNTS_TABLE} (disabled);
        """,
    ),
]


def _truthy(value: Any) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def load_postgres_settings() -> dict[str, Any]:
    """Load PostgreSQL settings from environment and optional runtime JSON."""
    url = (
        os.getenv("DEEPTUTOR_POSTGRES_URL")
        or os.getenv("DATABASE_URL")
        or os.getenv("POSTGRES_URL")
        or ""
    ).strip()
    required = _truthy(os.getenv("DEEPTUTOR_POSTGRES_REQUIRED"))
    settings_file = None
    try:
        from deeptutor.services.path_service import get_path_service

        candidate = get_path_service().user_data_dir / "settings" / "postgres.json"
        if candidate.is_file():
            settings_file = candidate
    except Exception:
        settings_file = None
    if settings_file is not None:
        try:
            loaded = json.loads(settings_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                url = str(loaded.get("url") or loaded.get("postgres_url") or url).strip()
                required = required or _truthy(loaded.get("required"))
        except Exception:
            pass
    return {
        "url": url,
        "required": required,
        "driver": "psycopg",
    }


def redact_url(url: str) -> str:
    """Return a URL with any password removed."""
    if not url:
        return ""
    try:
        from urllib.parse import urlsplit, urlunsplit

        parts = urlsplit(url)
        if parts.password:
            netloc = parts.netloc.replace(parts.password, "***", 1)
            return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
        return url
    except Exception:
        return "<redacted>"


def postgres_enabled(settings: dict[str, Any] | None = None) -> bool:
    settings = settings or load_postgres_settings()
    return bool(str(settings.get("url") or "").strip())


def create_engine_from_settings(settings: dict[str, Any] | None = None) -> Engine:
    settings = settings or load_postgres_settings()
    url = str(settings.get("url") or "").strip()
    if not url:
        raise ValueError("PostgreSQL URL is not configured.")
    # SQLAlchemy uses psycopg 3 when the URL starts with postgresql+psycopg.
    if url.startswith("postgresql://") or url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg://", 1).replace(
            "postgresql://", "postgresql+psycopg://", 1
        )
    elif url.startswith("postgresql+psycopg2://"):
        url = url.replace("postgresql+psycopg2://", "postgresql+psycopg://", 1)
    return sa_create_engine(
        url,
        pool_pre_ping=True,
        future=True,
        connect_args={"connect_timeout": 5},
    )


@contextmanager
def _connection(engine: Engine) -> Iterator[Any]:
    with engine.begin() as connection:
        yield connection


_ENGINE_CACHE: dict[str, Engine] = {}


def cached_engine(settings: dict[str, Any] | None = None) -> Engine:
    """Reuse one engine per connection URL across readiness probes."""
    settings = settings or load_postgres_settings()
    url = str(settings.get("url") or "").strip()
    engine = _ENGINE_CACHE.get(url)
    if engine is None:
        engine = create_engine_from_settings(settings)
        _ENGINE_CACHE[url] = engine
    return engine


def dispose_cached_engine() -> None:
    """Close pooled connections at shutdown."""
    for engine in list(_ENGINE_CACHE.values()):
        try:
            engine.dispose()
        except Exception:
            pass
    _ENGINE_CACHE.clear()


def probe_readiness(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    """One-shot dependency probe for readiness endpoints.

    Never includes the connection URL or any credential information; ``error``
    carries a stable code suitable for machine consumption and operator logs.
    """
    settings = settings or load_postgres_settings()
    result: dict[str, Any] = {
        "configured": bool(str(settings.get("url") or "").strip()),
        "required": bool(settings.get("required")),
        "available": False,
        "schema_ready": False,
        "error": None,
    }
    if not result["configured"]:
        return result
    try:
        engine = cached_engine(settings)
    except Exception:
        result["error"] = "configuration_invalid"
        return result
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:
        result["error"] = "unavailable"
        return result
    result["available"] = True
    expected = {version for version, _ in MIGRATIONS}
    try:
        applied = set(schema_version(engine))
    except Exception:
        result["error"] = "probe_failed"
        result["schema_ready"] = False
        return result
    result["schema_ready"] = expected.issubset(applied)
    if not result["schema_ready"]:
        result["error"] = "schema_missing"
    return result


def apply_migrations(engine: Engine) -> list[str]:
    """Apply all pending migrations. Returns newly applied versions."""
    applied_now: list[str] = []
    with engine.begin() as connection:
        connection.execute(
            text(
                f"CREATE TABLE IF NOT EXISTS {MIGRATIONS_TABLE} ("
                "version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"
            )
        )
        # Advisory lock prevents concurrent migration by multiple instances.
        connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": MIGRATION_LOCK_KEY})
        existing = {
            row[0]
            for row in connection.execute(
                text(f"SELECT version FROM {MIGRATIONS_TABLE}")
            ).fetchall()
        }
        for version, sql in MIGRATIONS:
            if version in existing:
                continue
            connection.execute(text(sql))
            connection.execute(
                text(f"INSERT INTO {MIGRATIONS_TABLE} (version) VALUES (:version)"),
                {"version": version},
            )
            applied_now.append(version)
    return applied_now


def schema_version(engine: Engine) -> list[str]:
    with engine.connect() as connection:
        try:
            rows = connection.execute(
                text(f"SELECT version FROM {MIGRATIONS_TABLE} ORDER BY version")
            ).fetchall()
        except Exception:
            return []
        return [str(row[0]) for row in rows]


def _row_to_account(row: Any) -> dict[str, Any]:
    """Normalize a raw ``dt_accounts`` row into the record shape the JSON
    account store exposes (``hash`` for the password hash, ``token_version``)."""
    mapping = row if isinstance(row, dict) else dict(row)
    created = mapping.get("created_at")
    return {
        "id": str(mapping.get("id") or ""),
        "username": str(mapping.get("username") or ""),
        "hash": str(mapping.get("password_hash") or ""),
        "role": str(mapping.get("role") or "user"),
        "created_at": created.isoformat() if hasattr(created, "isoformat") else "",
        "disabled": bool(mapping.get("disabled")),
        "avatar": str(mapping.get("avatar") or ""),
        "preset": str(mapping.get("preset") or "standard"),
        "token_version": int(mapping.get("token_version") or 0),
    }


class PostgresAccountStore:
    """Small domain-focused repository for account/security records."""

    def __init__(self, engine: Engine | None = None):
        self.engine = engine or create_engine_from_settings()

    # Alias constructors / names.
    @classmethod
    def from_settings(cls, settings: dict[str, Any] | None = None) -> "PostgresAccountStore":
        return cls(create_engine_from_settings(settings))

    def create_account(
        self,
        username: str,
        password_hash: str,
        *,
        role: str = "user",
        user_id: str | None = None,
        disabled: bool = False,
        avatar: str = "",
        preset: str = "standard",
        token_version: int = 0,
    ) -> dict[str, Any]:
        import uuid

        uid = user_id or f"u_{uuid.uuid4().hex}"
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    f"""
                    INSERT INTO {ACCOUNTS_TABLE}
                    (id, username, password_hash, role, disabled, avatar, preset, token_version)
                    VALUES (:id, :username, :password_hash, :role, :disabled, :avatar, :preset, :token_version)
                    """
                ),
                {
                    "id": uid,
                    "username": username,
                    "password_hash": password_hash,
                    "role": role,
                    "disabled": disabled,
                    "avatar": avatar,
                    "preset": preset,
                    "token_version": int(token_version or 0),
                },
            )
        return self.get_account(username=username) or {"id": uid, "username": username}

    def get_account(self, *, username: str = "", user_id: str = "") -> dict[str, Any] | None:
        with self.engine.connect() as connection:
            if username:
                row = (
                    connection.execute(
                        text(f"SELECT * FROM {ACCOUNTS_TABLE} WHERE username = :username"),
                        {"username": username},
                    )
                    .mappings()
                    .first()
                )
            elif user_id:
                row = (
                    connection.execute(
                        text(f"SELECT * FROM {ACCOUNTS_TABLE} WHERE id = :id"),
                        {"id": user_id},
                    )
                    .mappings()
                    .first()
                )
            else:
                return None
        if row is None:
            return None
        return _row_to_account(row)

    def get_user_by_id(self, user_id: str) -> tuple[str, dict[str, Any]] | None:
        record = self.get_account(user_id=user_id)
        if record is None:
            return None
        return str(record["username"]), record

    def list_accounts(self) -> list[dict[str, Any]]:
        with self.engine.connect() as connection:
            rows = (
                connection.execute(text(f"SELECT * FROM {ACCOUNTS_TABLE} ORDER BY username"))
                .mappings()
                .all()
            )
        return [_row_to_account(row) for row in rows]

    def set_password(self, username: str, password_hash: str) -> dict[str, Any] | None:
        with self.engine.begin() as connection:
            result = (
                connection.execute(
                    text(
                        f"""
                    UPDATE {ACCOUNTS_TABLE}
                    SET password_hash = :password_hash,
                        token_version = token_version + 1
                    WHERE username = :username
                    RETURNING *
                    """
                    ),
                    {"username": username, "password_hash": password_hash},
                )
                .mappings()
                .first()
            )
        return _row_to_account(result) if result is not None else None

    def set_disabled(self, username: str, disabled: bool) -> bool:
        with self.engine.begin() as connection:
            result = connection.execute(
                text(
                    f"""
                    UPDATE {ACCOUNTS_TABLE}
                    SET disabled = :disabled,
                        token_version = CASE WHEN disabled IS DISTINCT FROM :disabled
                                            THEN token_version + 1 ELSE token_version END
                    WHERE username = :username
                    """
                ),
                {"username": username, "disabled": bool(disabled)},
            )
        return (result.rowcount or 0) > 0

    def bump_token_version(self, username: str = "", user_id: str = "") -> bool:
        with self.engine.begin() as connection:
            if username:
                result = connection.execute(
                    text(
                        f"UPDATE {ACCOUNTS_TABLE} SET token_version = token_version + 1 WHERE username = :username"
                    ),
                    {"username": username},
                )
            elif user_id:
                result = connection.execute(
                    text(
                        f"UPDATE {ACCOUNTS_TABLE} SET token_version = token_version + 1 WHERE id = :id"
                    ),
                    {"id": user_id},
                )
            else:
                return False
        return (result.rowcount or 0) > 0

    def delete_account(self, username: str) -> bool:
        with self.engine.begin() as connection:
            result = connection.execute(
                text(f"DELETE FROM {ACCOUNTS_TABLE} WHERE username = :username"),
                {"username": username},
            )
        return (result.rowcount or 0) > 0

    # Export/import helpers
    def export_accounts(self) -> list[dict[str, Any]]:
        return self.list_accounts()

    def import_accounts(
        self, records: list[dict[str, Any]], *, dry_run: bool = False
    ) -> dict[str, Any]:
        summary = {"total": len(records), "created": 0, "skipped": 0, "conflicts": []}
        # Preflight duplicate/conflict detection.
        existing = {a["username"]: a for a in self.list_accounts()}
        existing_ids = {a["id"] for a in existing.values()}
        for record in records:
            username = str(record.get("username") or "")
            uid = str(record.get("id") or "")
            if username in existing:
                if existing[username].get("id") != uid:
                    summary["conflicts"].append({"username": username, "reason": "id_mismatch"})
                else:
                    summary["skipped"] += 1
                continue
            if uid and uid in existing_ids:
                summary["conflicts"].append({"username": username, "reason": "duplicate_id"})
        if dry_run or summary["conflicts"]:
            return summary
        for record in records:
            username = str(record.get("username") or "")
            if username in existing:
                continue
            self.create_account(
                username=username,
                password_hash=str(record.get("password_hash") or record.get("hash") or ""),
                role=str(record.get("role") or "user"),
                user_id=str(record.get("id") or None),
                disabled=bool(record.get("disabled", False)),
                avatar=str(record.get("avatar") or ""),
                preset=str(record.get("preset") or "standard"),
                token_version=int(record.get("token_version") or 0),
            )
            summary["created"] += 1
        return summary
