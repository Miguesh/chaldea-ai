# Battle mechanics and simulation

## Implemented subset

The NA NP readiness check uses the official threshold of 100% and the documented gauge capacity by NP level. The replay is a restricted, evidence-driven model for waves that can be cleared by one NP. It applies supplied conservative bounds on damage and refund and supports one self-charge action per unit. A scenario with unsupported mechanics fails explicitly. [Official FGO NA NP guide](https://webview.fate-go.us/webview/notice/beginner_03.html)

## Formula-backed model v1

The model uses pinned NA class attack, class affinity, attribute affinity, card factors, random endpoints and overkill factor. It accepts plain damage NP variants and validates targeting. Each enemy and wave needs an explicitly reviewed effective modifier set. Post-damage healing or star gain that cannot affect this HP- and face-card-free scenario is disclosed. Unsupported effects, unresolved release conditions, conditional multipliers, complex quest flags, supports and Mystic Codes are rejected.

The damage routine floors an ordered binary32 multiplication of ATK, NP multiplier, adjusted card factor, class attack, class affinity, attribute affinity, roll, 0.23, attack/defense, special defense and NP/power modifier groups. Flat terms are added before flooring and clamping at zero. Combined buff operands represent effective values after the author reviews stacking limits, duration and timing. NP cards in this replay receive neither a first-card nor critical bonus. [Atlas damage equation](https://apps.atlasacademy.io/fgo-docs/deeper/battle/damage.html) · [Binary32 arithmetic](https://apps.atlasacademy.io/fgo-docs/deeper/battle/32-bit-float.html)

Use the inclusive random minimum and exclusive maximum from the archive. Report ranges without assigning probabilities. Divide damage among hit weights, giving the final hit the remainder. Calculate refund per hit in hundredths of a percent, floor the base, multiply overkill hits by the archived factor and floor again. The lower refund bound counts hits following a defeated target. The upper bound allows the killing hit too, preserving uncertainty about that boundary. Face cards and direct NP gauge gains remain outside the formula. [Atlas roll range and hit distribution](https://apps.atlasacademy.io/fgo-docs/) · [Atlas refund equation](https://apps.atlasacademy.io/fgo-docs/deeper/battle/np.html)

NP activation requires the preceding lower gauge bound, including fractional charge. Plain self-charge uses the confirmed skill level, archived amount and cooldown. Each modeled turn needs one NP to defeat the entire wave. Replays describe the actor, variant, skill and exact gauge and include the known damage and refund ranges.

## Reference cases

- Neutral 10,001 ATK with a 100% NP coefficient yields 2,070–2,527 damage at rolls 900 and 1099. With three hits, 1,000 HP and 3% base per hit, the refund range is 10.50%–12.00%.
- The published float32 case with 25 offensive units, 600% card gain, a first-card factor of 1.0, 80% card buff, 30% gain buff and critical factor 2 yields 766 base units. [Published float32 case](https://apps.atlasacademy.io/fgo-docs/deeper/battle/32-bit-float.html)
- Atlas's 15,228 damage and weights 33, 33, 67, 67 distribute 2,512, 2,512, 5,101 and 5,103 damage. [Published hit distribution](https://apps.atlasacademy.io/fgo-docs/#how-hit-damage-is-distributed)
- A synthetic three-wave archive fixture verifies 96.00% lower refund, a 20% self-charge per cooldown cycle and rejection of a second activation on the same turn.

## Broader contracts

- `validate_action(state, action, rules)` returns legality and reason codes.
- `transition(state, action, rules, random_inputs)` returns the next state, consumed inputs, and trace events, or an unsupported-mechanic result. The function operates on a pinned regional ruleset.
- `replay(initial_state, actions, rules, random_inputs)` returns the event log, terminal state, and any unsupported requirements.
- `sample(scenario, rules, seed, trials)` returns estimates with uncertainty, reproducible sampling metadata, and supported/unsupported coverage.

Keep rules, state transitions, and sampling distinct. Battle state includes wave and enemy state, roster and ordering, quest mechanics, action legality and targeting, buffs, debuffs, durations, cooldowns, and NP charge. The rules will cover damage, refund, class/trait effects, overkill, cards, random variation, critical hits, Order Change, and replacement as evidence becomes available. Track formula provenance and patch-specific rounding.

Use verified game-data references and reproducible synthetic boundary cases. Compare mechanics with authorized or published reference traces under the same release and assumptions. Block unsupported interactions explicitly and label conservative Class Score assumptions where applicable. Phase 0 makes no combat, damage, or probability claims.
