import socket
import sqlite3
from uuid import uuid4

import pytest

from marketplace_vault.config import ConfigurationError
from marketplace_vault.contract import ApiError
from marketplace_vault.database import Database
from marketplace_vault.demo import Demo, run_scenario
from marketplace_vault.integrity import check_integrity
from marketplace_vault.recovery import create_snapshot, verify_snapshot
from marketplace_vault.shared_inventory import HARBOR_HOLD_SECONDS, SharedInventory


def test_scenario_runs_with_network_disabled(tmp_path, monkeypatch):
    def deny_network(*args, **kwargs):
        pytest.fail("The local scenario attempted a network operation")

    monkeypatch.setattr(socket, "socket", deny_network)
    monkeypatch.setattr(socket, "getaddrinfo", deny_network)
    assert set(run_scenario(tmp_path / "scenario").values()) == {"passed"}


def test_csv_is_atomic_and_deduplicates_across_products(demo, tmp_path):
    path = tmp_path / "input.csv"
    path.write_text("product_id,key\n1,DEMO-UNIQUE\n2,UNSAFE\n", encoding="utf-8")
    with pytest.raises(ValueError, match="synthetic keys"):
        demo.import_csv(path)
    assert all(row["available"] == 0 for row in demo.stock())
    path.write_text('product_id,key\n1,"DEMO-LINE\nBREAK"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="synthetic keys"):
        demo.import_csv(path)
    path.write_text("product_id,key\n1,DEMO-UNIQUE\n2,DEMO-UNIQUE\n", encoding="utf-8")
    assert demo.import_csv(path) == {"imported": 1, "duplicates": 1}


def test_partial_checkout_and_replay_after_restock_and_restart(demo):
    store = demo.store
    store.import_keys(101, ["DEMO-FIRST"])
    checkout = str(uuid4())
    lines = [("aurora", 1), ("field-notes", 1)]
    decision = {"aurora": True, "field-notes": False}
    assert store.harbor_reserve(checkout, lines) == decision
    store.import_keys(102, ["DEMO-SECOND"])
    restarted = Demo(demo.directory, demo.clock)
    assert restarted.open_checkout() == ("Harbor", checkout)
    assert restarted.store.harbor_reserve(checkout, lines[::-1]) == decision
    with pytest.raises(ApiError, check=lambda error: error.body["code"] == "reservation_conflict"):
        restarted.store.harbor_reserve(checkout, [("aurora", 2)])
    result = restarted.store.harbor_provision(checkout)
    assert len(result) == 1 and result[0]["items"][0]["value"] == "DEMO-FIRST"
    assert store.harbor_provision(checkout) == result
    restarted.store.return_items(result[0]["order_id"], [result[0]["items"][0]["id"]])
    assert store.harbor_provision(checkout) is None
    assert store.import_keys(101, ["DEMO-FIRST"]) == (0, 1)
    assert check_integrity(store)["ok"]


def test_cancel_before_reserve_is_terminal(store):
    checkout = str(uuid4())
    store.import_keys(101, ["DEMO-FIRST"])
    store.harbor_cancel(checkout)
    assert store.harbor_reserve(checkout, [("aurora", 1)]) == {"aurora": False}
    with pytest.raises(ApiError, check=lambda error: error.body["code"] == "reservation_conflict"):
        store.harbor_reserve(checkout, [("aurora", 2)])
    assert store.harbor_provision(checkout) is None


def test_overdue_harbor_checkout_stays_reserved_until_explicit_cancel(demo, clock):
    demo.store.import_keys(101, ["DEMO-FIRST"])
    checkout = demo.reserve("Harbor", 1, 1)
    clock.advance(HARBOR_HOLD_SECONDS)
    assert demo.store.harbor_provision(checkout) is None
    with pytest.raises(ApiError, check=lambda error: error.body["code"] == "insufficient_stock"):
        demo.reserve("Orchard", 1, 1)
    assert demo.stock(sync=True)[0]["harbor_advertised"] == 0
    demo.store.harbor_cancel(checkout)
    assert demo.stock(sync=True)[0]["harbor_advertised"] == 1


def test_stock_sync_and_maintenance_are_fail_closed(demo):
    demo.store.import_keys(101, ["DEMO-FIRST"])
    row = demo.stock(sync=True)[0]
    assert (row["orchard_advertised"], row["harbor_advertised"]) == (1, 1)
    with demo.store.db.transaction(write=True) as db:
        db.execute("UPDATE operational_state SET maintenance=1")
    row = demo.stock(sync=True)[0]
    assert (row["orchard_advertised"], row["harbor_advertised"]) == (0, 0)
    assert row["available"] == 1
    for market in ("Orchard", "Harbor"):
        with pytest.raises(ApiError, check=lambda error: error.body["code"] == "maintenance"):
            demo.reserve(market, 1, 1)


def test_recovery_snapshot_blocks_writes_and_rejects_corrupted_copy(demo):
    demo.store.import_keys(101, ["DEMO-FIRST"])
    snapshot = create_snapshot(demo.store, demo.directory / "snapshots")
    assert verify_snapshot(demo.store, snapshot)["ok"]
    database = Database(snapshot)
    offline = SharedInventory(database, demo.store.crypto, demo.store.ttl, demo.clock)
    with pytest.raises(ApiError, check=lambda error: error.body["code"] == "recovery_locked"):
        offline.import_keys(101, ["DEMO-BLOCKED"])
    with pytest.raises(sqlite3.IntegrityError), database.transaction(write=True) as db:
        db.execute("UPDATE operational_state SET recovery_locked=0")
    with database.transaction(write=True) as db:
        db.execute("UPDATE inventory SET ciphertext=X'00'")
    with pytest.raises(ConfigurationError, match="integrity"):
        verify_snapshot(demo.store, snapshot)
    assert check_integrity(demo.store)["ok"]


def test_wrong_key_and_foreign_database_are_rejected(demo, tmp_path):
    demo.directory.joinpath("master.key").write_bytes(bytes(32))
    with pytest.raises(ConfigurationError, match="does not match"):
        Demo(demo.directory)
    unrelated = tmp_path / "other"
    unrelated.mkdir()
    (unrelated / "master.key").write_bytes(bytes(32))
    with sqlite3.connect(unrelated / "inventory.sqlite3") as db:
        db.execute("CREATE TABLE original (id INTEGER)")
    before = (unrelated / "inventory.sqlite3").read_bytes()
    with pytest.raises(ConfigurationError, match="supported schema"):
        Demo(unrelated)
    assert (unrelated / "inventory.sqlite3").read_bytes() == before
