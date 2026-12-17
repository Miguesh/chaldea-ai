# Data model and persistence

## Identity and location

Accounts and owned items use stable UUIDs. Catalog identity includes region, snapshot ID, record kind, and source-normalized catalog ID. JP and NA may share identifiers while referencing different records. An owned item's identity stays independent of its catalog definition and its portrait. A snapshot records source, retrieval timestamp, schema version, and synthetic status. An entry records content provenance and optional effective availability. Historical definitions remain addressable. A changed definition under an existing key is a conflict.

The SQLite schema uses tables for accounts, snapshots, catalog entries, owned items, and class scores. Primary keys, composite foreign keys, checks, and indexes protect account isolation and regional links. Flexible fields are structured JSON columns validated into typed models. Local SQLite is the operational store.

## Evidence

`Evidence[T]` distinguishes unknown, observed, confirmed, and derived values. Known values carry source and timestamp, plus optional session ID, confidence and observation reference. Append Skill progress distinguishes explicit locked and unlocked states. An unrecorded skill lookup returns unknown. Unknown Class Score values carry no magnitude. A known zero remains a quantitative observation. Class Score effect IDs and units are extensible, and the application can replace the effects for one class at a time.

The reconciliation rule retains existing evidence on conflicting observations and returns the conflicting input for review. A partial observation contributes no implicit deletions. Migration 2 stores level observations in scan sessions scoped to account and owned ID. Review rejects stale reads, requires explicit replacement of confirmed values, and applies the session and evidence changes atomically. The application retains extracted observations and removes its temporary cropped frames. Future simulations may explicitly opt into a conservative zero-bonus baseline when Class Score is unknown.

## Migrations and backup

Packaged SQL migrations run in order in one write transaction. SQLite records the application ID and the schema version. Each connection enables foreign keys, and a writer acquires a reservation before reading data it will modify. Repository writes either commit together or roll back. The CLI validates basic SQLite readiness without mutating the configured file.

Backup JSON schema version 1 contains `schema_version`, `account`, and the regional catalog subset referenced by that account. Imports validate types, domain invariants, catalog coverage, and existing identity conflicts before completing. An identical restored account can be replayed. Conflicts roll back together with any newly inserted catalog rows. Export schema versions evolve independently of SQLite migrations. Scan sessions stay in the SQLite database. Account backups retain the reviewed values and provenance, including the source scan ID.

The Atlas response sidecar has its own application ID and schema version 1. It keeps complete regional retrieval batches and payload hashes separate from account schema 2. Back up the sidecar to retain source bytes in addition to the normalized catalog. See [ADR 0011](decisions/0011-atlas-archive.md).

## Deferred data

The current catalog has synthetic records and Atlas basic identity indexes. Atlas Servant upgrade transitions can be saved into a separate, versioned planning input file. Replay scenarios and drop observations also use that interchangeable format. A fuller catalog should normalize versioned skills, NPs and strengthening, traits, quests and waves, events, class mechanics and combat constants. Confirmed availability and projected availability belong to different records. Mystic Code requirements belong to strategy assumptions and Command Codes can later associate with individual command cards.
