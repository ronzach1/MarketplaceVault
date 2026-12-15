import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from cryptography.exceptions import InvalidTag

from marketplace_vault.contract import ApiError, OrderRequest, ReservationLine
from marketplace_vault.crypto import inventory_context
from marketplace_vault.database import Database
from marketplace_vault.integrity import check_integrity
from marketplace_vault.inventory import Inventory, OrderConflict
from marketplace_vault.marketplace_stock import stock_rows

from conftest import ORDER_NUMBER, PRODUCT_A, PRODUCT_B


def counts(store):
    with store.db.transaction() as db:
        return stock_rows(db, store.clock())["products"]


def inspect_record(store, record_type, identifier):
    with store.db.transaction() as db:
        if record_type == "reservation":
            return dict(db.execute("SELECT * FROM reservations WHERE id=?", (identifier,)).fetchone())
        inventory = db.execute("SELECT id,state FROM inventory WHERE order_id=?", (identifier,)).fetchall()
        return {"inventory": [dict(row) for row in inventory]}


def line(product_id=PRODUCT_A, quantity=1):
    return ReservationLine(product_id=product_id, quantity=quantity)



def confirm(store, reservation_id, orchard_order_id=ORDER_NUMBER):
    return store.confirm(OrderRequest(reservation_id=reservation_id, orchard_order_id=orchard_order_id))



def test_multiple_products_and_stable_fulfillment(store):
    store.import_keys(PRODUCT_A, ["DUMMY-A-1", "DUMMY-A-2"])
    store.import_keys(PRODUCT_B, ["DUMMY-B-1", "DUMMY-B-2"])
    reservation = store.reserve([line(PRODUCT_A, 2), line(PRODUCT_B)])
    assert reservation["stock"] == [
        {"product_id": PRODUCT_A, "inventory_size": 0}, {"product_id": PRODUCT_B, "inventory_size": 1},
    ]
    order = confirm(store, reservation["reservation_id"])
    assert {item["value"] for item in order["stock"][0]["inventory"]} == {"DUMMY-A-1", "DUMMY-A-2"}
    assert len(order["stock"][1]["inventory"]) == 1
    assert store.get_order_inventory(order["order_id"]) == order["stock"]
    assert check_integrity(store)["ok"]



def test_insufficient_stock_and_unknown_products_are_atomic(store):
    store.import_keys(PRODUCT_A, ["DUMMY-A"])
    store.import_keys(PRODUCT_B, ["DUMMY-B"])
    with pytest.raises(ApiError) as err:
        store.reserve([line(), line(PRODUCT_B, 2)])
    assert err.value.status == 400
    assert err.value.body["stock"] == [
        {"product_id": PRODUCT_A, "inventory_size": 1}, {"product_id": PRODUCT_B, "inventory_size": 1},
    ]
    with pytest.raises(ApiError) as err:
        store.reserve([line(), line(999)])
    assert err.value.status == 404
    with store.db.transaction() as db:
        assert db.execute("SELECT count(*) FROM reservations").fetchone()[0] == 0
    assert [count["available"] for count in counts(store)] == [1, 1, 0]



@pytest.mark.parametrize("lines", [[], [line(), line()]])
def test_empty_or_duplicate_lines_are_rejected(store, lines):
    with pytest.raises(ApiError) as err:
        store.reserve(lines)
    assert err.value.status == 400
    assert err.value.body["stock"] == []



def test_competing_for_last_key_across_database_instances(store):
    store.import_keys(PRODUCT_A, ["DUMMY-LAST"])
    gate = Barrier(8)

    def reserve_one(_):
        worker_store = Inventory(Database(store.db.path), store.crypto, store.ttl, store.clock)
        gate.wait(timeout=5)
        try:
            return worker_store.reserve([line()])
        except ApiError as err:
            assert err.status == 400
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        attempts = list(pool.map(reserve_one, range(8)))
    winners = [reservation for reservation in attempts if reservation]
    assert len(winners) == 1
    assert confirm(store, winners[0]["reservation_id"])["stock"][0]["inventory"][0]["value"] == "DUMMY-LAST"



def test_concurrent_duplicate_order_and_conflicting_identifiers(store):
    store.import_keys(PRODUCT_A, ["DUMMY-A-1", "DUMMY-A-2"])
    first = store.reserve([line()])["reservation_id"]
    other = store.reserve([line()])["reservation_id"]
    gate = Barrier(8)

    def submit(_):
        gate.wait(timeout=5)
        try:
            return 200, confirm(store, first)["order_id"]
        except OrderConflict as conflict:
            return 409, conflict.order_id

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(submit, range(8)))
    assert [status for status, _ in results].count(200) == 1
    assert [status for status, _ in results].count(409) == 7
    assert len({order_id for _, order_id in results}) == 1
    for reservation_id, orchard_id in [(first, ORDER_NUMBER + 1), (other, ORDER_NUMBER)]:
        with pytest.raises(ApiError) as err:
            confirm(store, reservation_id, orchard_id)
        assert err.value.status == 400
        assert "order_id" not in err.value.body
    assert confirm(store, other, ORDER_NUMBER + 1)["order_id"] != results[0][1]
    assert check_integrity(store)["ok"]



def test_expiry_and_renewal_with_stable_reservation_id(store, clock):
    store.import_keys(PRODUCT_A, ["DUMMY-A"])
    rid = store.reserve([line()])["reservation_id"]
    initial = inspect_record(store, "reservation", rid)["expires_at"]
    clock.advance(30)
    assert store.renew(rid)["reservation_id"] == rid
    assert inspect_record(store, "reservation", rid)["expires_at"] == initial
    clock.advance(30)
    with pytest.raises(ApiError) as err:
        confirm(store, rid)
    assert err.value.status == 410
    assert counts(store)[0]["available"] == 1
    assert store.renew(rid)["reservation_id"] == rid
    assert inspect_record(store, "reservation", rid)["expires_at"] == clock() + 60
    assert confirm(store, rid)["stock"][0]["inventory"][0]["value"] == "DUMMY-A"



def test_failed_renewal_reacquires_nothing(store, clock):
    store.import_keys(PRODUCT_A, ["DUMMY-A"])
    store.import_keys(PRODUCT_B, ["DUMMY-B"])
    rid = store.reserve([line(), line(PRODUCT_B)])["reservation_id"]
    clock.advance(60)
    other = store.reserve([line(PRODUCT_B)])["reservation_id"]
    with pytest.raises(ApiError) as err:
        store.renew(rid)
    assert err.value.status == 400
    assert counts(store)[0]["available"] == 1
    assert inspect_record(store, "reservation", rid)["state"] == "expired"
    store.release(other)
    assert store.renew(rid)["reservation_id"] == rid



def test_cancellation_and_confirmed_reservation_release(store):
    store.import_keys(PRODUCT_A, ["DUMMY-ONE"])
    rid = store.reserve([line()])["reservation_id"]
    store.release(rid)
    store.release(rid)
    for action, status in ((store.renew, 400), (lambda rid: confirm(store, rid), 404)):
        with pytest.raises(ApiError) as err:
            action(rid)
        assert err.value.status == status

    confirmed = store.reserve([line()])["reservation_id"]
    order = confirm(store, confirmed)
    for action in (store.release, store.renew):
        with pytest.raises(ApiError) as err:
            action(confirmed)
        assert err.value.status == 400
    assert store.get_order_inventory(order["order_id"]) == order["stock"]
    assert counts(store)[0]["sold"] == 1



def test_return_is_atomic_owned_and_permanently_quarantined(store):
    store.import_keys(PRODUCT_A, ["DUMMY-ONE", "DUMMY-TWO"])
    first = confirm(store, store.reserve([line()])["reservation_id"])
    second = confirm(store, store.reserve([line()])["reservation_id"], ORDER_NUMBER + 1)
    first_id = first["stock"][0]["inventory"][0]["id"]
    second_id = second["stock"][0]["inventory"][0]["id"]
    with pytest.raises(ApiError) as err:
        store.return_items(first["order_id"], [first_id, second_id])
    assert err.value.status == 404
    after_failed_return = store.get_order_inventory(first["order_id"])[0]
    assert after_failed_return["inventory"] == first["stock"][0]["inventory"]
    assert after_failed_return["inventory_size"] == 0
    store.return_items(first["order_id"], [first_id])
    stored = inspect_record(store, "order", first["order_id"])
    store.return_items(first["order_id"], [first_id])
    assert inspect_record(store, "order", first["order_id"]) == stored
    assert stored["inventory"][0]["state"] == "quarantined"
    assert store.get_order_inventory(first["order_id"])[0]["inventory"] == []
    assert store.get_order_inventory(second["order_id"]) == second["stock"]
    assert counts(store)[0]["quarantined"] == 1
    with pytest.raises(ApiError) as err:
        store.reserve([line()])
    assert err.value.status == 400
    assert check_integrity(store)["ok"]



def test_duplicate_imports_cross_product_and_after_quarantine(store):
    assert store.import_keys(PRODUCT_A, ["DUMMY-DUPLICATE", "dummy-duplicate"]) == (1, 1)
    assert store.import_keys(PRODUCT_B, ["DUMMY-DUPLICATE"]) == (0, 1)
    order = confirm(store, store.reserve([line()])["reservation_id"])
    item_id = order["stock"][0]["inventory"][0]["id"]
    store.return_items(order["order_id"], [item_id])
    assert store.import_keys(PRODUCT_A, ["DUMMY-DUPLICATE"]) == (0, 1)
    assert store.import_keys(PRODUCT_A, ["DUMMY-NEW"]) == (1, 0)



def test_concurrent_duplicate_imports(store):
    gate = Barrier(2)

    def attempt(product):
        gate.wait(timeout=5)
        return store.import_keys(product, ["DUMMY-SAME"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, [PRODUCT_A, PRODUCT_B])) == [(0, 1), (1, 0)]



def test_reservation_rollback_on_second_product_failure(store):
    store.import_keys(PRODUCT_A, ["DUMMY-A"])
    store.import_keys(PRODUCT_B, ["DUMMY-B"])
    with store.db.transaction(write=True) as db:
        db.execute("""
            CREATE TRIGGER injected_failure BEFORE UPDATE ON inventory
            WHEN NEW.product_id = 2 AND NEW.state = 'reserved'
            BEGIN SELECT RAISE(ABORT, 'injected'); END
        """)
    with pytest.raises(sqlite3.IntegrityError):
        store.reserve([line(), line(PRODUCT_B)])
    with store.db.transaction(write=True) as db:
        assert db.execute("SELECT count(*) FROM reservation_lines").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM reservations").fetchone()[0] == 0
        db.execute("DROP TRIGGER injected_failure")
    assert [row["available"] for row in counts(store)] == [1, 1, 0]
    assert store.reserve([line(), line(PRODUCT_B)])["reservation_id"]



def test_order_rollback_on_decryption_failure(store, monkeypatch):
    store.import_keys(PRODUCT_A, ["DUMMY-RECOVERABLE"])
    rid = store.reserve([line()])["reservation_id"]

    def fail(*_args):
        raise InvalidTag()

    with monkeypatch.context() as patch:
        patch.setattr(store.crypto, "decrypt", fail)
        with pytest.raises(InvalidTag):
            confirm(store, rid)
    assert inspect_record(store, "reservation", rid)["state"] == "active"
    with store.db.transaction() as db:
        assert db.execute("SELECT count(*) FROM orders").fetchone()[0] == 0
    assert confirm(store, rid)["stock"][0]["inventory"][0]["value"] == "DUMMY-RECOVERABLE"



def test_aad_and_integrity_detect_ciphertext_swaps(store):
    store.import_keys(PRODUCT_A, ["DUMMY-A", "DUMMY-B"])
    with store.db.transaction(write=True) as db:
        a, b = db.execute("SELECT id, ciphertext FROM inventory ORDER BY id").fetchall()
        db.execute("UPDATE inventory SET ciphertext = ? WHERE id = ?", (b[1], a[0]))
    with pytest.raises(InvalidTag):
        store.crypto.decrypt(b[1], inventory_context(a[0], 1))
    assert check_integrity(store)["invalid_encrypted_payloads"] == 1
