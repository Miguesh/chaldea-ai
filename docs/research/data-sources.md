# Game data sources

Atlas Academy is the active opt-in provider for basic Servant and Craft Essence indexes. The adapter reads the documented regional exports and checks the provider revision on both sides of each fetch. An Atlas API entity ID becomes the catalog ID. The regional snapshot ID includes a hash of the revision and normalized content, and SQLite retains the first retrieval timestamp for the snapshot. The same service can normalize ascension, active skill, and Append Skill costs from a single Nice Servant endpoint while the pinned revision is current. [Atlas Academy API documentation](https://api.atlasacademy.io/docs)

Official FGO announcements can establish release and event facts. Community farming statistics can contribute sampled drop estimates with sample size and uncertainty. Japanese strategy guides and the Chaldea and Laplace projects are research references to evaluate for technical ideas and verified cases.

The Atlas API source repository identifies its code license as AGPL-3.0. Its public API documentation identifies exports for indexing. Treat the rights to game data and media separately from the API code license. The app installs retrieved records locally. Structural Advanced Quest files and reviewed combat profiles are installed separately from the source tree. Share a local backup containing third-party records only when authorized to distribute the included data. [Atlas Academy API source repository](https://github.com/atlasacademy/fgo-game-data-api)

## Archive and supported families

For an account database called chaldea.sqlite3, the sidecar is chaldea.sqlite3.atlas.sqlite3 in the same directory. Each batch stores original response bytes, regional before/after revision evidence, UTC retrieval time, dataset families, source URLs and source IDs. SHA-256 deduplicates raw payloads. The manifest records schema and normalization version 1 and has its own checked digest. The archive is append-only through the application. Revision drift, incompatible schema, missing required families and altered digests prevent offline normalization.

Supported families are the two basic catalog indexes, a Nice Servant with costs and variants, Nice Equip attack-growth and cost evidence, one Nice Quest phase, Nice Item and the class, attribute, card and constant tables. A Servant's mechanics and cost flows share the same archived detail batch.

Live inspection confirmed nested class and attribute maps in per-mille units, class attack factors, NP card values, variant arrays with strength conditions, quest stages with enemy HP and server refund, and regional opening and closing timestamps. A raw availability condition may still require the user to confirm quest access. Missing operands never inherit defaults from the other region.

Capture is explicit, with no background refresh. Keep historical inputs as long as needed to reproduce reports. The sidecar is independent of account-export v1. Archive and verify it before manual cleanup or disk relocation. SQLite integrity and payload hashes establish reproducible bytes and detect corruption. The publisher remains the source of its data claims. See [archive decision](../architecture/decisions/0011-atlas-archive.md).

## Console provenance and gaps

Home lists available snapshots with their declared region and source. Roster copies keep the exact regional snapshot reference independently of newer catalog synchronization. Progress defaults to archived material data, provides source references and reports missing inputs or transitions. A separate opt-in can fetch matching details when the provider still publishes the pinned revision. Operations expects archived quest, mechanics and build definitions for source-backed offline scenarios.

The synthetic NA catalog and authored encounter are explicitly labeled. Demo material costs, drop samples and battle bounds are development fixtures. An authorized real drop provider and real gameplay traces remain pending. Keep any future drop samples scoped to region, quest phase, access gates and event window. Record usage rights, observation method, denominator, freshness and uncertainty before adding a provider.
