# 0012. Use bounded, evidence-backed NA NP wave replay

Status — Accepted for v0.3.0.

## Context

Version 1 planning files accept externally supplied damage and refund bounds. The formula-backed mode needs independent game-data sources, traceable arithmetic and a result whose guarantee matches supported assumptions.

## Decision

Keep the version 1 planner. Add a versioned request that compiles owned copies, Atlas quest waves, regional coefficients, selected variants and reviewed modifiers into the same battle model. Replay uses the damage and refund lower bounds for candidate acceptance. It exposes upper bounds separately. Use binary32 operations for the documented formula order and keep the NP gauge in hundredths of a percent.

Retain only the supported action set, including pure self-charge with archived cooldowns. Reject unsupported mechanics, ambiguous enemy configurations and unresolved inputs. Distinguish no feasible modeled rotation from an incomplete search. Generative explanation continues to receive validated facts.

## Consequences

The supported path has evidence-linked arithmetic and replay with reusable benchmark cases. More permissive mechanic coverage requires independently verified references and input contracts. Externally resolved modifiers and declared start gauge remain conditions, so the result is conditional on those facts.
