# MarketplaceVault

[![CI](https://github.com/ronzach1/MarketplaceVault/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/ronzach1/MarketplaceVault/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Centralized digital inventory management and automated multi-marketplace fulfillment.**

MarketplaceVault is the open-source demonstration of a secure client-server inventory management system originally developed and deployed for a digital goods business.

The production system connects a Windows Inventory Manager to a central cloud-hosted vault, allowing sellers to upload, remove and manage digital product keys, sell from the same inventory across two independent marketplaces simultaneously, and automatically fulfill customer orders.

Instead of maintaining separate stock pools or manually delivering keys, the seller manages inventory from one interface. Both marketplaces draw from the same pool, with safeguards against duplicate sales.

> **Try it yourself:** This repository includes a working local Inventory Manager and the core inventory engine, with two simulated marketplaces and synthetic keys. Live marketplace integrations, the remote server connection and commercial data remain private.

![Inventory Manager on Windows showing a shared catalog synchronized to Orchard and Harbor](docs/assets/inventory-manager.jpg)

## What the production system does

| Capability | Business value |
| --- | --- |
| Centralized inventory | Upload, remove and restore digital keys through a dedicated Windows client connected to a central server. |
| Multi-marketplace selling | Sell the same shared inventory across two independent sales channels simultaneously. |
| Automated fulfillment | Reserve stock and deliver purchased keys automatically through marketplace integrations. |
| Stock synchronization | Coordinate available inventory across both marketplaces without maintaining separate stock pools. |
| Product and listing management | Manage product mappings, prices and listing activation. |
| Operational monitoring | Inspect orders, inventory discrepancies and system health. |
| Security and recovery | Protect stored keys with authenticated encryption, duplicate detection, external backups and recovery safeguards. |

## Explore the public edition

The public edition retains the transactional inventory engine and provides a self-contained graphical application. No marketplace account, API credentials or external server is required.

Using the Inventory Manager, you can:

- Import synthetic digital keys from CSV and automatically detect duplicates.
- View available, reserved, sold and quarantined inventory in one dashboard.
- Simulate purchases on either marketplace, reserve stock, fulfill orders and cancel reservations.
- Synchronize both marketplaces' advertised stock with the shared inventory.
- Quarantine delivered keys, verify inventory integrity and create recovery-locked snapshots.

The two simulated marketplaces, **Orchard** and **Harbor**, share a real encrypted SQLite inventory. Their checkout logic deliberately handles reservations and expiry differently, exercising the safeguards that keep the same key from being sold twice.

The public edition is a local demonstration, not a live seller integration. Remote administration, live listing and pricing management, removal and restoration of unsold stock, and external cloud backups are production-only capabilities.

### Watch a checkout

The following recording shows an actual synthetic reservation, fulfillment and stock synchronization in the application.

![Inventory Manager reserving and fulfilling a synthetic Orchard checkout, then syncing both marketplace stock counts](docs/assets/synthetic-checkout.gif)

## Quick start

Use Python 3.12. Clone this repository and run the commands below from the checkout.

```sh
git clone https://github.com/ronzach1/MarketplaceVault.git
cd MarketplaceVault
```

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

The scenario runs without a graphical desktop and verifies the complete synthetic workflow. The desktop command opens the Inventory Manager; on Windows, you can also open [Open Inventory Manager.cmd](windows/Open%20Inventory%20Manager.cmd) after installing the requirements.

See the [quick-start guide](docs/quickstart.md) for an interactive walkthrough.

## Architecture

The public edition runs the inventory engine, marketplace simulations and desktop application locally.

```mermaid
flowchart LR
    csv["Synthetic CSV"] --> vault[("Shared SQLite vault<br/>AES-GCM key storage")]
    orchard["Orchard checkout"] --> allocator["Transactional allocator"]
    harbor["Harbor checkout"] --> allocator
    allocator --> vault
    vault --> stock["Simulated stock sync"]
    vault --> snapshot["Verified recovery snapshot"]
```

## Security and reliability

Selling unique digital assets across multiple marketplaces introduces a critical risk: two customers may attempt to buy the last available key at the same time. Stock displays alone cannot prevent this.

MarketplaceVault resolves competing reservations inside a single database write transaction. The second checkout sees the first checkout's allocation and cannot claim the same key.

| Engineering safeguard | Implementation in the public edition |
| --- | --- |
| Encrypted inventory | AES-256-GCM encryption and keyed fingerprints for duplicate detection. |
| Safe concurrent allocation | SQLite write transactions prevent competing checkouts from claiming the same inventory. |
| Reservation lifecycle | Atomic reservations, expiry, renewal, cancellation and conservative handling of unresolved checkouts. |
| Reliable fulfillment | Transactional delivery and consistent handling of repeated requests. |
| Quarantine | Delivered keys cannot be returned to the available inventory pool. |
| Recovery | Verified SQLite snapshots locked against inventory operations. |

See the [security model](docs/security.md) for the local trust boundary and recovery limitations, and the [concurrency case study](docs/case-study.md) for a reproducible last-key race.

## Testing and quality assurance

GitHub Actions runs **23 automated tests and 11 end-to-end scenario checks** on Windows and Ubuntu, covering concurrent allocation, duplicate imports and orders, transaction rollback, reservation recovery, encrypted storage, quarantine and snapshot integrity. A separate CI job checks dependencies for known vulnerabilities and scans tracked files for common secret patterns.

For development, install `requirements-test.txt` in the virtual environment and run `python -m pytest` using that environment's interpreter.

## Documentation

- [Architecture and data flow](docs/architecture.md)
- [Quick start and Inventory Manager guide](docs/quickstart.md)
- [Security model and recovery boundaries](docs/security.md)
- [Security policy and vulnerability reporting](SECURITY.md)
- [Case study: two checkouts, one key](docs/case-study.md)
- [Runtime and test dependencies](docs/dependencies.md)

The Python package lives in `marketplace_vault/`, regression tests in `tests/`, sample data in `examples/`, and the Windows launcher in `windows/`.

## License

Released under the [MIT License](LICENSE).
