# Defer interface and deployment decisions

## Status

Accepted for Phase 0.

## Context

The platform and processing location depend on later scanner performance and user needs.

## Decision

Ship a CLI and callable services. Keep Python execution, media processing, and future UI deployment loosely coupled.

## Alternatives considered

Select a mobile stack and deployment topology immediately.

## Consequences

Phase 0 has a small local runtime. Distribution, native UIs, and processing placement remain open.

## Revisit conditions

Scanner benchmarks and product requirements justify local, server-side, or hybrid delivery.
