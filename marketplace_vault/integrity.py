from cryptography.exceptions import InvalidTag

from .crypto import inventory_context
from .inventory import Inventory
from .shared_inventory import harbor_listing_snapshot, harbor_request_snapshot


def marketplace_bindings_ok(db) -> bool:
    invalid = db.execute(
        """SELECT 1 FROM reservations r
           LEFT JOIN harbor_reservations k ON k.reservation_id = r.id
           LEFT JOIN orders o ON o.reservation_id = r.id
           WHERE (r.marketplace = 'harbor') <> (k.reservation_id IS NOT NULL)
              OR (o.id IS NOT NULL AND (r.marketplace = 'harbor') <> (o.orchard_order_id IS NULL))
              OR (r.marketplace = 'harbor' AND r.state = 'expired')
           UNION ALL
           SELECT 1 FROM reservation_lines l JOIN reservations r ON r.id = l.reservation_id
           WHERE r.marketplace = 'orchard'
             AND NOT EXISTS (SELECT 1 FROM orchard_products g WHERE g.product_id = l.product_id)
           LIMIT 1"""
    ).fetchone()
    if invalid:
        return False
    try:
        for row in db.execute("SELECT * FROM harbor_reservations"):
            harbor_listing_snapshot(db, row["reservation_id"], row["request_digest"], dict(row).get("request_offers"))
        for row in db.execute("SELECT * FROM harbor_terminal_requests"):
            payload = dict(row).get("request_offers")
            if payload is not None:
                original = harbor_request_snapshot(payload, row["request_digest"])
                if any(accepted for _, accepted in original.values()):
                    return False
    except RuntimeError:
        return False
    return True


def check_integrity(vault: Inventory) -> dict:
    with vault.db.transaction() as db:
        structure_ok = [row[0] for row in db.execute("PRAGMA integrity_check")] == ["ok"]
        foreign_keys_ok = db.execute("PRAGMA foreign_key_check").fetchone() is None
        reservations_ok = db.execute(
            """SELECT 1 FROM reservations r
               WHERE NOT EXISTS (SELECT 1 FROM reservation_lines l WHERE l.reservation_id = r.id)
                  OR (r.state = 'confirmed') <>
                     (EXISTS (SELECT 1 FROM orders o WHERE o.reservation_id = r.id))
               UNION ALL
               SELECT 1 FROM inventory i JOIN reservations r ON r.id = i.reservation_id
               WHERE i.state = 'reserved' AND r.state <> 'active'
               UNION ALL
               SELECT 1 FROM reservation_lines l JOIN reservations r ON r.id = l.reservation_id
               WHERE r.state = 'active' AND l.quantity <> (
                   SELECT count(*) FROM inventory i WHERE i.state = 'reserved'
                       AND i.reservation_id = r.id AND i.product_id = l.product_id)
               UNION ALL
               SELECT 1 FROM inventory i JOIN orders o ON o.id = i.order_id
               WHERE NOT EXISTS (SELECT 1 FROM reservation_lines l
                                 WHERE l.reservation_id = o.reservation_id AND l.product_id = i.product_id)
               UNION ALL
               SELECT 1 FROM orders o JOIN reservation_lines l ON l.reservation_id = o.reservation_id
               WHERE l.quantity <> (SELECT count(*) FROM inventory i
                                    WHERE i.order_id = o.id AND i.product_id = l.product_id)
               LIMIT 1"""
        ).fetchone() is None
        reservations_ok = reservations_ok and marketplace_bindings_ok(db)
        invalid_payloads = 0
        items = "SELECT id, product_id, ciphertext, fingerprint FROM inventory"
        for row in db.execute(items):
            item_id, product_id, ciphertext, fingerprint = row
            try:
                value = vault.crypto.decrypt(ciphertext, inventory_context(item_id, product_id))
                invalid_payloads += vault.crypto.fingerprint(value) != fingerprint
            except (ValueError, InvalidTag):
                invalid_payloads += 1
    return {
        "ok": structure_ok and foreign_keys_ok and reservations_ok and invalid_payloads == 0,
        "sqlite": structure_ok, "foreign_keys": foreign_keys_ok,
        "reservation_order_counts": reservations_ok, "invalid_encrypted_payloads": invalid_payloads,
    }
