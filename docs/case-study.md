# Case study · Two checkouts, one key

A single license key is listed by two channels. Both stock displays can show one available key at the same time. A read followed by a separate claim would let both checkout paths act on a stale count. A process-local lock alone would leave independent database clients outside the same lock.

MarketplaceVault resolves checkout against SQLite. Each contender begins a write transaction with `BEGIN IMMEDIATE`, looks up its product mapping, measures current stock and allocates eligible rows in that transaction. The allocator checks the number of rows it actually updated. The later transaction observes the winner’s hold and declines without allocating the same key.

Orchard and Harbor use different expiry policies. A timed-out Orchard hold is eligible for reallocation. An overdue Harbor checkout may represent an unresolved external decision in the modeled workflow, so it stays out of the pool until cancellation. Treating both timeouts identically would trade temporary availability for the risk of reassigning an unresolved key.

## Reproduce it

Run the [CLI scenario](quickstart.md) and look for **Cross-marketplace last-key race**. A barrier starts both attempts against independent SQLite connections. The scenario checks that exactly one attempt receives a hold and that the winner receives the original synthetic key. The winner can vary by run.

Regression tests exercise an eight-contender allocation, rollback after a later line fails, fulfillment rollback when decryption fails, and replay of Harbor’s original per-listing decisions after restart. These are correctness checks for the exercised conditions. The project makes no throughput claim.
