"""Local demonstration. Marketplace adapters exchange data in process."""
import csv
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from pathlib import Path
from secrets import randbelow
from tempfile import TemporaryDirectory
from threading import Barrier
from uuid import uuid4

from .contract import ApiError, OrderRequest, ReservationLine
from .crypto import VaultCrypto
from .database import Database
from .integrity import check_integrity
from .marketplace_stock import stock_rows
from .recovery import create_snapshot, verify_snapshot
from .shared_inventory import HARBOR_HOLD_SECONDS, SharedInventory

CATALOG = {
    1: ("Aurora Soundpack", 101, "aurora"),
    2: ("Field Notes Pro", 102, "field-notes"),
    3: ("Pixel Studio", 103, "pixel-studio"),
}
SYNTHETIC_KEY = re.compile(r"DEMO-[A-Z0-9-]{1,80}", re.ASCII)


class DemoClock:
    def __init__(self):
        self.offset = 0

    def __call__(self):
        return time.time() + self.offset

    def advance(self, seconds):
        self.offset += seconds


def _load_key(path: Path) -> bytes:
    try:
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as target:
            target.write(os.urandom(32))
    except FileExistsError:
        pass
    with path.open("rb") as source:
        return source.read(33)


class Demo:
    def __init__(self, directory: Path, clock=None, *, seed=True):
        self.directory = directory.resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        database = Database(self.directory / "inventory.sqlite3")
        key_path = self.directory / "master.key"
        if database.path.exists():
            with key_path.open("rb") as source:
                master = source.read(33)
            crypto = VaultCrypto(master)
            Database(database.path, read_only=True).verify(crypto.key_check())
        else:
            crypto = VaultCrypto(_load_key(key_path))
            database.initialize(crypto.key_check())
        self.clock = clock if clock is not None else DemoClock()
        self.store = SharedInventory(database, crypto, 30, self.clock)
        with database.transaction(write=True) as db:
            if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='demo_catalog'").fetchone():
                Database._apply_schema(db, "demo.sql")
                for product, (name, sku, listing) in CATALOG.items():
                    db.execute("INSERT INTO products VALUES (?)", (product,))
                    db.execute("INSERT INTO orchard_products VALUES (?, ?, 1)", (product, sku))
                    db.execute("INSERT INTO harbor_products VALUES (?, ?, ?, 1)", (product, listing, listing))
                    db.execute("INSERT INTO demo_catalog VALUES (?, ?)", (product, name))
                    db.execute("INSERT INTO simulated_stock(product_id) VALUES (?)", (product,))
                    if seed:
                        self.store._import_values(db, product, [
                            f"DEMO-{listing.upper()}-{index:02}" for index in range(1, 6)
                        ])

    def import_csv(self, source: Path) -> dict:
        with Path(source).open("rb") as file:
            raw = file.read(1_048_577)
        if len(raw) > 1_048_576:
            raise ValueError("CSV exceeds the one-megabyte demo limit")
        rows = csv.DictReader(StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        if rows.fieldnames != ["product_id", "key"]:
            raise ValueError("Expected CSV columns product_id,key")
        grouped = {}
        for number, row in enumerate(rows, 1):
            if number > 5000 or None in row or row["product_id"] not in ("1", "2", "3"):
                raise ValueError("Expected at most 5,000 rows with a catalog product ID")
            if not SYNTHETIC_KEY.fullmatch(row["key"] or ""):
                raise ValueError("Import requires synthetic keys starting with DEMO-")
            grouped.setdefault(int(row["product_id"]), []).append(row["key"])
        if not grouped:
            raise ValueError("Expected at least one inventory row")
        imported = duplicates = 0
        with self.store.db.transaction(write=True) as db:
            self.store._require_unlocked(db)
            for product, values in grouped.items():
                count, skipped = self.store._import_values(db, product, values)
                imported += count
                duplicates += skipped
        return {"imported": imported, "duplicates": duplicates}

    def reserve(self, market, product, quantity, *, store=None):
        store = self.store if store is None else store
        _, sku, listing = CATALOG[product]
        if market == "Orchard":
            return store.reserve([ReservationLine(sku, quantity)])["reservation_id"]
        if market == "Harbor":
            request = str(uuid4())
            return request if store.harbor_reserve(request, [(listing, quantity)])[listing] else None
        raise ValueError("Unknown simulated marketplace")

    def fulfill(self, market, reservation, *, order_number=None):
        if market == "Orchard":
            result = self.store.confirm(OrderRequest(
                reservation, order_number if order_number is not None else 1 + randbelow(2**63 - 1),
            ))
            return result["order_id"], [item for row in result["stock"] for item in row["inventory"]]
        if market == "Harbor":
            result = self.store.harbor_provision(reservation)
            if result is None:
                raise ApiError(409, "hold_unavailable", "Checkout hold is unavailable")
            return result[0]["order_id"], [item for row in result for item in row["items"]]
        raise ValueError("Unknown simulated marketplace")

    def open_checkout(self):
        with self.store.db.transaction() as db:
            row = db.execute(
                """SELECT r.marketplace, coalesce(h.external_id, r.id)
                   FROM reservations r LEFT JOIN harbor_reservations h ON h.reservation_id = r.id
                   WHERE r.state = 'active' OR (r.marketplace = 'orchard' AND r.state = 'expired')
                   ORDER BY r.created_at DESC, r.id DESC LIMIT 1"""
            ).fetchone()
        return (row[0].title(), row[1]) if row else None

    def stock(self, *, sync=False):
        with self.store.db.transaction(write=sync) as db:
            report = stock_rows(db, self.clock())
            for row in report["products"]:
                product = row["product_id"]
                row["name"] = CATALOG[product][0]
                if sync:
                    available = row["available"] if not report["blocked"] else 0
                    db.execute("UPDATE simulated_stock SET orchard=?, harbor=? WHERE product_id=?",
                               (available if row["orchard_enabled"] else 0,
                                available if row["harbor_enabled"] else 0, product))
                orchard, harbor = db.execute(
                    "SELECT orchard, harbor FROM simulated_stock WHERE product_id=?", (product,)
                ).fetchone()
                row.update(orchard_advertised=orchard, harbor_advertised=harbor)
        return report["products"]

    def race(self, product):
        """Race independent connections for one available key."""
        barrier = Barrier(2, timeout=5)

        def request(market):
            db = Database(self.store.db.path)
            participant = SharedInventory(db, self.store.crypto, self.store.ttl, self.clock)
            barrier.wait()
            try:
                return self.reserve(market, product, 1, store=participant)
            except ApiError as error:
                if error.body["code"] == "insufficient_stock":
                    return None
                raise

        with ThreadPoolExecutor(max_workers=2) as workers:
            return dict(zip(("Orchard", "Harbor"), workers.map(request, ("Orchard", "Harbor"))))


def run_scenario(path: Path) -> dict:
    demo = Demo(path, seed=False)
    log = {}

    def record(step, condition):
        if not condition:
            raise RuntimeError(f"Scenario failed at {step}")
        log[step] = "passed"

    with TemporaryDirectory() as directory:
        csv_path = Path(directory) / "inventory.csv"
        csv_path.write_text("product_id,key\n1,DEMO-SCENARIO-RACE\n2,DEMO-SCENARIO-TTL\n3,DEMO-SCENARIO-CHECKOUT\n",
                            encoding="utf-8")
        record("CSV import and deduplication", demo.import_csv(csv_path)["imported"] == 3
               and demo.import_csv(csv_path)["duplicates"] == 3)
    with demo.store.db.transaction() as db:
        row = db.execute("SELECT ciphertext FROM inventory WHERE product_id=1").fetchone()
    record("Encrypted storage", b"DEMO-SCENARIO-RACE" not in row[0] and check_integrity(demo.store)["ok"])
    record("Initial stock synchronization", demo.stock(sync=True)[0]["harbor_advertised"] == 1)
    race = demo.race(1)
    record("Cross-marketplace last-key race", sum(hold is not None for hold in race.values()) == 1)
    winner, hold = next((market, hold) for market, hold in race.items() if hold is not None)
    order, items = demo.fulfill(winner, hold)
    record("Fulfillment", len(items) == 1 and items[0]["value"] == "DEMO-SCENARIO-RACE")
    demo.store.return_items(order, [items[0]["id"]])
    record("Quarantine and stock reconciliation", demo.stock(sync=True)[0]["quarantined"] == 1
           and demo.stock()[0]["orchard_advertised"] == demo.stock()[0]["harbor_advertised"] == 0)
    orchard = demo.reserve("Orchard", 2, 1)
    demo.clock.advance(31)
    record("Expiry releases stock", demo.stock()[1]["available"] == 1)
    demo.store.renew(orchard)
    record("Renewal reacquires stock", demo.stock()[1]["available"] == 0
           and len(demo.fulfill("Orchard", orchard)[1]) == 1)
    harbor = demo.reserve("Harbor", 3, 1)
    demo.clock.advance(HARBOR_HOLD_SECONDS + 1)
    record("Uncertain checkout stays held", demo.stock()[2]["overdue_harbor"] == 1
           and demo.stock()[2]["available"] == 0)
    demo.store.harbor_cancel(harbor)
    record("Explicit cancellation frees checkout", demo.stock()[2]["available"] == 1)
    snapshot = create_snapshot(demo.store, demo.directory / "snapshots")
    record("Recovery-locked snapshot verified", verify_snapshot(demo.store, snapshot)["ok"])
    return log
