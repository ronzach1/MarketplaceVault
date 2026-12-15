import hmac
import sqlite3
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path
from threading import Lock
from typing import Iterator

from .config import ConfigurationError

BUSY_SECONDS = 2.0
APPLICATION_ID = 0x4D56544C
SCHEMA_VERSION = 1


class DatabaseBusy(Exception):
    pass


class Database:
    def __init__(self, path: Path, *, read_only: bool = False):
        self.path = path.resolve()
        self._mode = "ro" if read_only else "rw"
        self._writer = Lock()

    def connect(self, *, mode: str | None = None) -> sqlite3.Connection:
        location = self.path.as_uri() + "?mode=" + (mode or self._mode)
        connection = sqlite3.connect(location, uri=True, timeout=BUSY_SECONDS, isolation_level=None)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA synchronous = FULL")
        except BaseException:
            connection.close()
            raise
        return connection

    @contextmanager
    def transaction(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        writer_slot = self._writer_slot() if write else nullcontext()
        with writer_slot, closing(self.connect()) as connection:
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            with connection:
                yield connection

    @contextmanager
    def _writer_slot(self) -> Iterator[None]:
        # Queue local writers in Python instead of competing through SQLite's busy polling.
        if not self._writer.acquire(timeout=BUSY_SECONDS):
            raise DatabaseBusy()
        try:
            yield
        finally:
            self._writer.release()

    @contextmanager
    def keep_wal_open(self) -> Iterator[None]:
        # An idle connection prevents last-close checkpoints between requests.
        with closing(self.connect()) as connection:
            connection.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchall()
            yield

    def initialize(self, key_check: bytes) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect(mode="rwc")) as connection:
            application = connection.execute("PRAGMA application_id").fetchone()[0]
            objects = connection.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone()
            if application != APPLICATION_ID and (application or objects):
                raise ConfigurationError("Expected a new or existing MarketplaceVault database")
            if connection.execute("PRAGMA journal_mode = WAL").fetchone()[0] != "wal":
                raise ConfigurationError("SQLite WAL mode is required")
            connection.execute("BEGIN IMMEDIATE")
            with connection:
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                if version == 0:
                    if connection.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
                        raise ConfigurationError("Refusing to initialize an unversioned database with existing objects")
                    self._apply_schema(connection, "schema.sql")
                    connection.execute("INSERT INTO vault_metadata VALUES ('key_check', ?)", (key_check,))
                    self._apply_schema(connection, "operations.sql")
                    connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
                    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                self._verify(connection, key_check)

    def verify(self, key_check: bytes, *, journal_mode: str = "wal") -> None:
        with self.transaction() as connection:
            self._verify(connection, key_check, journal_mode=journal_mode)

    @staticmethod
    def _apply_schema(connection: sqlite3.Connection, filename: str) -> None:
        schema = Path(__file__).with_name(filename).read_text(encoding="utf-8")
        statement = ""
        for line in schema.splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                connection.execute(statement)
                statement = ""
        if statement.strip():
            raise ConfigurationError("Incomplete schema statement")

    @classmethod
    def _verify(cls, connection: sqlite3.Connection, key_check: bytes, *, journal_mode: str = "wal") -> None:
        if (connection.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID
                or connection.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION):
            raise ConfigurationError("Expected a MarketplaceVault database with a supported schema")
        if connection.execute("PRAGMA journal_mode").fetchone()[0] != journal_mode:
            raise ConfigurationError(f"SQLite {journal_mode.upper()} journal mode is required")
        cls._verify_key(connection, key_check)
        read_operational_state(connection)

    @staticmethod
    def _verify_key(connection: sqlite3.Connection, key_check: bytes) -> None:
        row = connection.execute("SELECT value FROM vault_metadata WHERE name = 'key_check'").fetchone()
        if row is None or not hmac.compare_digest(row[0], key_check):
            raise ConfigurationError("The master key does not match this database")


def read_operational_state(connection: sqlite3.Connection) -> sqlite3.Row:
    row = connection.execute(
        "SELECT maintenance, recovery_locked FROM operational_state WHERE id = 1"
    ).fetchone()
    if row is None:
        raise sqlite3.DatabaseError("Missing operational state")
    return row
