# Security policy

MarketplaceVault is a single-machine demonstration for synthetic digital keys. It models how two checkout paths share an encrypted inventory. The demo runs without a listening service, live marketplace integrations, or production credentials.

The [security model](docs/security.md) describes the trust boundary. Key payloads use authenticated encryption. SQLite still exposes inventory metadata to users who can read the database, and the demo master key is stored in a separate file in the same local directory. Anyone who can read both files can decrypt the payloads. Recovery snapshots are locked at the application level and intended for offline inspection. Keep real keys, customer data, and production exports outside the demo.

## Report a vulnerability

During private review, contact the repository maintainer through the private channel that granted you access. If you lack a private contact, ask for one in a brief issue in the private repository and omit the vulnerability details there.

Include the affected commit, environment, impact, and steps to reproduce with synthetic data. Remove credentials, real keys, and private data from any attachments. Share full details through the agreed private channel so the maintainer can verify and coordinate a fix.

## Automated checks

CI scans tracked files for common secret patterns and checks the resolved Python runtime and test dependencies against published advisories. These checks apply to the candidate and are intended to catch common leaks and known vulnerable packages. The offline scenario also runs with socket creation and name resolution blocked as part of the test suite.
