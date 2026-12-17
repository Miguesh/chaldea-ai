# 0011. Preserve original Atlas response batches

Status — Accepted for v0.3.0.

## Context

The v0.2 catalog can reconstruct normalized identities from SQLite. An upgrade request that has not been captured becomes unavailable when the pinned revision moves.

## Decision

Keep original public JSON responses and their before/after revision evidence in a SQLite sidecar beside the selected account database. A complete validated batch is committed atomically. SHA-256 addresses unique payloads and hashes the manifest. Offline readers verify hashes, expected URLs and source IDs, and the regional revision before normalizing the response. A normalized catalog v1 snapshot keeps its existing ID format.

Archive writes precede catalog publication in the account database. A failure to publish a catalog can leave a complete reusable archive. The two databases deliberately have independent transactions and backups. The sidecar contains game-source data. Account export v1 remains a roster interchange format.

## Alternatives

Storing raw responses in the account database would couple unrelated data and its backup lifecycle. Individual payload files would require another durable transaction or manifest protocol to ensure completeness.

## Consequences

The archive remains local, grows with explicit retrieval, and keeps revision history indefinitely by default. There is no automatic eviction or synchronization. Copy a database only while all app processes are closed, or use SQLite's online backup mechanism. Before deleting an archive, retain a separate copy if historical reproduction matters. Republishing archive content requires reviewing data and asset rights.
