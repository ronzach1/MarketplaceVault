"""Shared allocation for the isolated marketplace schema."""
import hashlib
import json
from uuid import UUID

from .contract import ApiError, SQL_INTEGER_MAX
from .inventory import Inventory, new_id

# Synthetic time window. An overdue checkout stays held until explicitly cancelled.
HARBOR_HOLD_SECONDS = 120


def _external_id(value):
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise ApiError(400, "invalid_request", "Invalid Harbor reservation ID") from None


def _request(offers):
    if not offers or len(offers) > 1000:
        raise ApiError(400, "invalid_request", "Expected one or more offers")
    lines = {}
    for listing, quantity in offers:
        if (not isinstance(listing, str) or not 1 <= len(listing) <= 128
                or listing in lines or type(quantity) is not int or not 1 <= quantity <= SQL_INTEGER_MAX):
            raise ApiError(400, "invalid_request", "Invalid Harbor offer")
        lines[listing] = quantity
    return lines, _request_digest(lines.items())


def _request_digest(offers):
    return hashlib.sha256(json.dumps(sorted(offers), separators=(",", ":")).encode()).digest()


def _encode_decisions(lines, decisions):
    return json.dumps([(listing, lines[listing], decisions[listing]) for listing in sorted(lines)],
                      separators=(",", ":"))


def harbor_request_snapshot(payload, digest):
    """Validate the stored original quantities and recover the per-listing decisions."""
    try:
        records = json.loads(payload)
        if not isinstance(records, list) or any(
            not isinstance(line, list) or len(line) != 3 or type(line[2]) is not bool for line in records
        ):
            raise ValueError("Invalid decision rows")
        _, stored_digest = _request([(listing, quantity) for listing, quantity, _ in records])
    except (ApiError, ValueError, RecursionError):
        raise RuntimeError("Invalid Harbor request snapshot") from None
    if stored_digest != digest:
        raise RuntimeError("Harbor request snapshot does not match its digest")
    return {listing: (quantity, accepted) for listing, quantity, accepted in records}


def harbor_listing_snapshot(db, reservation_id, digest, request_offers):
    rows = db.execute(
        """SELECT r.product_id, k.listing_id, r.quantity FROM reservation_lines r
           LEFT JOIN harbor_reservation_lines k USING (reservation_id, product_id)
           WHERE r.reservation_id = ?""",
        (reservation_id,),
    ).fetchall()
    if not rows or any(listing is None for _, listing, _ in rows):
        raise RuntimeError("Incomplete Harbor reservation mapping")
    allocated = {listing: quantity for _, listing, quantity in rows}
    original = harbor_request_snapshot(request_offers, digest)
    accepted = {listing: quantity for listing, (quantity, success) in original.items() if success}
    if allocated != accepted:
        raise RuntimeError("Harbor reservation allocation does not match accepted listings")
    decisions = {listing: success for listing, (_, success) in original.items()}
    return {product: listing for product, listing, _ in rows}, decisions


class SharedInventory(Inventory):
    """Same database transaction and allocation primitive for both marketplaces."""

    def import_harbor_keys(self, external_product_id: str, values: list[str]) -> tuple[int, int]:
        """Import keys for a mapped Harbor product, including a disabled listing."""
        with self.db.transaction(write=True) as db:
            self._require_unlocked(db)
            row = db.execute("SELECT product_id FROM harbor_products WHERE external_product_id = ?",
                             (external_product_id,)).fetchone()
            if row is None:
                raise ApiError(404, "product_not_found", "A requested product does not exist")
            return self._import_values(db, row[0], values)

    def harbor_reserve(self, external_id, offers) -> dict[str, bool]:
        external_id = _external_id(external_id)
        lines, digest = _request(offers)
        with self.db.transaction(write=True) as db:
            state = self._require_unlocked(db)
            now = self.clock()
            terminal = db.execute(
                "SELECT * FROM harbor_terminal_requests WHERE external_id = ?", (external_id,),
            ).fetchone()
            existing = db.execute(
                """SELECT k.*, r.state, r.expires_at
                   FROM harbor_reservations k JOIN reservations r ON r.id = k.reservation_id
                   WHERE k.external_id = ?""",
                (external_id,),
            ).fetchone()
            prior = existing or terminal
            if prior and prior["request_digest"] is not None and prior["request_digest"] != digest:
                raise ApiError(400, "reservation_conflict", "Reservation payload changed")
            if terminal:
                declined = dict.fromkeys(lines, False)
                payload = dict(terminal).get("request_offers")
                if payload is not None:
                    snapshot = harbor_request_snapshot(payload, terminal["request_digest"])
                    if any(success for _, success in snapshot.values()):
                        raise RuntimeError("Invalid Harbor terminal decisions")
                if prior["request_digest"] is None:
                    # Cancel arrived before reserve. Record the first request without creating a hold.
                    db.execute(
                        """UPDATE harbor_terminal_requests SET request_digest = ?, request_offers = ?
                           WHERE external_id = ?""",
                        (digest, _encode_decisions(lines, declined), external_id),
                    )
                return declined
            if existing:
                if existing["state"] == "confirmed" or (existing["state"] == "active" and existing["expires_at"] > now):
                    _, decisions = harbor_listing_snapshot(
                        db, existing["reservation_id"], digest, dict(existing).get("request_offers"),
                    )
                    return decisions
                return dict.fromkeys(lines, False)
            if state["maintenance"]:
                raise ApiError(503, "maintenance", "New reservations are temporarily paused")

            self._expire(db, now)
            mapped = {}
            for listing in lines:
                row = db.execute(
                    "SELECT product_id FROM harbor_products WHERE listing_id = ? AND enabled = 1", (listing,),
                ).fetchone()
                if row is not None:
                    mapped[listing] = row[0]
            wanted = {product: lines[listing] for listing, product in mapped.items()}
            available = {row["product_id"]: row["inventory_size"] for row in self._stock(db, wanted, now)}
            accepted = {
                listing: product for listing, product in mapped.items()
                if available[product] >= lines[listing]
            }
            decisions = {listing: listing in accepted for listing in lines}
            payload = _encode_decisions(lines, decisions)
            if not accepted:
                db.execute(
                    """INSERT INTO harbor_terminal_requests (external_id, reason, request_digest, request_offers)
                       VALUES (?, 'declined', ?, ?)""",
                    (external_id, digest, payload),
                )
                return decisions

            quantities = {product: lines[listing] for listing, product in accepted.items()}
            rid = new_id()
            db.execute(
                """INSERT INTO reservations (id, state, created_at, expires_at, marketplace)
                   VALUES (?, 'active', ?, ?, 'harbor')""",
                (rid, now, now + HARBOR_HOLD_SECONDS),
            )
            db.executemany("INSERT INTO reservation_lines VALUES (?, ?, ?)",
                           ((rid, product, qty) for product, qty in quantities.items()))
            db.execute(
                """INSERT INTO harbor_reservations (external_id, reservation_id, request_digest, request_offers)
                   VALUES (?, ?, ?, ?)""",
                (external_id, rid, digest, payload),
            )
            db.executemany("INSERT INTO harbor_reservation_lines VALUES (?, ?, ?)",
                           ((rid, product, listing) for listing, product in accepted.items()))
            self._allocate(db, rid, quantities)
            return decisions

    def harbor_provision(self, external_id):
        external_id = _external_id(external_id)
        with self.db.transaction(write=True) as db:
            self._require_unlocked(db)
            now = self.clock()
            if db.execute("SELECT 1 FROM harbor_terminal_requests WHERE external_id=?", (external_id,)).fetchone():
                return None
            row = db.execute(
                """SELECT k.*, r.state, r.expires_at
                   FROM harbor_reservations k JOIN reservations r ON r.id = k.reservation_id
                   WHERE k.external_id = ?""",
                (external_id,),
            ).fetchone()
            if row is None or row["state"] not in ("active", "confirmed"):
                return None
            rid, state = row["reservation_id"], row["state"]
            if state == "active" and row["expires_at"] <= now:
                return None
            quantities = self._lines(db, rid)
            listings, _ = harbor_listing_snapshot(db, rid, row["request_digest"], dict(row).get("request_offers"))
            if state == "active":
                oid = new_id()
                db.execute("INSERT INTO orders VALUES (?, NULL, ?, ?)", (oid, rid, now))
                result = db.execute("UPDATE inventory SET state='sold',reservation_id=NULL,order_id=? WHERE state='reserved' AND reservation_id=?", (oid, rid))
                if result.rowcount != sum(quantities.values()):
                    raise RuntimeError("Incomplete allocation")
                db.execute("UPDATE reservations SET state='confirmed' WHERE id=?", (rid,))
            else:
                oid = db.execute("SELECT id FROM orders WHERE reservation_id=? AND orchard_order_id IS NULL", (rid,)).fetchone()[0]
                if db.execute("SELECT 1 FROM inventory WHERE order_id=? AND state='quarantined'", (oid,)).fetchone():
                    return None
            # Decrypt the complete committed batch, or roll back on any inconsistency.
            # On retries, use immutable original allocation and listing snapshot.
            stock = self._order_inventory(db, oid, rid, now)
            if any(len(line["inventory"]) != quantities[line["product_id"]] for line in stock):
                raise RuntimeError("Incomplete delivery batch")
            return [
                {"listing_id": listings[line["product_id"]], "order_id": oid, "items": line["inventory"]}
                for line in stock
            ]

    def harbor_cancel(self, external_id):
        external_id = _external_id(external_id)
        with self.db.transaction(write=True) as db:
            self._require_unlocked(db)
            row = db.execute("SELECT r.id,r.state,k.request_digest FROM harbor_reservations k JOIN reservations r ON r.id=k.reservation_id WHERE k.external_id=?", (external_id,)).fetchone()
            if row and row[1] == "active":
                db.execute("UPDATE inventory SET state='available',reservation_id=NULL WHERE state='reserved' AND reservation_id=?", (row[0],))
                db.execute("UPDATE reservations SET state='cancelled' WHERE id=?", (row[0],))
            # A cancellation after provisioning records a terminal outcome, but the
            # delivered batch remains sold. No reuse, even if Harbor refunds it.
            db.execute(
                """INSERT INTO harbor_terminal_requests (external_id, reason, request_digest)
                   VALUES (?, 'cancelled', ?) ON CONFLICT(external_id) DO NOTHING""",
                (external_id, row[2] if row else None),
            )
