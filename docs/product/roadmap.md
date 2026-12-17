# Roadmap

| Phase | Deliverables | Exit criteria |
| --- | --- | --- |
| 0. Foundation | Local account slice, evidence model, versioned storage and backups, CLI | Run and restore the slice offline. Enforce dependency direction in tests. |
| 1. Game Catalog and Master Account | Review provider terms, map stable identifiers, normalize regional releases, extend profile and roster editing | Reproduce fixtures against pinned releases. Keep current NA facts independent of JP. |
| 2. Video scanner proof of concept | One guided MOV/MP4 category, observation store, labeled evaluation, correction flow | Measure coverage and card identification. Preserve existing copies and confirmed values. |
| 3. Mechanics and materials | Verified combat rule subsets, deterministic replay, material graph | Pass traceable reference cases. Report unsupported mechanics. |
| 4. Farming, optimization, and planning | Deterministic candidate search, ranked teams, turn-by-turn plans, drop uncertainty | Verify plan legality and replay results on pinned inputs. |
| 5. Nurturing, future intelligence, and delivery | Progression objectives, regional projections, UI evaluation, optional AI explanations | Establish recommendation validity, spoiler controls, and deployment needs using real feedback. |

## Current implementation

| Phase | Available in 0.2.0 | Remaining scope |
| --- | --- | --- |
| 1 | Regional Atlas indexes and revision-pinned Servant costs, profile and roster edits | Comprehensive catalog of quests, skills and effects, and long-term catalog retention policy |
| 2 | Guided level OCR for a selected owned Servant, persisted review and labeled evaluation | Benchmark on authorized FGO recordings, automatic card identity, multi-copy tracking, and other categories |
| 3 | Verified NA NP readiness, deterministic wave replay with supplied damage/refund bounds, enhancement requirements | Verified damage and refund formulas, additional rule variants, and broad trace coverage |
| 4 | Bounded exhaustive team search, replay verification, evidence-backed drop estimators and farming recommendations | Real quest and drop datasets, broader actions and equipment, and search over full farming strategies |
| 5 | Explicit progression targets, spoiler-gated JP catalog comparison, offline roster dashboard and optional local explanations | User evaluation, evidence-backed release forecasts, interactive account editing UI and distribution decisions |

Prioritize an authorized test corpus for device and screen variations, then capture reproducible battle traces and licensed quest/drop sources. The current tools keep private data local and can be evaluated before a hosted or mobile delivery decision.

## Verified Intelligence Core v0.3.0

The next release archives and verifies original Atlas responses, supports a conservative formula-backed NA NP subset, and adds bounded search, typed guidance and role/sampling evidence contracts. The [UI specification](UI_UX_SPECIFICATION.md) and [API proposal](../architecture/API_CONTRACTS.md) describe future interfaces.
