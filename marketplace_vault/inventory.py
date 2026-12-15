import sqlite3
import time
from typing import Callable
from uuid import uuid4

from .contract import ApiError, OrderRequest, ReservationLine, SQL_INTEGER_MAX
from .crypto import VaultCrypto, inventory_context
from .database import Database, read_operational_state


def new_id() -> str:
    return str(uuid4())


def valid_key(value: str) -> bool:
    return isinstance(value, str) and 1 <= len(value) <= 512 and value.isprintable() and value == value.strip()


def expirable_reservation(db: sqlite3.Connection) -> str:
    """SQL predicate for alias r, using the current time as its parameter."""
    return "r.state = 'active' AND r.expires_at <= ? AND r.marketplace = 'orchard'"


def is_harbor_reservation(db: sqlite3.Connection, reservation_id: str) -> bool:
    return db.execute(
        "SELECT 1 FROM reservations WHERE id = ? AND marketplace = 'harbor'", (reservation_id,),
    ).fetchone() is not None


class Inventory:
    def __init__(self, database: Database, crypto: VaultCrypto, reservation_ttl: int,
                 clock: Callable[[], float] = time.time):
        self.db = database
        self.crypto = crypto
        self.ttl = reservation_ttl
        self.clock = clock

    def import_keys(self, product_id: int, values: list[str]) -> tuple[int, int]:
        if type(product_id) is not int or not 1 <= product_id <= SQL_INTEGER_MAX or not values:
            raise ValueError("Expected a positive product ID and one or more keys")
        with self.db.transaction(write=True) as db:
            self._require_unlocked(db)
            product_id = self._orchard_products(db, [product_id], require_enabled=False)[product_id]
            return self._import_values(db, product_id, values)

    def _import_values(self, db: sqlite3.Connection, product_id: int, values: list[str]) -> tuple[int, int]:
        if not values or not all(valid_key(value) for value in values):
            raise ValueError("Keys must be printable and have no surrounding whitespace")
        rows = [self._prepare_import(product_id, value, self.crypto.fingerprint(value)) for value in values]
        imported = self._insert_imports(db, rows)
        return imported, len(rows) - imported

    def _prepare_import(self, product_id: int, value: str, fingerprint: bytes) -> tuple[str, int, bytes, bytes]:
        item_id = new_id()
        return item_id, product_id, fingerprint, self.crypto.encrypt(value, inventory_context(item_id, product_id))

    @staticmethod
    def _insert_imports(db: sqlite3.Connection, rows: list[tuple[str, int, bytes, bytes]]) -> int:
        return db.executemany(
            """INSERT INTO inventory (id, product_id, fingerprint, ciphertext, state)
               VALUES (?, ?, ?, ?, 'available') ON CONFLICT(fingerprint) DO NOTHING""",
            rows,
        ).rowcount

    def reserve(self, lines: list[ReservationLine]) -> dict:
        quantities = {line.product_id: line.quantity for line in lines}
        if not quantities or len(quantities) != len(lines):
            raise ApiError(400, "invalid_request", "Expected distinct products in a nonempty reservation", stock=[])
        with self.db.transaction(write=True) as db:
            state = self._require_unlocked(db)
            if state["maintenance"]:
                raise ApiError(503, "maintenance", "New reservations are temporarily paused")
            now = self.clock()
            self._expire(db, now)
            product_ids = self._orchard_products(db, quantities)
            quantities = {product_ids[external_id]: quantity for external_id, quantity in quantities.items()}
            stock = self._stock(db, quantities, now)
            if self._insufficient(quantities, stock):
                raise ApiError(400, "insufficient_stock", "Insufficient stock for the reservation",
                               stock=self._orchard_stock(db, stock))
            reservation_id = new_id()
            db.execute("INSERT INTO reservations (id, state, created_at, expires_at) VALUES (?, 'active', ?, ?)",
                       (reservation_id, now, now + self.ttl))
            db.executemany("INSERT INTO reservation_lines VALUES (?, ?, ?)",
                           ((reservation_id, product, qty) for product, qty in quantities.items()))
            self._allocate(db, reservation_id, quantities)
            return {"reservation_id": reservation_id, "stock": self._orchard_stock(db, self._stock(db, quantities, now))}

    def renew(self, reservation_id: str) -> dict:
        with self.db.transaction(write=True) as db:
            self._require_unlocked(db)
            now = self.clock()
            self._expire(db, now)
            state = self._reservation_state(db, reservation_id)
            if state in {"cancelled", "confirmed"}:
                raise ApiError(400, "reservation_closed", "Reservation cannot be renewed")
            quantities = self._lines(db, reservation_id)
            if state == "expired":
                if read_operational_state(db)["maintenance"]:
                    raise ApiError(503, "maintenance", "New reservations are temporarily paused")
                for product_id in quantities:
                    if not db.execute("SELECT 1 FROM orchard_products WHERE product_id = ? AND enabled = 1",
                                      (product_id,)).fetchone():
                        raise ApiError(404, "product_not_found", "A requested product does not exist")
                if self._insufficient(quantities, self._stock(db, quantities, now)):
                    raise ApiError(400, "insufficient_stock", "Insufficient stock to renew")
                self._allocate(db, reservation_id, quantities)
                db.execute("UPDATE reservations SET state = 'active', expires_at = ? WHERE id = ?",
                           (now + self.ttl, reservation_id))
            return {"reservation_id": reservation_id, "stock": self._orchard_stock(db, self._stock(db, quantities, now))}

    def release(self, reservation_id: str) -> None:
        with self.db.transaction(write=True) as db:
            self._require_unlocked(db)
            self._expire(db, self.clock())
            state = self._reservation_state(db, reservation_id)
            if state == "confirmed":
                raise ApiError(400, "reservation_confirmed", "Confirmed reservation cannot be released")
            db.execute(
                "UPDATE inventory SET state = 'available', reservation_id = NULL WHERE reservation_id = ?",
                (reservation_id,),
            )
            db.execute("UPDATE reservations SET state = 'cancelled' WHERE id = ?", (reservation_id,))

    def confirm(self, request: OrderRequest) -> dict:
        with self.db.transaction(write=True) as db:
            self._require_unlocked(db)
            self._require_orchard_reservation(db, request.reservation_id)
            by_reservation = db.execute(
                "SELECT id, orchard_order_id FROM orders WHERE reservation_id = ? AND orchard_order_id IS NOT NULL",
                (request.reservation_id,),
            ).fetchone()
            if by_reservation and by_reservation["orchard_order_id"] == request.orchard_order_id:
                raise OrderConflict(by_reservation["id"])
            if by_reservation or db.execute(
                "SELECT 1 FROM orders WHERE orchard_order_id = ?", (request.orchard_order_id,)
            ).fetchone():
                raise ApiError(400, "order_identifier_conflict", "The order identifiers refer to different transactions")

            now = self.clock()
            self._expire(db, now)
            state = self._reservation_state(db, request.reservation_id)
            if state == "expired":
                raise ApiError(410, "reservation_expired", "Reservation has expired")
            if state != "active":
                raise ApiError(404, "reservation_not_found", "Reservation is unavailable")

            order_id = new_id()
            db.execute("INSERT INTO orders VALUES (?, ?, ?, ?)",
                       (order_id, request.orchard_order_id, request.reservation_id, now))
            sold = db.execute(
                """UPDATE inventory SET state = 'sold', reservation_id = NULL, order_id = ?
                   WHERE state = 'reserved' AND reservation_id = ?""",
                (order_id, request.reservation_id),
            ).rowcount
            if sold != sum(self._lines(db, request.reservation_id).values()):
                raise RuntimeError("Reservation allocation is inconsistent")
            db.execute("UPDATE reservations SET state = 'confirmed' WHERE id = ?", (request.reservation_id,))
            # Build and decrypt before committing so damaged rows cannot confirm an incomplete order.
            stock = self._order_inventory(db, order_id, request.reservation_id, now)
            return {"order_id": order_id, "stock": self._orchard_stock(db, stock)}

    def get_order_inventory(self, order_id: str) -> list[dict]:
        with self.db.transaction() as db:
            self._require_unlocked(db)
            reservation_id = self._order_reservation(db, order_id)
            return self._orchard_stock(db, self._order_inventory(db, order_id, reservation_id, self.clock()))

    def return_items(self, order_id: str, item_ids: list[str]) -> None:
        with self.db.transaction(write=True) as db:
            self._require_unlocked(db)
            if not db.execute("SELECT 1 FROM orders WHERE id = ?", (order_id,)).fetchone():
                raise ApiError(404, "order_not_found", "Order does not exist")
            now = self.clock()
            for item_id in item_ids:
                result = db.execute(
                    """UPDATE inventory SET state = 'quarantined',
                       quarantined_at = coalesce(quarantined_at, ?)
                       WHERE order_id = ? AND id = ? AND state IN ('sold', 'quarantined')""",
                    (now, order_id, item_id),
                )
                if result.rowcount != 1:
                    raise ApiError(404, "inventory_not_found", "An inventory item does not belong to this order")

    @staticmethod
    def _require_unlocked(db: sqlite3.Connection) -> sqlite3.Row:
        state = read_operational_state(db)
        if state["recovery_locked"]:
            raise ApiError(503, "recovery_locked", "Inventory is held for reconciliation")
        return state

    @staticmethod
    def _expire(db: sqlite3.Connection, now: float) -> None:
        expirable = expirable_reservation(db)
        db.execute(
            f"""UPDATE inventory SET state = 'available', reservation_id = NULL
                WHERE state = 'reserved' AND reservation_id IN
                    (SELECT r.id FROM reservations r WHERE {expirable})""",
            (now,),
        )
        db.execute(f"UPDATE reservations AS r SET state = 'expired' WHERE {expirable}", (now,))

    @staticmethod
    def _require_orchard_reservation(db: sqlite3.Connection, reservation_id: str) -> None:
        if is_harbor_reservation(db, reservation_id):
            raise ApiError(404, "reservation_not_found", "Reservation does not exist")

    @classmethod
    def _reservation_state(cls, db: sqlite3.Connection, reservation_id: str) -> str:
        cls._require_orchard_reservation(db, reservation_id)
        row = db.execute("SELECT state FROM reservations WHERE id = ?", (reservation_id,)).fetchone()
        if row is None:
            raise ApiError(404, "reservation_not_found", "Reservation does not exist")
        return row["state"]

    @staticmethod
    def _order_reservation(db: sqlite3.Connection, order_id: str) -> str:
        row = db.execute(
            "SELECT reservation_id FROM orders WHERE id = ? AND orchard_order_id IS NOT NULL", (order_id,),
        ).fetchone()
        if row is None:
            raise ApiError(404, "order_not_found", "Order does not exist")
        return row["reservation_id"]

    @staticmethod
    def _lines(db: sqlite3.Connection, reservation_id: str) -> dict[int, int]:
        return dict(db.execute(
            "SELECT product_id, quantity FROM reservation_lines WHERE reservation_id = ? ORDER BY product_id",
            (reservation_id,),
        ).fetchall())

    @staticmethod
    def _orchard_products(db, external_ids, *, require_enabled=True):
        products = {}
        for external_id in external_ids:
            row = db.execute(
                "SELECT product_id FROM orchard_products WHERE external_product_id = ? AND (enabled = 1 OR ?)",
                (external_id, not require_enabled),
            ).fetchone()
            if row is None:
                raise ApiError(404, "product_not_found", "A requested product does not exist")
            products[external_id] = row[0]
        return products

    @staticmethod
    def _orchard_stock(db, stock):
        for line in stock:
            row = db.execute("SELECT external_product_id, enabled FROM orchard_products WHERE product_id = ?",
                             (line["product_id"],)).fetchone()
            if row is None:
                raise RuntimeError("Missing marketplace product mapping")
            line["product_id"] = row[0]
            if not row[1]:
                line["inventory_size"] = 0
        return stock

    @staticmethod
    def _insufficient(quantities: dict[int, int], stock: list[dict]) -> bool:
        return any(item["inventory_size"] < quantities[item["product_id"]] for item in stock)

    @staticmethod
    def _stock(db: sqlite3.Connection, products: dict[int, int], now: float) -> list[dict]:
        expirable = expirable_reservation(db)
        return [
            {"product_id": product_id, "inventory_size": db.execute(
                f"""SELECT (SELECT count(*) FROM inventory WHERE state = 'available' AND product_id = ?)
                     + (SELECT count(*) FROM reservations AS r JOIN inventory AS i ON i.reservation_id = r.id
                        WHERE {expirable}
                          AND i.state = 'reserved' AND i.product_id = ?)""",
                (product_id, now, product_id),
            ).fetchone()[0]}
            for product_id in products
        ]

    @staticmethod
    def _allocate(db: sqlite3.Connection, reservation_id: str, quantities: dict[int, int]) -> None:
        for product_id, quantity in quantities.items():
            result = db.execute(
                """UPDATE inventory SET state = 'reserved', reservation_id = ?
                   WHERE id IN (SELECT id FROM inventory WHERE product_id = ? AND state = 'available'
                                ORDER BY id LIMIT ?)""",
                (reservation_id, product_id, quantity),
            )
            if result.rowcount != quantity:
                raise RuntimeError("Reservation allocation is inconsistent")

    def _order_inventory(self, db: sqlite3.Connection, order_id: str,
                         reservation_id: str, now: float) -> list[dict]:
        quantities = self._lines(db, reservation_id)
        stock = self._stock(db, quantities, now)
        items = {line["product_id"]: [] for line in stock}
        for row in db.execute(
            """SELECT id, product_id, ciphertext FROM inventory
               WHERE order_id = ? AND state = 'sold' ORDER BY product_id, id""",
            (order_id,),
        ):
            item_id, product_id, ciphertext = row
            items[product_id].append({
                "id": item_id,
                "value": self.crypto.decrypt(ciphertext, inventory_context(item_id, product_id)),
                "kind": "text",
            })
        for line in stock:
            line["inventory"] = items[line["product_id"]]
        return stock


class OrderConflict(Exception):
    def __init__(self, order_id: str):
        self.order_id = order_id
