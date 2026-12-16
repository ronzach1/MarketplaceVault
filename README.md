# MarketplaceVault

[![CI](https://github.com/ronzach1/MarketplaceVault/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/ronzach1/MarketplaceVault/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

When two marketplaces list the same digital key, both can advertise it as available and try to sell it at once. MarketplaceVault puts both checkout paths behind one encrypted inventory pool. Each reservation claims stock in a single SQLite transaction, so only one checkout can reserve the last key.

Run the local demo to watch a checkout get reserved, fulfilled, and reflected in both marketplaces’ stock counts. Orchard and Harbor are simulated and use synthetic keys.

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

## Watch a checkout

![Inventory Manager reserving and fulfilling a synthetic Orchard checkout, then syncing both marketplace stock counts](docs/assets/synthetic-checkout.gif)

## Architecture

```mermaid
flowchart LR
    csv["Synthetic CSV"] --> vault[("Shared SQLite vault<br/>AES-GCM key storage")]
    orchard["Orchard checkout"] --> allocator["Transactional allocator"]
    harbor["Harbor checkout"] --> allocator
    allocator --> vault
    vault --> stock["Simulated stock sync"]
    vault --> snapshot["Verified recovery snapshot"]
```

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
- [Security policy and vulnerability reporting](SECURITY.md)
- [Case study on the last available key](docs/case-study.md)
- [Runtime and test dependencies](docs/dependencies.md)

For development, install `requirements-test.txt` in the virtual environment and run `python -m pytest` with that environment’s interpreter. The repository contains the Python package in `marketplace_vault/`, regression tests in `tests/`, sample data in `examples/`, and the Windows launcher in `windows/`.

## License

See the [MIT License](LICENSE).
