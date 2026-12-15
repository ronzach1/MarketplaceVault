# MarketplaceVault

MarketplaceVault is a local inventory vault for digital keys shared across two simulated marketplaces. Both checkout paths use the same encrypted SQLite inventory. The demo exercises a real allocation race, reservation recovery, fulfillment, and stock reconciliation with synthetic data.

![Inventory Manager on Windows showing a shared catalog synchronized to Orchard and Harbor](docs/assets/inventory-manager.jpg)

## Run the demo

Use Python 3.12 and run these commands from the checkout. The scenario needs neither a graphical desktop nor marketplace credentials.

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m marketplace_vault scenario
.\.venv\Scripts\python.exe -m marketplace_vault desktop
```

**macOS or Linux**

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m marketplace_vault scenario
```

The desktop command opens the Inventory Manager. On Windows you can also open [Open Inventory Manager.cmd](windows/Open%20Inventory%20Manager.cmd) after installing the requirements. The [quick-start guide](docs/quickstart.md) walks through a checkout and stock sync.

## What the simulation covers

| Workflow | Behavior |
| --- | --- |
| Inventory | Import synthetic keys by CSV, deduplicate across the vault, and view available, reserved, sold, and quarantined counts. |
| Orchard checkout | Reserve all requested products atomically. Expired holds release stock and can reacquire it on renewal. |
| Harbor checkout | Accept or decline each listing, preserve decisions on retries, and hold overdue inventory until explicit cancellation. |
| Fulfillment | Decrypt the complete batch inside the sale transaction. Quarantined deliveries stay out of allocation. |
| Stock synchronization | Copy shared availability to both local marketplace simulations. Stock advertisements can become stale between syncs. |
| Recovery | Create and verify a consistent SQLite snapshot that remains locked against inventory operations. |

## Engineering notes

- [Architecture and data flow](docs/architecture.md)
- [Security model and recovery boundaries](docs/security.md)
- [Case study on the last available key](docs/case-study.md)
- [Runtime and test dependencies](docs/dependencies.md)

For development, install `requirements-test.txt` in the virtual environment and run `python -m pytest` with that environment’s interpreter. The repository contains the Python package in `marketplace_vault/`, regression tests in `tests/`, sample data in `examples/`, and the Windows launcher in `windows/`.

The candidate is a single-machine synthetic demonstration. Licensing and publication approval are pending.
