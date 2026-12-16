# Security policy

MarketplaceVault is a single-machine demonstration for synthetic digital keys. It models how two checkout paths share an encrypted inventory. The demo runs without a listening service, live marketplace integrations, or production credentials.

The [security model](docs/security.md) describes the trust boundary. Key payloads use authenticated encryption. SQLite still exposes inventory metadata to users who can read the database, and the demo master key is stored in a separate file in the same local directory. Anyone who can read both files can decrypt the payloads. Recovery snapshots are locked at the application level and intended for offline inspection. Keep real keys, customer data, and production exports outside the demo.

## Report a vulnerability

Use GitHub’s [Report a vulnerability](https://github.com/ronzach1/MarketplaceVault/security/advisories/new) form to send a private report to the maintainers. If the form is unavailable, open a brief issue asking for a private contact and keep vulnerability details out of the issue.

Include the affected version or commit, environment, impact, and steps to reproduce with synthetic data. Remove credentials, real keys, and private data from any attachments. Maintainers can use the private report to verify the issue and coordinate disclosure.

## Automated checks

CI scans tracked files for common secret patterns and checks the resolved Python runtime and test dependencies against published advisories. The offline scenario also runs with socket creation and name resolution blocked as part of the test suite.
