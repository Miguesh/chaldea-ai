# Unknown values and observation provenance

## Status

Accepted for Phase 0.

## Context

Missing, locked, confirmed, derived, and contradictory states carry different meanings.

## Decision

Use typed evidence with explicit unknowns and provenance. Retain current values on conflicts and surface observations for reconciliation.

## Alternatives considered

Sentinel numbers, blind replacement, or treating missing fields as false.

## Consequences

Missing data can be surfaced accurately. Later import workflows need persistent observation and review storage.

## Revisit conditions

New evidence states require changes to reconciliation or versioned wire data.
