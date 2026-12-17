# Advanced Quest planning

The Advanced Quest planner uses the owned roster and evidence from the selected account. Candidate selection does not use preference flags. Skills affect damage, NP position and survival. Combinations are screened under the specified party-cost and spell budget, hand seeds and enemy policy. A successful search result can be opened in the turn editor and replayed through the same engine.

## Evidence and scope

The projected profile uses the natural cap or higher recorded cap, at least level 6 for skills and recorded higher ranks. Unknown NP rank defaults to NP1. The projection uses recorded Fous or a valid observed difference from the growth curve. Unknown bonuses default to zero. These assumptions affect the simulation without updating the account. The synthetic demo uses its own fixed attributes, independent of this roster projection.

Atlas data is local and layered. The installed library supplies the NA index and roster. Phase structures support a precharged single-NP benchmark. Independently reviewed combat profiles add the enemies and rules needed for turn-level simulation. The loader activates a profile only when the structural phase digest matches. A structure-only phase can be inspected before a compatible combat profile is available.

The turn engine models supported abilities, NP, incoming actions, evasion, buffs and encounter-specific reactions. A scenario chooses a hand seed and enemy targeting policy. Additional AI branches and unsupported status interactions are outside that replay. A reproducible clear is a result for those inputs, rather than an estimate of all in-game outcomes.

[Install Atlas data locally](../development/atlas-advanced-quests.md) · [Synthetic experiment](../portfolio.md) · [Battle mechanics sources](battle-mechanics.md)
