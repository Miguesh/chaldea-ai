# Bounded contexts

| Context | Owns | Direct contract inputs |
| --- | --- | --- |
| Game Catalog | Immutable regional definitions, provenance, versioning and availability | External catalog providers |
| Master Account | Profiles, account-owned copies, editable progression, Class Score | Pinned Game Catalog references |
| Account Import | Sessions, raw observations, tracking, reconciliation and review | Game Catalog identity candidates and Master Account read/update contracts |
| Battle Mechanics | Action legality, combat state transitions, verified formulas | Pinned Game Catalog rules and supplied random inputs |
| Battle Simulation | Replay, seeded sampling and statistical summaries | Battle Mechanics transitions |
| Team Optimization | Candidate generation, hard constraints, objective evaluation, ranking | Account capabilities, Game Catalog, Battle Simulation |
| Strategy Planning | Candidate action sequences and validated turn-by-turn plans | Ranked teams, Game Catalog, Battle Simulation |
| Material Guide | Upgrade path requirements with quantities and known gaps | Game Catalog costs and current/target account progression |
| Farming Guide | Accessible acquisition locations, AP costs, and drop uncertainty | Material Guide requirements, Account access, quest and drop data |
| Servant Nurturing | Individual development targets and rationale | Account, Catalog, Material Guide, Farming Guide and optimization/planning results |
| Account Nurturing | Roster coverage, priorities, and counterfactual account plans | Account, Servant Nurturing, optimization and simulation results |
| Future Intelligence | Labeled forecasts and scenario comparisons | Regional catalog data, account spoiler policy, and account nurturing or simulation results |
| AI Orchestration | Optional interpretation, tool routing and explanations | Read-only outputs and validated use-case contracts |

Farming and planning can be combined by an application workflow. Farming produces quest candidates, then optimization and planning evaluate their combat viability. This prevents a dependency cycle. Future projections can be evaluated as inputs to isolated scenarios without updating the current account or verified catalog.

Phase 0 implements the catalog reference model and Master Account foundation. The [scanner](../research/video-scanner.md), [battle](../research/battle-mechanics.md), and [optimization](../research/optimization-methods.md) notes specify future boundaries before implementation.
