# Security model

MarketplaceVault models encrypted key inventory on a single machine. Use the demo with synthetic data. The operating-system account, installed dependencies, and local filesystem are within the trust boundary.

| Area | Control and boundary |
| --- | --- |
| Key payloads | AES-256-GCM uses a fresh random 96-bit nonce per encryption. Associated data binds the ciphertext to the inventory row ID and internal product ID. |
| Key separation | HKDF-SHA256 derives separate encryption and fingerprint material from a randomly generated 32-byte master key. HMAC-SHA256 fingerprints deduplicate case-insensitively without storing plaintext keys. |
| Key file | `master.key` lives beside the demo database. It is created with owner-only permissions on POSIX. On Windows, access is governed by the directory’s inherited ACL. Access to both files enables decryption. |
| Database | Payloads are encrypted. Product mappings, counts, state, timestamps, and order identifiers remain readable. The database checks its application ID and master key before use. |
| Fulfillment | Authenticated decryption must succeed before a sale commits. Orchard offers stable order lookup. Harbor replays the complete original delivery while its items remain eligible for replay. A quarantined item makes the Harbor batch unavailable for replay. |
| Recovery | A snapshot keeps encrypted payloads and a permanent application-level recovery lock. Integrity verification checks SQLite, foreign keys, reservation and order counts, and ciphertext. The snapshot depends on the separate master key. |
| Exposure | The demo opens no listening socket, makes no marketplace calls, and needs no credentials. The CLI reports workflow outcomes and the graphical interface hides key values. |

The demo assumes a trusted local operator who can access the database directory. The recovery lock guards application and ordinary SQL transitions. A user with direct write access to SQLite can alter its schema or replace its contents. Production deployment would require an operator access model, separate key custody and a reconciled restore procedure.

Technical reference for AES-GCM nonce and associated-data requirements. [Cryptography authenticated encryption documentation](https://cryptography.io/en/latest/hazmat/primitives/aead/).
