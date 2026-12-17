# Regional and temporal catalog versioning

## Status

Accepted for Phase 0.

## Context

JP and NA definitions, mechanics, and availability can diverge over time.

## Decision

Pin regional snapshot identifiers and preserve source, retrieval time, schema version and content provenance. Keep forecast availability separate.

## Alternatives considered

One mutable global definition set or separate installations for each region.

## Consequences

Historical values remain reproducible. Normalized identifiers and snapshot retention need a production policy.

## Revisit conditions

Catalog volume or provider behavior demands validated deduplication or a new version scheme.
