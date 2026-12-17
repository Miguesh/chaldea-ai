# Modular monolith

## Status

Accepted for Phase 0.

## Context

The early product needs rapid changes across workflows and independent ownership of catalogs, accounts, and later simulation.

## Decision

Keep one Python distribution and process with explicit context boundaries and application contracts.

## Alternatives considered

Separate microservices or a single undifferentiated module.

## Consequences

Local testing and deployment are simple. Context boundaries depend on dependency rules and review.

## Revisit conditions

Operational measurements show a boundary needs independent scaling or release cadence.
