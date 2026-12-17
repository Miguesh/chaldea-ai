# Combat capability matrix

The console delegates to the existing v0.3 engine. The regional formula implementation is `na-np-v1`. The synthetic demo uses authored input bounds to test the planner and browser journey. The [reference cases](verified-intelligence.md) describe the available independent arithmetic evidence.

| Mechanic or result | Status | Evidence or restriction |
| --- | --- | --- |
| NP damage and refund for NA | Supported in declared scope | Region-pinned class, attribute, card and constant tables with binary32 ordering, integer hits and conservative damage bounds. |
| Wave clear | Supported in declared scope | One NP must clear each wave on its turn. NP gauge is represented in basis points and eligibility is checked before use. |
| Self-charge and cooldown | Supported for the verified simple case | Confirmed skill slot and level must match the archived definition. Replay accounts for reuse at the applicable cooldown. |
| Overkill boundary | Bounded | Lower refund counts hits after defeat. The upper bound permits the defeating hit to count. |
| Effective modifiers and starting gauge | Reviewed inputs | Source and value are declared in the scenario. The model consumes the resolved values. |
| Craft Essence ATK | Supported for an effects-free entry | Archived attack growth with confirmed level and limit break. Cost and unique owned IDs are enforced. |
| Team search and replay | Supported in declared scope | Owned UUIDs, cost, equipment uniqueness and budgets are preserved. Search completion and scope are surfaced alongside deterministic replay. |
| General skill order, duration, stacking and expiration | Unsupported | Requires effect and battle-state transitions validated against independent traces. |
| Targeted or party charge, cooldown changes, starting-charge effects, effect-bearing equipment | Unsupported | Requires effect-specific source mappings and interaction fixtures. |
| Support Servants and Mystic Code actions | External requirement | Declared requirements produce diagnostics when the route requires these effects. There is no full kit coverage. |
| Normal attacks, enemy turns, free-form multi-action combat | Unsupported | The current wave model applies NP damage and the supported setup actions. |
| Clear probability | Unsupported | Damage and refund intervals are bounds. No probability model is validated. |
| JP combat | Unsupported | JP catalog and account data remain region-scoped. The NA formula path does not infer JP mechanics. |
| Advanced Quest class overrides and defeat order | Reviewed for The Three Knights | A separate tactical assessment covers enemy-specific affinity overrides and the recipients of each sequential defeat trigger. [Quest planning scope](advanced-quest-planning.md) |

Use the [verified workflow](../development/verified-workflow.md) to prepare archived inputs. Browser tests use synthetic data. Authorized gameplay traces with exact builds, modifiers, HP and gauge are still needed to validate effect sequencing and overkill boundaries on real cases.
