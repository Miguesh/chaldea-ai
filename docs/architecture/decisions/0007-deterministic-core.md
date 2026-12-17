# Deterministic simulation before advanced AI

## Status

Accepted for Phase 0.

## Context

Recommendations need reproducible input, formula, and action validation.

## Decision

Build replay and verified mechanics before advanced search or AI. Keep randomness explicit and use seeded statistical simulation where appropriate.

## Alternatives considered

LLM-generated damage and strategies or starting with a learned simulator.

## Consequences

Unsupported mechanics surface early. Evidence collection precedes broad optimizer coverage.

## Revisit conditions

A validated baseline exposes a measured gap that warrants an additional algorithm or provider.
