"""Verified, recovery-locked SQLite snapshots for local inspection."""
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import mkdtemp

from .config import ConfigurationError
from .database import Database, read_operational_state
from .integrity import check_integrity
from .shared_inventory import SharedInventory


def create_snapshot(store: SharedInventory, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    work = Path(mkdtemp(prefix="snapshot-", dir=directory))
    snapshot = work / "inventory.sqlite3"
    try:
        with closing(store.db.connect(mode="ro")) as source, closing(sqlite3.connect(snapshot)) as copy:
            source.backup(copy)
            copy.execute("PRAGMA journal_mode = DELETE")
            with copy:
                copy.execute("UPDATE operational_state SET maintenance=1, recovery_locked=1 WHERE id=1")
        verify_snapshot(store, snapshot)
    except BaseException:
        snapshot.unlink(missing_ok=True)
        work.rmdir()
        raise
    return snapshot


def verify_snapshot(store: SharedInventory, snapshot: Path) -> dict:
    copy_db = Database(snapshot, read_only=True)
    copy_db.verify(store.crypto.key_check(), journal_mode="delete")
    with copy_db.transaction() as db:
        state = read_operational_state(db)
        if not state["recovery_locked"] or not state["maintenance"]:
            raise ConfigurationError("Expected a recovery-locked snapshot")
    report = check_integrity(SharedInventory(copy_db, store.crypto, store.ttl, store.clock))
    if not report["ok"]:
        raise ConfigurationError("Snapshot failed its integrity checks")
    return report
