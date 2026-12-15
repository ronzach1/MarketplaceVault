# Architecture

The Inventory Manager and CLI scenario call the same Python service layer. Orchard and Harbor are in-process simulations. They map different listing identifiers to one internal product ID and then allocate from a single inventory table.

```mermaid
flowchart LR
    csv["Synthetic CSV"] --> manager["Inventory Manager"]
    manager --> demo["Demo workspace"]
    scenario["CLI scenario"] --> demo
    demo --> orchard["Orchard · atomic reservation"]
    demo --> harbor["Harbor · per-listing checkout"]
    orchard --> allocation["Shared allocation transaction"]
    harbor --> allocation
    allocation --> db[("SQLite WAL · encrypted payloads")]
    crypto["AES-GCM and keyed fingerprints"] --- allocation
    db --> sync["Stock reconciler"]
    sync --> stock["Local Orchard and Harbor stock"]
    db --> recovery["Verified recovery-locked snapshot"]
```

## Reservation and fulfillment

- **Orchard** holds every requested product or rolls back the transaction. Expired holds return to the available pool. Renewal uses the original reservation ID and reacquires all lines atomically when the hold has expired.
- **Harbor** commits one acceptance decision per listing. It stores the input digest and decision snapshot so identical requests replay consistently after restock or restart. An overdue hold cannot fulfill and remains reserved until cancellation. A cancellation arriving before a reservation records a terminal outcome.
- Both paths select and claim inventory in one SQLite write transaction. Fulfillment transitions inventory to sold and decrypts the allocated batch before commit. Returns move sold inventory into permanent quarantine, retaining its order and fingerprint.

## Stock and recovery

Stock synchronization reads the inventory and writes the local simulated stock records in one transaction. Both listings can advertise the same pool. A stock advertisement is a point-in-time observation, so the reservation result is the commitment.

SQLite’s backup API captures a consistent image. The snapshot is placed in maintenance and recovery lock, then checked for schema, key identity, relational integrity, allocation consistency, and encrypted payload integrity. The project supports offline verification of that snapshot. Promoting snapshot stock into service requires a reconciliation procedure beyond this demo.

SQLite serializes write transactions and allows readers to coexist with a writer in WAL mode. See the [SQLite transaction reference](https://www.sqlite.org/lang_transaction.html) and [WAL documentation](https://sqlite.org/wal.html).
