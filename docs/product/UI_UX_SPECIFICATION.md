# CHALDE.AI UI and UX specification

See the [environmental art direction](ENVIRONMENT_ART_DIRECTION.md) for the full-width Servant stages, the Craft Essence exhibition families, and the native-resolution viewing controls.

## Full-catalog cinematic presentation

- **Home.** The common cinematic hero shows Mash when the NA archive is available. A Master can feature an eligible Servant from a dossier. The browser stores the favorite per profile. Quest planning and account intelligence have direct links. Guest setup begins in Settings.
- **Servant discovery.** The regional visual grid precedes the optional featured scenes. Search, class, rarity, ownership and ordering operate on the paginated catalog. Compact list mode uses the same regional results and thumbnails. Browser Back and Back to Servants restore the gallery page and applied filters for the current profile and tab. Changing a filter starts at the first page.
- **Dossier.** Every regional identity uses the same route and components. The selected appearance can use a transparent figure, an integrated illustration, a bounded portrait or the archive composition. Image color and proportions drive lighting and placement. NA opens on the highest indexed ascension. Costumes and later JP appearances follow profile spoiler settings.
- **Spirit Origin.** Display archived stats, command deck, growth, skills, traits and development materials. Owned copies link to the existing roster and planning tools. The visual appearance selector leaves account progression independent.
- **Artwork.** Thumbnail navigation and a keyboard-dismissible dialog expose the available Saint Graph. Standing figures use approved originals or reviewed crops. The same-origin artwork route keys local files by identity and source revision.

The [cinematic direction milestone](CINEMATIC_DIRECTION.md) supersedes the home, navigation and featured Servant art direction below. The data-entry, calculation and evidence workflows continue to apply.

The v0.4.0 local console uses the [Astral Fantasy Intelligence design system](ASTRAL_DESIGN.md). Desktop uses a navigation rail and compact viewports use a fixed tab bar with safe-area padding. The CLI and offline HTML dashboard remain available. The sections below also describe future journeys.

## Implemented journeys

- **Account setup.** My Chaldea opens the Spirit Origin Scanner and the regional story map. A scan shows local file selection, processing stage, portrait proposals, exact evidence crops and correction controls. Select all adds eligible identities from both collection tabs and opens a preview. A separate action gathers consistent missing Servant attributes for uniquely matched owned copies and links the supporting crops. Uncertain matches and duplicates have individual review controls. A read-only preview precedes the explicit confirmation of any roster writes. Story, Master Level and party cost are optional and can be edited later.

- **Home.** Open the Master setup in Settings when the workspace is empty. Active profiles see an illustrated greeting, collection preview, scan queue and development links.
- **Roster.** Filter and sort by level, name or rarity. Switch between collection cards and a compact list. Select a distinct copy to view its overview, skills, append skills, development or evidence. Native sheets support editing and close with Escape. Servants, Craft Essences and Class Score remain accessible from the roster.
- **Operations.** Select the synthetic scenario or submit a verified scenario file. Compare ranked formations, inspect available enemy HP by wave and replay the modeled actions with exact gauge, damage and refund bounds. Scope warnings remain visible and source details expand on request.
- **Progress.** Select a trained copy, upgrade track and target. Review known material and QP requirements, source and gaps. Resource planning reuses that result and signals the absence of verified drop samples. An explicit action can fetch costs for an eligible pinned Atlas revision.
- **AI.** Run a deterministic account assessment and open the upgrade and replay tools from guided questions. Evidence and missing inputs accompany the assessment.
- **Settings.** Create or restore accounts, edit preferences, export backups, sync a regional catalog, seed synthetic data and view local diagnostics.

## Audience and visual system

Design for Masters on iPhone and desktop. The main workflow is to inspect account facts, decide on a quest or upgrade goal, review evidence, and act in the game independently. Use ivory text, muted gold for primary actions, violet for evidence and mana blue for gauge and focus. Pair color with text and icons. Use original class heraldry and clearly labeled synthetic placeholders while image distribution rights are under review.

On mobile use a five-tab bar, safe-area padding, touch-friendly controls, and one key action per screen. Desktop uses persistent navigation and side-by-side comparisons. Preserve state when detail views close. Put long IDs and version references behind an accessible copy control. The information needed to trust a result must remain visible without a tooltip.

## Information architecture

| Area | Main destination | Responsibilities and data |
| --- | --- | --- |
| Command Center | Home | Account region, verification readiness, missing facts and snapshot age. Read account readiness and local plans. |
| My Chaldea | Roster | Search owned UUIDs, preserve distinct copies, edit account facts, inspect Class Score and review scans. |
| Tactical Operations | Operations | Select pinned quest and phase, review assumptions, compare ranks and inspect turn-by-turn results. |
| Servant Development | Progress | Select owned copy, role, objective, target and progression track. Display costs and missing transitions. |
| Resource Operations | Progress, linked from Operations | Rank AP per expected material and expose sample, event, accessibility and uncertainty. |
| Future Intelligence | Home, linked from Progress | Reveal JP differences after explicit spoiler opt-in. Display evidence and unknown NA release dates. |
| Intelligence Assistant | AI | Review a structured goal, route to tools and explain referenced evidence and alternatives. |

## Journeys

- **First setup.** Choose NA or JP, configure local storage, inspect snapshots and select live sync or offline import. Show revision and age. Use original synthetic data for the tutorial, then create a profile and add the first owned copy by catalog ID.
- **Capture and correct.** Choose the owned copy, select a local clip, crop to the level and review observed frames. Present current evidence beside the draft. Require confirmation before replacing a different confirmed value and preserve the draft if the account changed during review.
- **Plan a quest.** Choose snapshot, phase, objective and builds. Review start gauge, effective modifiers, selected equipment, missing inputs and unsupported effects. Confirm access and conditions. Compare feasible teams and open replay details with exact gauge and damage/refund ranges.
- **Develop a Servant.** Select a role and explicit target with its reason. Show confirmed starting state, required costs and any gap. Link material requirements to the farming view without losing the target selection.
- **Ask for guidance.** Translate a goal into a reviewable typed request, invoke internal tools and display claims with evidence references. Offer a deterministic explanation when the provider is unavailable.
- **Inspect JP differences.** Respect spoiler preference across routes, searches and caches. Require an explicit setting change before displaying differences for an NA account.

## Components and states

- **Evidence row** displays value, confirmation status, snapshot, source and optional observation time. Unknown, optional and confirmed zero have distinct presentations.
- **Snapshot selector** queries one region at a time, prevents mismatched references and offers offline archive restoration.
- **Roster card** uses the owned UUID, separates catalog metadata from account evidence and supports keyboard selection. Identical artwork does not determine identity.
- **Rotation step** renders actor, turn, action, exact gauge and outcome. It receives engine results for damage, cooldown and refund.
- **Comparison and uncertainty panels** display engine-ranked teams and sampling statistics with explicit missing-data, infeasible, incomplete-search and unsupported states.
- **Loading** keeps context with a stale marker. **Empty** points to one relevant action. **Error** keeps edits and exposes an actionable reason. **Unsupported** lists effects the model cannot reproduce. **Offline** identifies archived snapshots and source coverage.

## Implementation boundary

The React and TypeScript console consumes the versioned contract from the same origin as Python. Browser tests cover the integrated synthetic journey at desktop and iPhone viewport dimensions using Chrome. On-device Safari, full accessibility evaluation, PWA installation, LAN access, scan review, cross-region comparison, live quest selection and Resource Operations remain open.

See [API contracts](../architecture/API_CONTRACTS.md) and [current workflows](../development/verified-workflow.md).

## Unified collection and dossier navigation

The Servant and Craft Essence archives are public navigation entries. My Chaldea provides owned records and a separate scanner recovery review. Its gallery and compact list retain account-scoped filters, order and scroll when users return from a dossier. Keep UUIDs in evidence views.

Owned Servants use the catalog hero, appearance selector, facts and artwork alongside an inline My Spirit Origin panel. Apparent ascension is a viewing preference. The panel displays account ascension, progression, skills and evidence separately.

The Craft Essence dossier uses the complete local card image in its native proportions and includes category effects, development ranges, lore and source. When a user owns a copy, the same dossier shows the selected copy's development and editing controls. Missing art uses a labeled fallback. Gifts and enhancement materials have explicit archive categories.
