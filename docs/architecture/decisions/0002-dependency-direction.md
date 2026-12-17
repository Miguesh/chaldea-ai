# Domain and infrastructure separation

## Status

Accepted for Phase 0.

## Context

Business rules must survive changes to providers, persistence, and interfaces.

## Decision

Keep rules in standard-library domain objects, use cases in application, protocols at the boundary, and wiring in bootstrap. Validate external data at adapters.

## Alternatives considered

Framework-backed entities throughout the application or a separate DTO for every internal call.

## Consequences

Domain tests run without infrastructure. Adapters explicitly encode and validate durable data.

## Revisit conditions

Duplicated mapping or a demonstrated interface requirement calls for a targeted boundary change.
