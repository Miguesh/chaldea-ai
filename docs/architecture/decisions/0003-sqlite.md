# SQLite as initial persistence

## Status

Accepted for Phase 0.

## Context

Phase 0 needs reliable local persistence and private, portable account data.

## Decision

Use SQLite with migrations, foreign keys, transactional writes, and versioned per-account exports.

## Alternatives considered

Flat JSON files, PostgreSQL, or a hosted data store.

## Consequences

Works offline and ties ownership to a regional catalog via constraints. Concurrent writes share a database lock.

## Revisit conditions

A deployment or concurrency workload exceeds measured SQLite limits.
