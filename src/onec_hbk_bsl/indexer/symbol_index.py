"""
SQLite-backed symbol index for BSL workspaces.

Schema
------
symbols     — procedures, functions, variables with location and metadata
calls       — call-graph edges (caller → callee)
git_state   — last indexed commit hash per workspace root

Full-text search is provided by FTS5 on the symbol name.
Thread-safety is achieved via threading.local() connection pool.
"""

from __future__ import annotations

import os
import re
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from itertools import zip_longest
from pathlib import Path
from typing import TYPE_CHECKING, Any

from onec_hbk_bsl.indexer.db_path import (
    cleanup_index_storage,
    index_storage_lock,
    resolve_index_db_path,
)
from onec_hbk_bsl.indexer.metadata_registry import (
    FOLDER_TO_KIND,
    KIND_TO_COLLECTION,
    collection_for_alias,
)

if TYPE_CHECKING:
    from onec_hbk_bsl.cli.config import ResolvedConfig

# Increment when discovery or indexed semantic facts change. Existing databases keep
# their previous value so the next run performs one full scope reconciliation.
INDEX_POLICY_VERSION = 3

# SQLite layout version, independent of the workspace discovery policy.
FILE_ID_SCHEMA_VERSION = 1
SCHEMA_VERSION = 3

CODE_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS files (
    id   INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS symbols (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    name_lower  TEXT NOT NULL DEFAULT '',  -- casefold(name) for fast case-insensitive lookup
    file_id     INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    line        INTEGER NOT NULL,
    character   INTEGER NOT NULL DEFAULT 0,
    end_line    INTEGER NOT NULL DEFAULT 0,
    end_character INTEGER NOT NULL DEFAULT 0,
    kind        TEXT NOT NULL,          -- 'procedure' | 'function' | 'variable'
    is_export   INTEGER NOT NULL DEFAULT 0,
    container   TEXT,                  -- parent procedure name for nested symbols
    signature   TEXT,                  -- full signature string  e.g. Func(A, B)
    doc_comment TEXT,                  -- leading comment block
    indexed_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS calls (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id              INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    caller_line          INTEGER NOT NULL,
    caller_character     INTEGER NOT NULL DEFAULT 0,
    caller_name          TEXT,               -- name of the containing procedure/function
    callee_name          TEXT NOT NULL,
    callee_name_lower    TEXT NOT NULL DEFAULT '',  -- casefold(callee_name)
    callee_args_count    INTEGER DEFAULT 0,
    receiver_shadowed    INTEGER NOT NULL DEFAULT 0,
    receiver_expression  TEXT                -- raw qualifier text (`Модуль` in `Модуль.Функция(...)`),
                                              -- NULL for bare/unqualified calls
);

"""

CODE_INDEXES_SQL = """
CREATE INDEX IF NOT EXISTS idx_symbols_file ON symbols(file_id);
CREATE INDEX IF NOT EXISTS idx_symbols_name_lower ON symbols(name_lower);
CREATE INDEX IF NOT EXISTS idx_symbols_name_file ON symbols(name_lower, file_id);
CREATE INDEX IF NOT EXISTS idx_calls_callee ON calls(callee_name_lower);
CREATE INDEX IF NOT EXISTS idx_calls_caller      ON calls(file_id, caller_line);
CREATE INDEX IF NOT EXISTS idx_calls_caller_name ON calls(caller_name);
CREATE INDEX IF NOT EXISTS idx_calls_callee_order ON calls(callee_name_lower, file_id, caller_line);
CREATE INDEX IF NOT EXISTS idx_calls_caller_name_line ON calls(file_id, caller_name, caller_line);

"""

FTS5_TABLE_SQL = """
CREATE VIRTUAL TABLE IF NOT EXISTS symbols_fts USING fts5(
    name,
    signature UNINDEXED,
    content='symbols',
    content_rowid='id'
);

"""

FTS5_TRIGGER_SQL = """
CREATE TRIGGER IF NOT EXISTS symbols_ai AFTER INSERT ON symbols BEGIN
    INSERT INTO symbols_fts(rowid, name, signature)
    VALUES (new.id, new.name, new.signature);
END;
CREATE TRIGGER IF NOT EXISTS symbols_ad AFTER DELETE ON symbols BEGIN
    INSERT INTO symbols_fts(symbols_fts, rowid, name, signature)
    VALUES ('delete', old.id, old.name, old.signature);
END;
CREATE TRIGGER IF NOT EXISTS symbols_au AFTER UPDATE ON symbols BEGIN
    INSERT INTO symbols_fts(symbols_fts, rowid, name, signature)
    VALUES ('delete', old.id, old.name, old.signature);
    INSERT INTO symbols_fts(rowid, name, signature)
    VALUES (new.id, new.name, new.signature);
END;
"""

GIT_STATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS git_state (
    id             INTEGER PRIMARY KEY CHECK (id = 1),  -- singleton row
    commit_hash    TEXT,
    indexed_at     REAL,
    workspace_root TEXT,
    index_mode     TEXT NOT NULL DEFAULT 'full',
    index_policy_version INTEGER NOT NULL DEFAULT 2
);

"""

STATE_TABLES_SQL = (
    GIT_STATE_TABLE_SQL
    + """
-- 1C Configuration metadata tables
CREATE TABLE IF NOT EXISTS meta_objects (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    name_lower  TEXT NOT NULL,
    kind        TEXT NOT NULL,    -- 'Catalog' | 'Document' | 'DataProcessor' | ...
    synonym_ru  TEXT NOT NULL DEFAULT '',
    file_path   TEXT NOT NULL DEFAULT '',
    collection  TEXT NOT NULL DEFAULT '',  -- e.g. 'Справочники', 'Документы'
    indexed_at  REAL NOT NULL,
    config_root TEXT NOT NULL DEFAULT '',
    uuid        TEXT NOT NULL DEFAULT '',
    adopted     INTEGER NOT NULL DEFAULT 0,
    base_uuid   TEXT NOT NULL DEFAULT ''
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_meta_objects_root_name ON meta_objects(config_root, name_lower, kind);
CREATE INDEX IF NOT EXISTS idx_meta_objects_root_collection ON meta_objects(config_root, collection, name_lower);

CREATE TABLE IF NOT EXISTS meta_members (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    object_id    INTEGER NOT NULL REFERENCES meta_objects(id) ON DELETE CASCADE,
    name         TEXT NOT NULL,
    name_lower   TEXT NOT NULL,
    kind         TEXT NOT NULL,   -- 'attribute' | 'tabular_section' | 'ts_attribute' | 'form_attribute' | 'form_command'
    type_info    TEXT NOT NULL DEFAULT '',
    synonym_ru   TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_meta_members_object ON meta_members(object_id);
CREATE INDEX IF NOT EXISTS idx_meta_members_name ON meta_members(name_lower);

CREATE TABLE IF NOT EXISTS metadata_state (
    config_root  TEXT PRIMARY KEY NOT NULL,
    fingerprint  TEXT NOT NULL DEFAULT '',
    object_count INTEGER NOT NULL DEFAULT 0,
    member_count INTEGER NOT NULL DEFAULT 0,
    indexed_at   REAL NOT NULL,
    name         TEXT NOT NULL DEFAULT '',
    is_extension INTEGER NOT NULL DEFAULT 0
);
"""
)

_DEFAULT_METADATA_ROOT = "COALESCE((SELECT config_root FROM metadata_state ORDER BY is_extension, config_root LIMIT 1), '')"
_METADATA_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")

SYMBOLS_VIEW_SQL = """
CREATE VIEW IF NOT EXISTS symbols_with_paths AS
SELECT s.id, s.name, s.name_lower, f.path AS file_path, s.line, s.character,
       s.end_line, s.end_character, s.kind, s.is_export, s.container,
       s.signature, s.doc_comment, s.indexed_at
FROM symbols s JOIN files f ON f.id = s.file_id;
"""

SCHEMA_SQL = (
    CODE_TABLES_SQL
    + CODE_INDEXES_SQL
    + STATE_TABLES_SQL
    + FTS5_TABLE_SQL
    + FTS5_TRIGGER_SQL
    + SYMBOLS_VIEW_SQL
)

FILE_ID_MIGRATION_SQL = "".join(
    (
        """
BEGIN IMMEDIATE;
DROP TRIGGER IF EXISTS symbols_ai;
DROP TRIGGER IF EXISTS symbols_ad;
DROP TRIGGER IF EXISTS symbols_au;
DROP TABLE IF EXISTS symbols_fts;
ALTER TABLE symbols RENAME TO old_symbols;
ALTER TABLE calls RENAME TO old_calls;
""",
        CODE_TABLES_SQL,
        """
INSERT INTO files(path)
    SELECT file_path FROM old_symbols UNION SELECT caller_file FROM old_calls;
INSERT INTO symbols (
    id, name, name_lower, file_id, line, character, end_line, end_character,
    kind, is_export, container, signature, doc_comment, indexed_at
)
SELECT s.id, s.name, COALESCE(NULLIF(s.name_lower, ''), LOWER(s.name)),
       f.id, s.line, s.character, s.end_line, s.end_character,
       s.kind, s.is_export, s.container, s.signature, s.doc_comment, s.indexed_at
FROM old_symbols s JOIN files f ON f.path = s.file_path;
INSERT INTO calls (
    id, file_id, caller_line, caller_character, caller_name,
    callee_name, callee_name_lower, callee_args_count, receiver_expression
)
SELECT c.id, f.id, c.caller_line, c.caller_character, c.caller_name,
       c.callee_name, COALESCE(NULLIF(c.callee_name_lower, ''), LOWER(c.callee_name)),
       c.callee_args_count, c.receiver_expression
FROM old_calls c JOIN files f ON f.path = c.caller_file;
DROP TABLE old_symbols;
DROP TABLE old_calls;
""",
        CODE_INDEXES_SQL,
        FTS5_TABLE_SQL,
        FTS5_TRIGGER_SQL,
        SYMBOLS_VIEW_SQL,
        "INSERT INTO symbols_fts(symbols_fts) VALUES ('rebuild'); COMMIT;",
    )
)


CORRUPT_DB_ERROR_FRAGMENTS = (
    "file is not a database",
    "database disk image is malformed",
)


_MANAGER_FOLDERS = {
    KIND_TO_COLLECTION[kind]: folder.casefold()
    for folder, kind in FOLDER_TO_KIND.items()
    if kind in KIND_TO_COLLECTION
}


def _receiver_suffix(receiver: str) -> str | None:
    """Map a direct module or manager expression to a Designer module path."""
    parts = [part.strip().casefold() for part in receiver.split(".")]
    if len(parts) == 1 and parts[0].isidentifier():
        return f"/commonmodules/{parts[0]}/ext/module.bsl"
    if len(parts) == 2 and parts[1].isidentifier():
        folder = _MANAGER_FOLDERS.get(collection_for_alias(parts[0]) or "")
        if folder:
            return f"/{folder}/{parts[1]}/ext/managermodule.bsl"
    return None


class CallResolver:
    """Resolve calls against one request's symbols, respecting module ownership."""

    def __init__(self, index: SymbolIndex) -> None:
        self.index = index
        self._definitions: dict[str, list[dict[str, Any]]] = {}
        self._roots = {Path(r["config_root"]): r["is_extension"] for r in index.metadata_roots()}
        self._visible: dict[str, set[Path]] = {}

    def _visible_roots(self, caller: str) -> set[Path]:
        if caller not in self._visible:
            parents = Path(caller).parents
            owner = next((p for p in parents if p in self._roots), None)
            if owner is None:
                owner = next((p for p in parents if (p / "Configuration.xml").is_file()), None)
            roots = {owner} if owner else set()
            if owner and self._roots.get(owner):
                roots.update(Path(p) for p in self.index.metadata_base_roots(str(owner)))
            self._visible[caller] = roots
        return self._visible[caller]

    def resolve(self, caller: str | None, name: str, receiver: str | None) -> list[dict[str, Any]]:
        """Filter before any UI limit. A missing qualified export is unresolved."""
        suffix = _receiver_suffix(receiver) if receiver else ""
        if suffix is None:
            return []
        key = name.casefold()
        if key not in self._definitions:
            self._definitions[key] = [
                s for s in self.index.find_symbol(name, limit=-1) if s["kind"] != "variable"
            ]
        definitions = self._definitions[key]
        if not suffix:
            local = [s for s in definitions if s["file_path"] == caller]
            if local:
                return local
        matches = []
        for symbol in definitions:
            path = symbol["file_path"]
            if not symbol["is_export"]:
                continue
            if suffix and not path.replace("\\", "/").casefold().endswith(suffix):
                continue
            roots = self._visible_roots(caller) if caller else set()
            if (
                roots
                and next((p for p in Path(path).parents if p in self._roots or p in roots), None)
                not in roots
            ):
                continue
            matches.append(symbol)
        return sorted(matches, key=lambda s: (s["file_path"], s["line"]))

    def argument_sites(self, target: str, name: str) -> list[dict[str, Any]]:
        """Only use a complete, unambiguous set of indexed callers within the request budget."""
        key = name.casefold()
        normalized_target = target.replace("\\", "/").casefold()

        def collect(conn: sqlite3.Connection) -> list[sqlite3.Row]:
            definitions = conn.execute(
                """
                SELECT s.file_id, s.is_export FROM symbols s
                JOIN files f ON f.id = s.file_id
                WHERE f.path = ? AND s.name_lower = ? AND s.kind != 'variable'
                LIMIT 2
                """,
                (target, key),
            ).fetchall()
            if len(definitions) != 1:
                return []
            file_id, exported = definitions[0]
            sql = """
                SELECT f.path AS caller_file, c.caller_line, c.caller_character,
                       c.receiver_expression, s.line AS definition_line,
                       s.end_line AS definition_end_line
                FROM calls c
                JOIN files f ON f.id = c.file_id
                LEFT JOIN symbols s ON s.file_id = c.file_id AND s.name_lower = LOWER(c.caller_name)
                                   AND s.kind != 'variable'
                WHERE c.callee_name_lower = :name AND NOT c.receiver_shadowed
            """
            # Private methods can only be called directly from the defining file.
            if not exported:
                sql += " AND c.file_id = :target AND c.receiver_expression IS NULL"
            else:
                sql += """
                    AND (c.receiver_expression IS NOT NULL OR c.file_id = :target OR NOT EXISTS (
                        SELECT 1 FROM symbols local
                        WHERE local.file_id = c.file_id AND local.name_lower = :name
                          AND local.kind != 'variable'
                    ))
                """
            matches = []
            resolved: dict[tuple[str, str | None], bool] = {}
            for row in conn.execute(sql, {"name": key, "target": file_id}):
                caller, receiver = row["caller_file"], row["receiver_expression"]
                if receiver:
                    suffix = _receiver_suffix(receiver)
                    if not suffix or not normalized_target.endswith(suffix):
                        continue
                if receiver or caller != target:
                    site = (caller, receiver)
                    if site not in resolved:
                        targets = self.resolve(caller, name, receiver)
                        resolved[site] = any(t["file_path"] == target for t in targets)
                        if resolved[site] and len(targets) != 1:
                            return []
                    if not resolved[site]:
                        continue
                if len(matches) >= 12:
                    return []
                matches.append(row)
            return matches

        return self.index._read_list(collect)


class SymbolIndex:
    """
    Persistent SQLite-backed index of BSL symbols and call-graph edges.

    Args:
        db_path: Path to the SQLite database file. ``None`` uses
            :func:`~onec_hbk_bsl.indexer.db_path.resolve_index_db_path` with
            ``os.getcwd()`` (typically ``.git/onec-hbk-bsl_index.sqlite`` or
            ``~/.cache/onec-hbk-bsl/…``). Use ``":memory:"`` for in-memory (tests).
    """

    def __init__(
        self,
        db_path: str | None = None,
        mode: str | None = None,
        max_size_bytes: int | None = None,
    ) -> None:
        self.db_path = db_path if db_path is not None else resolve_index_db_path(os.getcwd())
        self._sqlite_profile = self._resolve_sqlite_profile(mode)
        self.max_size_bytes = (
            max_size_bytes
            if max_size_bytes is not None
            else self._read_env_int("BSL_INDEX_MAX_BYTES", 0, minimum=0)
        )
        # Connections belong to this SymbolIndex instance.  The previous module-global
        # thread-local map let independent LSP/MCP instances accidentally share a
        # connection and made it impossible for close() to release worker connections.
        self._conn_tls = threading.local()
        self._connections: set[sqlite3.Connection] = set()
        self._connections_lock = threading.RLock()
        # Per-thread flag: True only in the thread that opened bulk_write().
        # Using threading.local() avoids cross-thread reads of a shared bool that
        # caused upsert_file() to skip its transaction wrapper when called from the
        # LSP/MCP thread while the indexer thread held BEGIN IMMEDIATE.
        self._bulk_write_tls = threading.local()
        # In-memory DBs are connection-scoped; keep per-instance connection to
        # avoid test isolation issues with the thread-local pool.
        self._mem_conn: sqlite3.Connection | None = None
        try:
            self._initialize_or_open_existing()
        except sqlite3.DatabaseError as exc:
            if self.db_path != ":memory:" and self._is_corrupt_db_error(exc):
                if self._recover_corrupt_database():
                    self._initialize_schema()
                else:
                    self._fallback_to_memory()
            elif self.db_path != ":memory:" and isinstance(exc, sqlite3.OperationalError):
                self._fallback_to_memory()
            else:
                raise
        # Refresh lookup keys and planner statistics without holding up startup.
        self._migration_thread = threading.Thread(
            target=self._migrate_background, daemon=True, name="bsl-db-migrate"
        )
        self._migration_thread.start()

    def wait_for_background_migration(self, timeout: float | None = None) -> bool:
        """Wait for the per-instance migration writer before another write operation."""
        thread = self._migration_thread
        if thread is threading.current_thread():
            return True
        join = getattr(thread, "join", None)
        is_alive = getattr(thread, "is_alive", None)
        if join is None or is_alive is None:
            return True
        join(timeout=timeout)
        return not bool(is_alive())

    def _initialize_or_open_existing(self) -> None:
        """Create/migrate under the writer lock, or open an already-active index read-only-ish."""
        if self.db_path == ":memory:":
            self._initialize_schema()
            return
        with index_storage_lock(self.db_path) as acquired:
            if acquired:
                self._initialize_schema()
                return
            version = self._conn().execute("PRAGMA user_version").fetchone()[0]
            if version == SCHEMA_VERSION:
                return
        # A second opener must wait for the migration before using the new SQL.
        with index_storage_lock(self.db_path, blocking=True) as acquired:
            if not acquired:
                raise RuntimeError("Could not acquire the index schema migration lock")
            self._initialize_schema()

    @staticmethod
    def _read_env_int(name: str, default: int, *, minimum: int | None = None) -> int:
        raw = os.environ.get(name, "").strip()
        if not raw:
            return default
        try:
            parsed = int(raw)
        except ValueError:
            return default
        if minimum is not None and parsed < minimum:
            return default
        return parsed

    @classmethod
    def _resolve_sqlite_profile(cls, mode: str | None) -> dict[str, int | str]:
        selected = (
            (mode or "").strip().lower()
            or os.environ.get("BSL_SYMBOL_INDEX_MODE", "").strip().lower()
            or "interactive"
        )
        if selected not in {"interactive", "batch"}:
            selected = "interactive"

        # Lower memory pressure for long-lived interactive processes, higher throughput for batch.
        defaults: dict[str, dict[str, int | str]] = {
            "interactive": {
                "cache_size": -32768,  # 32 MB page cache per connection
                "mmap_size": 268435456,  # 256 MB mmap window
                "busy_timeout_ms": 10000,
                "temp_store": "MEMORY",
            },
            "batch": {
                "cache_size": -131072,  # 128 MB page cache per connection
                "mmap_size": 1073741824,  # 1 GB mmap window
                "busy_timeout_ms": 10000,
                "temp_store": "MEMORY",
            },
        }
        base = defaults[selected].copy()
        base["mode"] = selected

        base["cache_size"] = cls._read_env_int("BSL_SQLITE_CACHE_SIZE", int(base["cache_size"]))
        base["mmap_size"] = cls._read_env_int(
            "BSL_SQLITE_MMAP_SIZE", int(base["mmap_size"]), minimum=0
        )
        base["busy_timeout_ms"] = cls._read_env_int(
            "BSL_SQLITE_BUSY_TIMEOUT_MS", int(base["busy_timeout_ms"]), minimum=1
        )

        temp_store_raw = os.environ.get("BSL_SQLITE_TEMP_STORE", "").strip().upper()
        if temp_store_raw in {"DEFAULT", "FILE", "MEMORY"}:
            base["temp_store"] = temp_store_raw
        return base

    def _migrate_sync(self, conn: sqlite3.Connection) -> None:
        """Fast, structural-only migrations that must complete before the server starts."""
        existing = {row[1] for row in conn.execute("PRAGMA table_info(symbols)")}
        if "name_lower" not in existing:
            conn.execute("ALTER TABLE symbols ADD COLUMN name_lower TEXT NOT NULL DEFAULT ''")

        existing_calls = {row[1] for row in conn.execute("PRAGMA table_info(calls)")}
        if "caller_character" not in existing_calls:
            conn.execute("ALTER TABLE calls ADD COLUMN caller_character INTEGER NOT NULL DEFAULT 0")
        if "callee_name_lower" not in existing_calls:
            conn.execute("ALTER TABLE calls ADD COLUMN callee_name_lower TEXT NOT NULL DEFAULT ''")
        if "receiver_shadowed" not in existing_calls:
            conn.execute(
                "ALTER TABLE calls ADD COLUMN receiver_shadowed INTEGER NOT NULL DEFAULT 0"
            )
        if "receiver_expression" not in existing_calls:
            conn.execute("ALTER TABLE calls ADD COLUMN receiver_expression TEXT")

        existing_git_state = {row[1] for row in conn.execute("PRAGMA table_info(git_state)")}
        if "index_mode" not in existing_git_state:
            conn.execute("ALTER TABLE git_state ADD COLUMN index_mode TEXT NOT NULL DEFAULT 'full'")
        if "index_policy_version" not in existing_git_state:
            # Version 1 represents the former filesystem-wide discovery policy.
            # Do not use the current schema default here: existing indexes must
            # receive a one-time full pass that prunes newly ignored paths.
            conn.execute(
                "ALTER TABLE git_state ADD COLUMN index_policy_version INTEGER NOT NULL DEFAULT 1"
            )

    def _migrate_background(self) -> None:
        """Backfill lookup keys and refresh planner statistics in the background."""
        if self.db_path == ":memory:":
            return
        with index_storage_lock(self.db_path) as acquired:
            if not acquired:
                return
            self._migrate_background_locked()

    def _migrate_background_locked(self) -> None:
        try:
            conn = self._conn()
            conn.execute("UPDATE symbols SET name_lower = LOWER(name) WHERE name_lower = ''")
            conn.execute(
                "UPDATE calls SET callee_name_lower = LOWER(callee_name) WHERE callee_name_lower = ''"
            )

            # Help query planner
            conn.execute("ANALYZE symbols")
            conn.execute("ANALYZE calls")
        except Exception:
            pass  # Non-fatal; will retry next startup

    def _initialize_schema(self) -> None:
        conn = self._conn()
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            self.close()
            raise RuntimeError(f"Unsupported SQLite index schema version: {version}")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(symbols)")}
        if columns and version < FILE_ID_SCHEMA_VERSION:
            try:
                conn.executescript(GIT_STATE_TABLE_SQL)
                self._migrate_sync(conn)
                if "file_path" in columns:
                    self._migrate_file_ids(conn)
                # A previous run may have committed the new schema before VACUUM.
                self.compact()
            except sqlite3.DatabaseError as exc:
                self.close()
                raise RuntimeError(f"Could not migrate SQLite index {self.db_path}: {exc}") from exc
        metadata_columns = {row[1] for row in conn.execute("PRAGMA table_info(meta_objects)")}
        if metadata_columns and "config_root" not in metadata_columns:
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("DROP INDEX IF EXISTS idx_meta_objects_name_kind")
                conn.execute("DROP INDEX IF EXISTS idx_meta_objects_collection")
                conn.execute(
                    "ALTER TABLE meta_objects ADD COLUMN config_root TEXT NOT NULL DEFAULT ''"
                )
                conn.execute("ALTER TABLE meta_objects ADD COLUMN uuid TEXT NOT NULL DEFAULT ''")
                conn.execute(
                    "ALTER TABLE meta_objects ADD COLUMN adopted INTEGER NOT NULL DEFAULT 0"
                )
                conn.execute(
                    "ALTER TABLE meta_objects ADD COLUMN base_uuid TEXT NOT NULL DEFAULT ''"
                )
                conn.execute(
                    "UPDATE meta_objects SET config_root = COALESCE((SELECT config_root FROM metadata_state LIMIT 1), '')"
                )
                conn.execute("ALTER TABLE metadata_state RENAME TO metadata_state_legacy")
                conn.execute("""
                    CREATE TABLE metadata_state (
                        config_root TEXT PRIMARY KEY NOT NULL, fingerprint TEXT NOT NULL,
                        object_count INTEGER NOT NULL, member_count INTEGER NOT NULL, indexed_at REAL NOT NULL,
                        name TEXT NOT NULL DEFAULT '', is_extension INTEGER NOT NULL DEFAULT 0)
                    """)
                # The next crawl records UUIDs and the extension marker.
                conn.execute("""
                    INSERT INTO metadata_state (config_root, fingerprint, object_count, member_count, indexed_at)
                    SELECT config_root, '', object_count, member_count, indexed_at FROM metadata_state_legacy
                    """)
                conn.execute("DROP TABLE metadata_state_legacy")
        conn.executescript(SCHEMA_SQL)
        self._migrate_sync(conn)
        conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    @staticmethod
    def _migrate_file_ids(conn: sqlite3.Connection) -> None:
        """Copy indexed rows and rebuild FTS in one transaction."""
        try:
            conn.executescript(FILE_ID_MIGRATION_SQL)
        except sqlite3.DatabaseError:
            if conn.in_transaction:
                conn.rollback()
            raise

    def _fallback_to_memory(self) -> None:
        self.close()
        self.db_path = ":memory:"
        self._mem_conn = None
        self._initialize_schema()

    @staticmethod
    def _is_corrupt_db_error(exc: sqlite3.DatabaseError) -> bool:
        message = str(exc).casefold()
        return any(fragment in message for fragment in CORRUPT_DB_ERROR_FRAGMENTS)

    def _recover_corrupt_database(self) -> bool:
        """Delete an unusable disposable cache DB under the cross-process lock."""
        self.close()
        with index_storage_lock(self.db_path) as acquired:
            if not acquired:
                return False
            cleanup_index_storage(self.db_path, include_corrupt=True)
            return True

    def _handle_read_database_error(self, exc: sqlite3.DatabaseError) -> bool:
        if not self._is_corrupt_db_error(exc):
            return False
        if self.db_path != ":memory:":
            if not self._recover_corrupt_database():
                self._fallback_to_memory()
                return True
            try:
                self._initialize_schema()
            except sqlite3.DatabaseError:
                self._fallback_to_memory()
        return True

    def _read_list(self, query) -> list[dict[str, Any]]:
        try:
            rows = query(self._conn())
        except sqlite3.DatabaseError as exc:
            if not self._handle_read_database_error(exc):
                raise
            return []
        return [dict(row) for row in rows]

    def _read_optional_row(self, query) -> sqlite3.Row | None:
        try:
            return query(self._conn())
        except sqlite3.DatabaseError as exc:
            if not self._handle_read_database_error(exc):
                raise
            return None

    def _read_int(self, query) -> int:
        try:
            row = query(self._conn())
        except sqlite3.DatabaseError as exc:
            if not self._handle_read_database_error(exc):
                raise
            return 0
        return int(row[0]) if row else 0

    # ------------------------------------------------------------------
    # Connection management
    # ------------------------------------------------------------------

    def _make_conn(self) -> sqlite3.Connection:
        """Create a new SQLite connection with all required settings."""
        conn = sqlite3.connect(
            self.db_path,
            check_same_thread=False,
            isolation_level=None,  # autocommit; we manage transactions manually
        )
        conn.row_factory = sqlite3.Row

        def _safe_pragma(sql: str) -> sqlite3.Row | None:
            try:
                return conn.execute(sql).fetchone()
            except sqlite3.OperationalError:
                # Keep connection usable even when a particular pragma is unsupported.
                return None

        # Some filesystems/sandboxes do not support WAL; fallback to DELETE journal.
        journal_row = _safe_pragma("PRAGMA journal_mode=WAL")
        if journal_row is None or str(journal_row[0]).casefold() != "wal":
            _safe_pragma("PRAGMA journal_mode=DELETE")
        _safe_pragma("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        _safe_pragma(
            f"PRAGMA wal_autocheckpoint={self._read_env_int('BSL_SQLITE_WAL_AUTOCHECKPOINT', 1000, minimum=1)}"
        )
        # Wait up to 10 s before raising "database is locked" — prevents spurious
        # failures when the LSP/MCP thread tries to write while the indexer thread
        # holds BEGIN IMMEDIATE (e.g. full workspace reindex on initialize).
        _safe_pragma(f"PRAGMA busy_timeout={int(self._sqlite_profile['busy_timeout_ms'])}")
        _safe_pragma(f"PRAGMA cache_size={int(self._sqlite_profile['cache_size'])}")
        _safe_pragma(f"PRAGMA mmap_size={int(self._sqlite_profile['mmap_size'])}")
        _safe_pragma(f"PRAGMA temp_store={str(self._sqlite_profile['temp_store'])}")
        # Override SQLite LOWER with Python's Unicode-aware casefold so that
        # Cyrillic (and other non-ASCII) characters are handled correctly.
        conn.create_function("LOWER", 1, lambda x: x.casefold() if isinstance(x, str) else x)
        return conn

    def _conn(self) -> sqlite3.Connection:
        """Return an SQLite connection, creating it if needed."""
        if self.db_path == ":memory:":
            # Each SymbolIndex instance gets its own in-memory DB.
            if self._mem_conn is None or self._is_closed(self._mem_conn):
                self._mem_conn = self._make_conn()
                self._mem_revision_token = object()
            return self._mem_conn

        existing: sqlite3.Connection | None = getattr(self._conn_tls, "conn", None)
        if existing is None or self._is_closed(existing):
            existing = self._make_conn()
            self._conn_tls.conn = existing
            self._conn_tls.revision_token = object()
            with self._connections_lock:
                self._connections.add(existing)
        return existing

    def cache_revision(self) -> tuple:
        """Identify the view of the index on the calling thread's connection."""
        connection = self._conn()
        if self.db_path == ":memory:":
            return (self._mem_revision_token, connection.total_changes)
        try:
            stat = os.stat(self.db_path)
            identity = (stat.st_dev, stat.st_ino)
        except FileNotFoundError:
            identity = None
        # data_version sees other connections' commits. total_changes covers
        # mutations through this connection, including MCP's own indexing calls.
        return (
            self._conn_tls.revision_token,
            identity,
            connection.execute("PRAGMA data_version").fetchone()[0],
            connection.total_changes,
        )

    @staticmethod
    def _is_closed(conn: sqlite3.Connection) -> bool:
        try:
            conn.execute("SELECT 1")
            return False
        except sqlite3.ProgrammingError:
            return True

    @staticmethod
    def _path_size_bytes(path: Path) -> int:
        try:
            return path.stat().st_size
        except OSError:
            return 0

    @staticmethod
    def _index_size_stats(db_path: str) -> dict[str, int]:
        """Return file sizes for the main DB and sidecar WAL/SHM files."""
        if db_path == ":memory:":
            return {
                "db_size_bytes": 0,
                "wal_size_bytes": 0,
                "shm_size_bytes": 0,
                "index_size_bytes": 0,
            }

        db_size = SymbolIndex._path_size_bytes(Path(db_path))
        wal_size = SymbolIndex._path_size_bytes(Path(f"{db_path}-wal"))
        shm_size = SymbolIndex._path_size_bytes(Path(f"{db_path}-shm"))
        return {
            "db_size_bytes": db_size,
            "wal_size_bytes": wal_size,
            "shm_size_bytes": shm_size,
            "index_size_bytes": db_size + wal_size + shm_size,
        }

    def close(self) -> None:
        """Close every connection owned by this index, including worker threads."""
        migration = getattr(self, "_migration_thread", None)
        if migration is not None and migration is not threading.current_thread():
            join = getattr(migration, "join", None)
            if join is not None:
                # SQLite releases the GIL during execute(). Closing its connection
                # after a timed-out join can invalidate the handle still in use
                # by the migration, causing a native crash instead of an exception.
                join()
        if self.db_path == ":memory:":
            if self._mem_conn and not self._is_closed(self._mem_conn):
                self._mem_conn.close()
            self._mem_conn = None
        else:
            with self._connections_lock:
                connections = list(self._connections)
                self._connections.clear()
            for conn in connections:
                try:
                    if not self._is_closed(conn):
                        conn.close()
                except sqlite3.Error:
                    pass
            self._conn_tls = threading.local()

    def checkpoint(self, *, truncate: bool = False) -> dict[str, int]:
        """Checkpoint WAL pages; truncate the sidecar after an exclusive full pass."""
        if self.db_path == ":memory:":
            return {"busy": 0, "log_pages": 0, "checkpointed_pages": 0}
        mode = "TRUNCATE" if truncate else "PASSIVE"
        row = self._conn().execute(f"PRAGMA wal_checkpoint({mode})").fetchone()
        values = tuple(row or (0, 0, 0))
        return {
            "busy": int(values[0]),
            "log_pages": int(values[1]),
            "checkpointed_pages": int(values[2]),
        }

    def compact(self) -> dict[str, int]:
        """Rebuild the disposable DB to reclaim free pages, then truncate its WAL."""
        before = self._index_size_stats(self.db_path)["index_size_bytes"]
        self.checkpoint(truncate=True)
        self._conn().execute("VACUUM")
        self.checkpoint(truncate=True)
        after = self._index_size_stats(self.db_path)["index_size_bytes"]
        return {"before_bytes": before, "after_bytes": after, "reclaimed_bytes": before - after}

    # ------------------------------------------------------------------
    # Write operations
    # ------------------------------------------------------------------

    @property
    def _bulk_write_active(self) -> bool:
        """True only in the thread that currently holds the bulk_write transaction."""
        return bool(getattr(self._bulk_write_tls, "active", False))

    @contextmanager
    def bulk_write(self):
        """
        Bulk indexing: drop FTS sync triggers, one transaction, fast PRAGMA, then FTS rebuild.

        Use around many ``upsert_file`` / ``remove_file`` calls (e.g. full workspace index).
        Skips per-row FTS5 trigger work during inserts; rebuilds ``symbols_fts`` once at the end.
        Thread-safe: the flag is tracked per-thread so concurrent LSP/MCP writes in other
        threads still wrap their own transaction instead of piggy-backing on this one.
        """
        conn = self._conn()
        if self._bulk_write_active:
            raise RuntimeError("nested bulk_write is not supported")
        self._bulk_write_tls.active = True
        conn.execute("DROP TRIGGER IF EXISTS symbols_ai")
        conn.execute("DROP TRIGGER IF EXISTS symbols_ad")
        conn.execute("DROP TRIGGER IF EXISTS symbols_au")
        try:
            conn.execute("PRAGMA synchronous=OFF")
        except sqlite3.OperationalError:
            pass
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield
            conn.execute("COMMIT")
            conn.execute("INSERT INTO symbols_fts(symbols_fts) VALUES('rebuild')")
            conn.executescript(FTS5_TRIGGER_SQL)
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.OperationalError:
                pass
            try:
                conn.execute("INSERT INTO symbols_fts(symbols_fts) VALUES('rebuild')")
            except sqlite3.OperationalError:
                pass
            conn.executescript(FTS5_TRIGGER_SQL)
            raise
        finally:
            try:
                conn.execute("PRAGMA synchronous=NORMAL")
            except sqlite3.OperationalError:
                pass
            self._bulk_write_tls.active = False

    @staticmethod
    def _file_rows_match(
        conn: sqlite3.Connection, query: str, file_id: int, rows: list[tuple]
    ) -> bool:
        """Compare the stored payload in insert order without retaining a second copy."""
        with closing(conn.execute(query, (file_id,))) as stored:
            return all(
                tuple(actual) == expected
                for actual, expected in zip_longest(stored, rows, fillvalue=())
            )

    def _upsert_file_impl(
        self,
        conn: sqlite3.Connection,
        file_path: str,
        symbols: list[dict],
        calls: list[dict],
        now: float,
        *,
        skip_unchanged: bool,
    ) -> bool:
        if not symbols and not calls:
            return conn.execute("DELETE FROM files WHERE path = ?", (file_path,)).rowcount > 0

        symbol_columns = (
            "name, name_lower, line, character, end_line, end_character, "
            "kind, is_export, container, signature, doc_comment"
        )
        call_columns = (
            "caller_line, caller_character, caller_name, callee_name, callee_name_lower, "
            "callee_args_count, receiver_expression, receiver_shadowed"
        )
        symbol_rows = []
        for s in symbols:
            name = s.get("name", "")
            symbol_rows.append(
                (
                    name,
                    name.casefold(),
                    s.get("line", 0),
                    s.get("character", 0),
                    s.get("end_line", 0),
                    s.get("end_character", 0),
                    s.get("kind", "unknown"),
                    int(bool(s.get("is_export", False))),
                    s.get("container"),
                    s.get("signature"),
                    s.get("doc_comment"),
                )
            )
        call_rows = []
        for c in calls:
            name = c.get("callee_name", "")
            call_rows.append(
                (
                    c.get("caller_line", 0),
                    c.get("caller_character", 0),
                    c.get("caller_name"),
                    name,
                    name.casefold(),
                    c.get("callee_args_count", 0),
                    c.get("receiver_expression"),
                    int(bool(c.get("receiver_shadowed"))),
                )
            )

        file_row = conn.execute("SELECT id FROM files WHERE path = ?", (file_path,)).fetchone()
        if file_row is None:
            file_id = conn.execute("INSERT INTO files(path) VALUES (?)", (file_path,)).lastrowid
            assert file_id is not None
        else:
            file_id = file_row[0]

        # The interpolated column lists are fixed SQL identifiers shared with INSERT.
        if (
            skip_unchanged
            and file_row is not None
            and self._file_rows_match(
                conn,
                f"SELECT {symbol_columns} FROM symbols WHERE file_id = ? ORDER BY id",  # noqa: S608
                file_id,
                symbol_rows,
            )
            and self._file_rows_match(
                conn,
                f"SELECT {call_columns} FROM calls WHERE file_id = ? ORDER BY id",  # noqa: S608
                file_id,
                call_rows,
            )
        ):
            return False

        conn.execute("DELETE FROM symbols WHERE file_id = ?", (file_id,))
        conn.execute("DELETE FROM calls WHERE file_id = ?", (file_id,))
        conn.executemany(
            f"INSERT INTO symbols ({symbol_columns}, file_id, indexed_at) "  # noqa: S608
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ((*row, file_id, now) for row in symbol_rows),
        )
        conn.executemany(
            f"INSERT INTO calls ({call_columns}, file_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",  # noqa: S608
            ((*row, file_id) for row in call_rows),
        )
        return True

    def upsert_file(
        self,
        file_path: str,
        symbols: list[dict],
        calls: list[dict],
        *,
        skip_unchanged: bool = False,
    ) -> bool | None:
        """Replace a file's symbols and calls.

        With skip_unchanged, return whether the payload changed. Comparison and
        replacement share the write transaction so neither can race a writer.
        """
        conn = self._conn()
        now = time.time()
        if self._bulk_write_active:
            changed = self._upsert_file_impl(
                conn, file_path, symbols, calls, now, skip_unchanged=skip_unchanged
            )
        else:
            with conn:
                # isolation_level=None disables implicit BEGIN, including inside
                # with conn. Keep all rows and FTS updates in one atomic commit.
                conn.execute("BEGIN IMMEDIATE")
                changed = self._upsert_file_impl(
                    conn, file_path, symbols, calls, now, skip_unchanged=skip_unchanged
                )
        return changed if skip_unchanged else None

    def remove_file(self, file_path: str) -> None:
        """Remove all index data for a file (called when file is deleted)."""
        conn = self._conn()
        if self._bulk_write_active:
            conn.execute("DELETE FROM files WHERE path = ?", (file_path,))
        else:
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("DELETE FROM files WHERE path = ?", (file_path,))

    def save_commit(
        self,
        commit_hash: str,
        workspace_root: str = "",
        index_mode: str = "full",
        index_policy_version: int = INDEX_POLICY_VERSION,
    ) -> None:
        """Persist the last successfully indexed commit hash."""
        conn = self._conn()
        with conn:
            conn.execute(
                """
                INSERT INTO git_state
                    (id, commit_hash, indexed_at, workspace_root, index_mode, index_policy_version)
                VALUES (1, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    commit_hash = excluded.commit_hash,
                    indexed_at = excluded.indexed_at,
                    workspace_root = excluded.workspace_root,
                    index_mode = excluded.index_mode,
                    index_policy_version = excluded.index_policy_version
                """,
                (
                    commit_hash,
                    time.time(),
                    workspace_root,
                    index_mode,
                    index_policy_version,
                ),
            )

    # ------------------------------------------------------------------
    # Read operations
    # ------------------------------------------------------------------

    def find_symbol(
        self,
        name: str,
        file_filter: str | None = None,
        limit: int = 20,
        fuzzy: bool = False,
    ) -> list[dict[str, Any]]:
        """
        Find symbols by name.

        Args:
            name:        Exact name (case-insensitive) or FTS prefix when fuzzy=True.
            file_filter: If provided, restrict results to files matching this substring.
            limit:       Maximum number of results.
            fuzzy:       Use FTS5 prefix search instead of exact match.

        Returns:
            List of symbol dicts with all columns from the ``symbols`` table.
        """
        if fuzzy:
            fts_query = name.strip() + "*"
            sql = """
                SELECT s.*
                FROM symbols_with_paths s
                JOIN symbols_fts ON s.id = symbols_fts.rowid
                WHERE symbols_fts MATCH :fts_query
                  AND (:file_filter IS NULL OR instr(LOWER(s.file_path), LOWER(:file_filter)) > 0)
                ORDER BY rank
                LIMIT :limit
            """
            params: dict = {
                "fts_query": fts_query,
                "file_filter": file_filter,
                "limit": limit,
            }
            return self._read_list(lambda conn: conn.execute(sql, params).fetchall())
        else:
            # Match the row order of the name index independently of the join plan.
            sql = """
                SELECT s.*
                FROM symbols_with_paths s
                WHERE s.name_lower = :name_lower
                  AND (:file_filter IS NULL OR instr(LOWER(s.file_path), LOWER(:file_filter)) > 0)
                ORDER BY s.id
                LIMIT :limit
            """
            params = {
                "name_lower": name.casefold(),
                "file_filter": file_filter,
                "limit": limit,
            }
            return self._read_list(lambda conn: conn.execute(sql, params).fetchall())

    def find_symbol_candidates(
        self,
        name: str,
        file_filter: str | None = None,
        limit: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        """
        Return a stable page of exact symbol matches and the total match count.

        This is intentionally separate from ``find_symbol``: interactive
        hover/definition lookups retain their index-order fast path, while
        ambiguity responses get deterministic ordering and an explicit
        truncation contract.
        """
        receiver, _, method = name.rpartition(".")
        if receiver:
            rows = CallResolver(self).resolve(None, method, receiver)
            if file_filter:
                rows = [s for s in rows if file_filter.casefold() in s["file_path"].casefold()]
            return rows[:limit], len(rows)
        sql = """
            SELECT s.*, COUNT(*) OVER () AS candidate_count
            FROM symbols_with_paths s
            WHERE s.name_lower = :name_lower
              AND (:file_filter IS NULL OR instr(LOWER(s.file_path), LOWER(:file_filter)) > 0)
            ORDER BY
                s.file_path COLLATE NOCASE,
                s.file_path,
                s.line,
                s.character,
                s.kind,
                s.id
            LIMIT :limit
        """
        params = {
            "name_lower": name.casefold(),
            "file_filter": file_filter,
            "limit": limit,
        }
        rows = self._read_list(lambda conn: conn.execute(sql, params).fetchall())
        if not rows:
            return [], 0
        candidate_count = int(rows[0].pop("candidate_count"))
        for row in rows[1:]:
            row.pop("candidate_count", None)
        return rows, candidate_count

    def find_callers_count(self, callee_name: str) -> int:
        """Return the total number of call sites for *callee_name* (fast COUNT query)."""
        return self._read_int(
            lambda conn: conn.execute(
                "SELECT COUNT(*) FROM calls WHERE callee_name_lower = ?",
                (callee_name.casefold(),),
            ).fetchone()
        )

    def find_callers_count_non_recursive(self, callee_name: str) -> int:
        """Count call sites for *callee_name*, excluding recursive self-calls."""
        name_lo = callee_name.casefold()
        return self._read_int(
            lambda conn: conn.execute(
                """
                SELECT COUNT(*) FROM calls
                WHERE callee_name_lower = ?
                  AND (caller_name IS NULL OR LOWER(caller_name) != ?)
                """,
                (name_lo, name_lo),
            ).fetchone()
        )

    def find_unused_symbols(self, file_path: str) -> list[dict[str, Any]]:
        """Return non-export procedures/functions in *file_path* with zero non-recursive callers."""
        return self._read_list(
            lambda conn: conn.execute(
                """
                SELECT s.* FROM symbols_with_paths s
                WHERE s.file_path = ?
                  AND s.kind IN ('procedure', 'function')
                  AND s.is_export = 0
                  AND NOT EXISTS (
                      SELECT 1 FROM calls c
                      WHERE c.callee_name_lower = s.name_lower
                        AND (c.caller_name IS NULL OR LOWER(c.caller_name) != s.name_lower)
                  )
                ORDER BY s.line
                """,
                (file_path,),
            ).fetchall()
        )

    def find_callers(
        self,
        callee_name: str,
        limit: int | None = 50,
        scope_file: str | None = None,
        receiver_name: str | None = None,
        target_file: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Find all call sites that call *callee_name*.

        Args:
            target_file: Resolve call sites against this exact definition before limiting.
            callee_name: Bare name of the called procedure/function.
            limit:       Max rows to return (``None`` for unlimited).
            scope_file:  When given, restrict results to call sites in this
                         file. Bare-name calls to a non-exported (module-local)
                         symbol can only resolve within its own module, so
                         callers should be scoped to the defining file to
                         avoid attributing an unrelated same-named local
                         procedure's callers to it.
            receiver_name: When given, restrict *qualified* call sites
                         (``Модуль.Функция(...)``) to ones whose qualifier
                         names this exact module/object — the last dotted
                         segment of ``receiver_expression`` is compared
                         case-insensitively (covers both
                         ``ОбщийМодуль.Функция`` and
                         ``Справочники.Объект.Функция`` shapes). Bare/
                         unqualified calls (``receiver_expression IS NULL``)
                         are never excluded by this filter because a same-named
                         exported symbol elsewhere still cannot be ruled out.
                         Use for symbols with multiple same-named
                         definitions, where an unfiltered lookup would
                         attribute every qualified caller in the workspace
                         to whichever definition happened to be resolved.

        Returns dicts with: caller_file, caller_line, caller_name, callee_name.
        """
        sql = """
                SELECT f.path AS caller_file, c.caller_line, c.caller_character, c.caller_name, c.callee_name,
                       c.receiver_expression,
                       s.signature as caller_signature, s.line AS definition_line,
                       s.character AS definition_character, s.kind AS definition_kind,
                       s.end_line AS definition_end_line, s.end_character AS definition_end_character
                FROM files f
                CROSS JOIN calls c ON c.file_id = f.id
                LEFT JOIN symbols s ON s.name_lower = LOWER(c.caller_name) AND s.file_id = c.file_id AND s.kind != 'variable'
                WHERE c.callee_name_lower = :callee
                """
        params: dict[str, Any] = {"callee": callee_name.casefold()}
        if scope_file is not None:
            sql += " AND f.path = :path"
            params["path"] = scope_file
        else:
            # Find matching paths through the call index. Reading those paths
            # in lexical order lets the outer query stop at LIMIT without sorting calls.
            sql += """
                AND f.path IN (
                    SELECT hit.path
                    FROM (
                        SELECT DISTINCT file_id FROM calls WHERE callee_name_lower = :callee
                    ) matched
                    JOIN files hit ON hit.id = matched.file_id
                )
                """
        if receiver_name is not None:
            sql += """ AND (
                c.receiver_expression IS NULL
                OR LOWER(c.receiver_expression) = LOWER(:receiver)
                OR LOWER(c.receiver_expression) LIKE '%.' || LOWER(:receiver)
            )"""
            params["receiver"] = receiver_name
        if target_file is not None:
            sql += " AND NOT c.receiver_shadowed"
        sql += " ORDER BY f.path, c.caller_line, c.id"
        if target_file is not None:
            resolver = CallResolver(self)

            def matching_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
                matches = []
                sites: dict[tuple[str, str | None], bool] = {}
                for row in conn.execute(sql, params):
                    if limit is not None and len(matches) >= limit:
                        break
                    key = (row["caller_file"], row["receiver_expression"])
                    if key not in sites:
                        targets = resolver.resolve(key[0], callee_name, key[1])
                        sites[key] = any(s["file_path"] == target_file for s in targets)
                    if sites[key]:
                        matches.append(row)
                return matches

            return self._read_list(matching_rows)
        if limit is not None:
            sql += " LIMIT :limit"
            params["limit"] = limit
        return self._read_list(lambda conn: conn.execute(sql, params).fetchall())

    def resolve_indexed_call(
        self, caller_file: str, line: int, character: int, name: str, prefix: str
    ) -> list[dict[str, Any]]:
        """Bind an indexed call only if the editor still shows its exact receiver."""
        site = self._read_optional_row(
            lambda conn: conn.execute(
                """
                SELECT receiver_expression FROM calls
                WHERE file_id = (SELECT id FROM files WHERE path = ?)
                  AND caller_line = ? AND caller_character = ? AND callee_name_lower = ?
                  AND NOT receiver_shadowed AND receiver_expression IS NOT NULL
                """,
                (caller_file, line, character, name.casefold()),
            ).fetchone()
        )
        if site is None:
            return []
        receiver = site["receiver_expression"]
        before, dot, _ = prefix.rstrip().rpartition(".")
        if not dot or not before.rstrip().casefold().endswith(receiver.casefold()):
            return []
        lead = before.rstrip()[: -len(receiver)]
        if (lead and (lead[-1].isalnum() or lead[-1] == "_")) or lead.rstrip().endswith("."):
            return []
        return CallResolver(self).resolve(caller_file, name, receiver)

    def find_callees(
        self,
        caller_file: str,
        caller_name: str | None = None,
        caller_line: int | None = None,
    ) -> list[dict[str, Any]]:
        """
        Find all symbols called from *caller_file*.

        When *caller_name* is given, filters to calls made by that function
        (by matching the ``caller_name`` column in the calls table).
        When *caller_line* is given instead, uses a ±15-line window.

        Returns dicts with: caller_file, caller_line, callee_name + resolved definition.
        """
        sql = """
            SELECT callee_name, caller_line, caller_character, callee_args_count,
                   receiver_expression, receiver_shadowed
            FROM calls WHERE file_id = (SELECT id FROM files WHERE path = ?)
        """
        args: list[Any] = [caller_file]
        if caller_name is not None:
            sql += " AND caller_name = ?"
            args.append(caller_name)
        elif caller_line is not None:
            sql += " AND caller_line BETWEEN ? AND ?"
            args.extend((caller_line - 15, caller_line + 15))
        sql += " ORDER BY caller_line, caller_character, id"
        rows = self._read_list(lambda conn: conn.execute(sql, args).fetchall())
        resolver = CallResolver(self)
        result = []
        for row in rows:
            targets = (
                []
                if row["receiver_shadowed"]
                else resolver.resolve(caller_file, row["callee_name"], row["receiver_expression"])
            )
            for target in targets or [None]:
                result.append(
                    {
                        **row,
                        "callee_file": target["file_path"] if target else None,
                        "callee_line": target["line"] if target else None,
                        "callee_sig": target["signature"] if target else None,
                        "definition": target,
                    }
                )
        return result

    def get_file_symbols(self, file_path: str) -> list[dict[str, Any]]:
        """Return all symbols defined in a file, ordered by line."""
        return self._read_list(
            lambda conn: conn.execute(
                "SELECT * FROM symbols_with_paths WHERE file_path = ? ORDER BY line",
                (file_path,),
            ).fetchall()
        )

    def get_indexed_files(self) -> set[str]:
        """Return file paths currently represented by symbol or call rows."""
        rows = self._read_list(lambda conn: conn.execute("SELECT path FROM files").fetchall())
        return {str(row["path"]) for row in rows}

    def get_last_commit(self) -> str | None:
        """Return the last indexed commit hash, or None if not yet indexed."""
        row = self._read_optional_row(
            lambda conn: conn.execute("SELECT commit_hash FROM git_state WHERE id = 1").fetchone()
        )
        return row["commit_hash"] if row else None

    def get_last_index_mode(self) -> str | None:
        """Return the mode used for the last complete workspace pass."""
        row = self._read_optional_row(
            lambda conn: conn.execute("SELECT index_mode FROM git_state WHERE id = 1").fetchone()
        )
        return str(row["index_mode"]) if row else None

    def get_last_index_policy_version(self) -> int | None:
        """Return the discovery policy used for the last complete workspace pass."""
        row = self._read_optional_row(
            lambda conn: conn.execute(
                "SELECT index_policy_version FROM git_state WHERE id = 1"
            ).fetchone()
        )
        return int(row["index_policy_version"]) if row else None

    def get_module_exports(
        self,
        module_name: str,
        *,
        member_prefix: str = "",
        common_only: bool = False,
    ) -> list[dict[str, Any]]:
        """Find exports of a Designer common module or a standalone module by name."""
        name_lo = module_name.casefold()
        return self._read_list(
            lambda conn: conn.execute(
                """
                SELECT s.* FROM symbols_with_paths s
                WHERE s.is_export = 1 AND substr(s.name_lower, 1, length(:prefix)) = :prefix
                  AND s.file_path IN (
                    SELECT path FROM (
                        SELECT path, LOWER(REPLACE(path, '\\', '/')) AS normalized FROM files
                    )
                    WHERE substr(normalized, -length(:common)) = :common
                       OR substr(normalized, -length(:bsl)) = :bsl
                       OR substr(normalized, -length(:os)) = :os
                  )
                ORDER BY s.name_lower, s.file_path, s.line
                """,
                {
                    "common": f"/commonmodules/{name_lo}/ext/module.bsl",
                    "bsl": None if common_only else f"/{name_lo}.bsl",
                    "os": None if common_only else f"/{name_lo}.os",
                    "prefix": member_prefix.casefold(),
                },
            ).fetchall()
        )

    # ------------------------------------------------------------------
    # Metadata write operations
    # ------------------------------------------------------------------

    def upsert_metadata(
        self,
        meta_objects: list,
        *,
        config_root: str = "",
        fingerprint: str | None = None,
        name: str = "",
        is_extension: bool = False,
    ) -> int:
        """
        Replace the metadata objects in one configuration partition.

        Args:
            meta_objects: List of MetaObject dataclass instances.

        Returns:
            Total number of members upserted.
        """
        from onec_hbk_bsl.indexer.metadata_registry import KIND_TO_COLLECTION  # noqa: PLC0415

        conn = self._conn()
        now = time.time()
        total_members = 0

        with conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM meta_objects WHERE config_root = ?", (config_root,))

            for obj in meta_objects:
                collection = KIND_TO_COLLECTION.get(obj.kind, "")
                base_uuid = obj.extended_object.strip("{}").casefold()
                obj_id = conn.execute(
                    """
                    INSERT OR REPLACE INTO meta_objects
                        (name, name_lower, kind, synonym_ru, file_path, collection, indexed_at,
                         config_root, uuid, adopted, base_uuid)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        obj.name,
                        obj.name.casefold(),
                        obj.kind,
                        obj.synonym_ru,
                        obj.file_path,
                        collection,
                        now,
                        config_root,
                        obj.uuid.casefold(),
                        obj.adopted,
                        base_uuid if _METADATA_UUID.fullmatch(base_uuid) else "",
                    ),
                ).lastrowid

                if obj.members:
                    conn.executemany(
                        """
                        INSERT INTO meta_members (object_id, name, name_lower, kind, type_info, synonym_ru)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        [
                            (obj_id, m.name, m.name.casefold(), m.kind, m.type_info, m.synonym_ru)
                            for m in obj.members
                        ],
                    )
                    total_members += len(obj.members)

            if fingerprint is not None:
                self._write_metadata_state(
                    conn,
                    config_root,
                    fingerprint,
                    len(meta_objects),
                    total_members,
                    name,
                    is_extension,
                )
        return total_members

    def get_metadata_state(self, config_root: str) -> dict[str, Any] | None:
        """Return cached metadata crawl state for *config_root*, if present."""
        row = self._read_optional_row(
            lambda conn: conn.execute(
                """
                SELECT config_root, fingerprint, object_count, member_count, indexed_at
                FROM metadata_state
                WHERE config_root = ?
                """,
                (config_root,),
            ).fetchone()
        )
        return dict(row) if row else None

    def save_metadata_state(
        self,
        *,
        config_root: str,
        fingerprint: str,
        object_count: int,
        member_count: int,
    ) -> None:
        """Persist metadata crawl fingerprint and counts."""
        conn = self._conn()
        with conn:
            self._write_metadata_state(conn, config_root, fingerprint, object_count, member_count)

    @staticmethod
    def _write_metadata_state(
        conn: sqlite3.Connection,
        config_root: str,
        fingerprint: str,
        object_count: int,
        member_count: int,
        name: str = "",
        is_extension: bool = False,
    ) -> None:
        conn.execute(
            """
                INSERT INTO metadata_state
                    (config_root, fingerprint, object_count, member_count, indexed_at, name, is_extension)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(config_root) DO UPDATE SET
                    fingerprint = excluded.fingerprint,
                    object_count = excluded.object_count,
                    member_count = excluded.member_count,
                    indexed_at = excluded.indexed_at,
                    name = excluded.name,
                    is_extension = excluded.is_extension
                """,
            (config_root, fingerprint, object_count, member_count, time.time(), name, is_extension),
        )

    def metadata_roots(self) -> list[dict[str, Any]]:
        return self._read_list(
            lambda conn: conn.execute(
                "SELECT config_root, name, is_extension, indexed_at FROM metadata_state ORDER BY name, config_root"
            ).fetchall()
        )

    def metadata_base_roots(self, extension_root: str) -> set[str]:
        """Find bases that contain each adopted object of the extension."""
        return {
            row["config_root"]
            for row in self._read_list(
                lambda conn: conn.execute(
                    """
                SELECT c.config_root FROM metadata_state c WHERE NOT c.is_extension
                AND NOT EXISTS (
                    SELECT 1 FROM meta_objects a WHERE a.config_root = ? AND a.adopted
                    AND NOT EXISTS (
                        SELECT 1 FROM meta_objects b WHERE b.config_root = c.config_root
                        AND b.kind = a.kind AND b.name_lower = a.name_lower
                        AND (a.base_uuid = '' OR b.uuid = a.base_uuid)
                    )
                )
                """,
                    (extension_root,),
                ).fetchall()
            )
        }

    def prune_metadata_roots(self, roots: set[str]) -> None:
        obsolete = [
            (row["config_root"],)
            for row in self.metadata_roots()
            if row["config_root"] not in roots
        ]
        if obsolete:
            conn = self._conn()
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.executemany("DELETE FROM meta_objects WHERE config_root = ?", obsolete)
                conn.executemany("DELETE FROM metadata_state WHERE config_root = ?", obsolete)

    # ------------------------------------------------------------------
    # Metadata read operations
    # ------------------------------------------------------------------

    def get_meta_members(
        self,
        object_name: str,
        member_prefix: str = "",
        *,
        object_kind: str | None = None,
        config_root: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Return metadata members for the given object name (case-insensitive).

        Args:
            object_name: Technical name of the 1C object (e.g. 'Контрагенты').
            member_prefix: If provided, filter members whose name starts with this prefix.
            object_kind: If provided, require the exact metadata kind. This avoids
                choosing an arbitrary same-named object from another collection.

        Returns:
            List of member dicts with keys: name, kind, type_info, synonym_ru, object_name, object_kind.
        """
        return self._read_list(
            lambda conn: conn.execute(
                """
                WITH owner AS (
                    SELECT id, name, kind FROM meta_objects
                    WHERE config_root = COALESCE(?, (
                        SELECT config_root FROM metadata_state ORDER BY is_extension, config_root LIMIT 1
                    ), '')
                        AND name_lower = ? AND (? IS NULL OR kind = ?)
                    ORDER BY kind LIMIT 1
                )
                SELECT m.name, m.kind, m.type_info, m.synonym_ru,
                       o.name AS object_name, o.kind AS object_kind
                FROM owner o JOIN meta_members m ON m.object_id = o.id
                WHERE m.name_lower LIKE ? ORDER BY m.name_lower
                """,
                (
                    config_root,
                    object_name.casefold(),
                    object_kind,
                    object_kind,
                    f"{member_prefix.casefold()}%",
                ),
            ).fetchall()
        )

    def find_meta_object_candidates(
        self,
        object_name: str,
        *,
        object_kind: str | None = None,
        config_root: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return deterministic exact-name candidates without guessing across kinds."""
        if object_kind is None:
            return self._read_list(
                lambda conn: conn.execute(
                    "SELECT name, kind, synonym_ru, collection FROM meta_objects "  # noqa: S608
                    f"WHERE config_root = COALESCE(?, {_DEFAULT_METADATA_ROOT}) AND name_lower = ? ORDER BY kind, name",
                    (config_root, object_name.casefold()),
                ).fetchall()
            )
        return self._read_list(
            lambda conn: conn.execute(
                "SELECT name, kind, synonym_ru, collection FROM meta_objects "  # noqa: S608
                f"WHERE config_root = COALESCE(?, {_DEFAULT_METADATA_ROOT}) AND name_lower = ? AND kind = ? ORDER BY name",
                (config_root, object_name.casefold(), object_kind),
            ).fetchall()
        )

    def find_meta_object(self, object_name: str) -> dict[str, Any] | None:
        """Return the first deterministic metadata object candidate for compatibility."""
        candidates = self.find_meta_object_candidates(object_name)
        return candidates[0] if candidates else None

    def find_meta_objects_by_collection(
        self,
        collection: str,
        prefix: str = "",
        *,
        config_root: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Return all objects in a 1C global collection (e.g. 'Справочники').

        Args:
            collection: Russian collection name (e.g. 'Справочники', 'Документы').
            prefix: If provided, filter by name prefix.
        """
        if prefix:
            prefix_lo = prefix.casefold()
            return self._read_list(
                lambda conn: conn.execute(
                    "SELECT name, kind, synonym_ru FROM meta_objects "  # noqa: S608
                    f"WHERE config_root = COALESCE(?, {_DEFAULT_METADATA_ROOT}) AND collection = ? AND name_lower LIKE ? ORDER BY name_lower LIMIT 100",
                    (config_root, collection, f"{prefix_lo}%"),
                ).fetchall()
            )
        else:
            return self._read_list(
                lambda conn: conn.execute(
                    "SELECT name, kind, synonym_ru FROM meta_objects "  # noqa: S608
                    f"WHERE config_root = COALESCE(?, {_DEFAULT_METADATA_ROOT}) AND collection = ? ORDER BY name_lower LIMIT 100",
                    (config_root, collection),
                ).fetchall()
            )

    def has_metadata(self) -> bool:
        """Return True if any metadata objects are indexed."""
        return (
            self._read_int(
                lambda conn: conn.execute("SELECT COUNT(*) FROM meta_objects").fetchone()
            )
            > 0
        )

    @staticmethod
    def _empty_stats() -> dict[str, Any]:
        return {
            "symbol_count": 0,
            "file_count": 0,
            "call_count": 0,
            "meta_object_count": 0,
            "last_commit": None,
            "indexed_at": None,
            "workspace_root": None,
        }

    @staticmethod
    def _read_stats(conn: sqlite3.Connection) -> dict[str, Any]:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(symbols)")}
        file_count_sql = (
            "SELECT COUNT(DISTINCT file_id) FROM symbols"
            if "file_id" in columns
            else "SELECT COUNT(DISTINCT file_path) FROM symbols"
        )
        row = conn.execute(
            "SELECT commit_hash, indexed_at, workspace_root FROM git_state WHERE id = 1"
        ).fetchone()
        return {
            "symbol_count": conn.execute("SELECT COUNT(*) FROM symbols").fetchone()[0],
            "file_count": conn.execute(file_count_sql).fetchone()[0],
            "call_count": conn.execute("SELECT COUNT(*) FROM calls").fetchone()[0],
            "meta_object_count": conn.execute("SELECT COUNT(*) FROM meta_objects").fetchone()[0],
            "last_commit": row[0] if row else None,
            "indexed_at": row[1] if row else None,
            "workspace_root": row[2] if row else None,
        }

    def get_stats(self) -> dict[str, Any]:
        """Return index statistics using the live connection."""
        try:
            stats = self._read_stats(self._conn())
        except sqlite3.DatabaseError as exc:
            if not self._handle_read_database_error(exc):
                raise
            stats = self._empty_stats()
        stats.update(self._index_size_stats(self.db_path))
        stats["max_size_bytes"] = self.max_size_bytes
        stats["over_size_limit"] = bool(
            self.max_size_bytes and stats["index_size_bytes"] > self.max_size_bytes
        )
        return stats

    @classmethod
    def read_status(
        cls,
        workspace: str,
        config: ResolvedConfig,
        db_path: str,
        *,
        running: bool = False,
        pending: bool = False,
    ) -> dict[str, Any]:
        """Inspect persisted state without opening a writer or initializing a database."""
        if config.index_mode == "off":
            db_path = ":memory:"
        sizes = cls._index_size_stats(db_path)
        stats = cls._empty_stats()
        available = True
        if db_path != ":memory:" and Path(db_path).is_file():
            uri = Path(db_path).resolve().as_uri() + "?mode=ro"
            # A checkpointed DB can be inspected without creating WAL/SHM sidecars.
            if not sizes["wal_size_bytes"]:
                uri += "&immutable=1"
            try:
                if sizes["wal_size_bytes"] and not sizes["shm_size_bytes"]:
                    available = False
                else:
                    with closing(sqlite3.connect(uri, uri=True, timeout=0.1)) as conn:
                        conn.execute("BEGIN")
                        stats = cls._read_stats(conn)
            except sqlite3.DatabaseError:
                available = False
        ready = bool(stats["symbol_count"] or stats["indexed_at"])
        if config.index_mode == "off":
            state = "disabled"
        elif running or pending:
            state = "indexing"
        elif not available:
            state = "unavailable"
        else:
            state = "ready" if ready else "not_built"
        budget = config.index_max_bytes
        overrides = dict(config.overrides)
        if db_path != ":memory:" and os.environ.get("INDEX_DB_PATH"):
            overrides["index-db-path"] = "environment"
        return {
            **stats,
            **sizes,
            "workspace_root": workspace,
            "db_path": db_path,
            "config_path": str(config.source_path) if config.source_path is not None else None,
            "config_overrides": overrides,
            "index_mode": config.index_mode,
            "index_state": state,
            "ready": ready,
            "indexing": running or pending,
            "reindex_running": running,
            "reindex_pending": pending,
            "max_size_bytes": budget,
            "over_size_limit": bool(budget and sizes["index_size_bytes"] > budget),
        }
