# Versioned local API and presentation contract

The first v0.4.0 slice serves the installed console and the implemented `/api/v1` routes from the same loopback origin. The [architecture decision](decisions/0013-local-browser-console.md) records the boundaries. Retrieve the running OpenAPI schema at `/api/v1/openapi.json`.

## Implemented routes

All paths in this table are relative to `/api/v1`. Account and owned IDs are UUIDs. Account exports and verified planning inputs are separately versioned.

### Private account vision and story

| Method | Path | Result |
| --- | --- | --- |
| GET | `/accounts/{id}/vision/recordings` | Approved local folder discovery with opaque IDs and filename hints |
| POST | `/accounts/{id}/vision/jobs` | Start analysis using `recording_ids` and optional `calibration_ids` |
| GET | `/accounts/{id}/vision/jobs/latest` | Reopen the most recent stored job for this account |
| GET | `/accounts/{id}/vision/jobs/{job}` | Report the stage and actual processed frames |
| POST | `/accounts/{id}/vision/jobs/{job}/cancel` | Request cancellation and retain completed per-file work |
| GET | `/accounts/{id}/vision/jobs/{job}/review` | Copy proposals, source summaries, field conflicts and `roster_revision` |
| GET | `/accounts/{id}/vision/jobs/{job}/crop/{crop}` | Private same-origin PNG evidence with `Cache-Control: no-store` |
| GET | `/accounts/{id}/vision/jobs/{job}/attributes` | Draft missing attributes of uniquely matched owned Servants, with coverage and disagreements. Set `stats_only=true` for missing and differing HP or ATK from the job's crop-linked visual review. |
| GET | `/accounts/{id}/vision/jobs/{job}/missing-copies` | Read-only draft of separately reviewed Servant copies with exact evidence and no corresponding owned copy. Use the existing preview and confirmation to import the selection. |
| GET | `/accounts/{id}/vision/jobs/{job}/identities` | Search the pinned catalog by `kind` and `name` for corrections |
| GET, POST | `/accounts/{id}/vision/jobs/{job}/outfits` | Review locally matched outfits or explicitly save a capability and optional level |
| POST | `/accounts/{id}/vision/jobs/{job}/preview` | Read-only import plan and approval token for exactly `choices` and `roster_revision` |
| POST | `/accounts/{id}/vision/jobs/{job}/confirm` | Apply the previewed choices transactionally with the same inputs and `approval` |
| GET, PATCH | `/accounts/{id}/story` | Regional chapter map and selective updates to chapter states, Master Level and party cost |
| GET | `/accounts/{id}/story/{chapter}/art` | Installed banner for a chapter present in the account’s regional map |

The request headers, 8 MB JSON body limit and loopback boundary also apply here. Media inputs use discovered local file IDs. Confirmation is scoped to the account, job, proposed payload and snapshot of the current roster. Reloading the server requires a fresh preview token. The profile’s additive `story_chapters`, `master_level` and `mystic_codes` fields are optional for historical v1 backups.

### Account, gallery and intelligence

| Method | Path | Result |
| --- | --- | --- |
| GET | `/system` | Version, schema state, regional snapshots and engine capabilities |
| POST | `/system/initialize` | Explicit database initialization and readiness |
| GET, POST | `/accounts` | Profiles or newly created profile |
| GET, PATCH | `/accounts/{id}` | Account with owned copies, catalog entries, Class Score and pending scan count, or updates to profile fields |
| GET | `/accounts/{id}/backup` | JSON v1 backup |
| POST | `/accounts/restore` | Restore a JSON v1 document |
| POST | `/accounts/{id}/servants`, `/accounts/{id}/essences` | Create a distinct owned copy |
| PATCH, DELETE | `/accounts/{id}/servants/{owned_id}`, `/accounts/{id}/essences/{owned_id}` | Edit or remove the account's copy |
| PUT | `/accounts/{id}/servants/{owned_id}/skill`, `/accounts/{id}/class-score` | Manual skill or Class Score evidence |
| GET | `/catalog/{region}/snapshots` | Regional catalog and source revision metadata |
| GET | `/catalog/{region}/entries` | Catalog entries for a required `snapshot`, with optional `kind`, `name`, `offset` and `limit` |
| GET | `/gallery/{region}/servants` | Paged read-only artwork catalog and class facets. Supports `name`, `class_name`, `rarity`, `ownership`, `sort`, `offset` and `limit`. Ownership filters require `account_id`. |
| GET | `/gallery/{region}/servants/{catalog_id}` | Regional dossier, archived presentation facts and artwork references. NA includes all ascensions. Costumes and later JP appearances follow profile spoiler settings. |
| GET | `/gallery/NA/servants/{catalog_id}/art/{kind}/{variant}` | A recorded portrait, Saint Graph, command portrait, skill icon or development material PNG from the installed revision, served on the loopback console |
| GET | `/gallery/NA/essences/{catalog_id}/art` | A locally saved equip portrait matched to the pinned NA Craft Essence export |
| POST | `/catalog/{region}/demo`, `/catalog/{region}/sync` | Explicit synthetic seed or live regional Atlas capture |
| GET | `/atlas/exports` | Local NA export revision, source links, revision changes and media counts |
| POST | `/atlas/exports/refresh` | Check for and install a complete NA export revision. Optional `media=true` downloads missing media. |
| POST | `/accounts/{id}/development` | Material plan and gaps for an owned copy, track and target |
| POST | `/accounts/{id}/operations/demo` | Capped synthetic search and deterministic replay |
| POST | `/accounts/{id}/operations/verified` | Offline assessment of a supplied `VerifiedScenario` v1 |
| GET | `/accounts/{id}/operations/advanced-quests` | Released battle phases, quest restrictions and simulation coverage |
| GET | `/accounts/{id}/operations/advanced-quests/{quest_id}/{phase}` | Reviewed class and defeat rules where available, with evidence for all owned Servant copies |
| GET | `/accounts/{id}/operations/advanced-quests/{quest_id}/{phase}/evidence` | Archived wave structure, enemy records and Atlas provenance with the encounter hash |
| GET | `/accounts/{id}/operations/advanced-quests/{quest_id}/{phase}/benchmark` | Independent single-target and area NP damage estimates based on archived enemy stats |
| GET | `/accounts/{id}/operations/advanced-quests/{quest_id}/{phase}/simulation` | Owned roster, equipment, offensive strategies and combat trials for modeled phases |
| GET | `/accounts/{id}/operations/advanced-quests/{quest_id}/{phase}/refinement` | Bounded search for a winning turn sequence, verified by replay before return |
| POST | `/accounts/{id}/operations/advanced-quests/{quest_id}/{phase}/simulation` | Read-only replay with an owned frontline, commands and an optional combat scenario |

Modeled phases accept one to three different Servants for an offensive replay or up to
six for a combat replay. Use owned `servant` and optional owned `essence` UUIDs in
`team`. The first three entries start in front. Reserves enter in order when a
frontline position opens. Pass one to twenty `turns`. Each turn selects a living
enemy `target` by one-based slot, `skills` with a zero-based party `actor`, skill
`slot` and optional ally `recipient`, and zero-based `spells` and `nps` in
execution order. Party indices stay stable when reserves enter.
The scenario's `spells` budget is 0–3. The `policy` values are `early` and `skip`.
The `roll` values are `low` and `high`. A `combat` object enables enemy action and survival
simulation using a hand `seed` and `targeting` pattern of `spread` or `focus`. In this mode
a turn can use `healing_spells` with zero-based living ally positions. Each spell restores
HP to full and uses one command spell from the same budget as NP charge. In this mode
a turn can submit an ordered `commands` list in place of `nps`. Each command has a zero-based
`actor`, `card` of `arts`, `buster`, `quick` or `np`, and optional assumed `critical`.
Reports include the drawn hand, allied and enemy HP, enemy charge, allied NP gauge,
cooldowns and active effects. Scenario traces also report current enemy identities
after transformations, finite reserves, protection stacks, completed objective chains
and the starting wave of each turn when those mechanics apply. The combat result applies
to the chosen scenario. The
older offensive replay keeps unresolved enemy rounds and remains compatible with existing clients.
Each frame includes `reserve_positions`, the party indices still waiting after the
turn. A `break-bar` event records the next HP bar when a scripted enemy changes form.
Submitted and archived turn sequences can contain up to 64 turns. Quest-specific
turn limits continue to apply.

The Advanced Quest index identifies the dataset as \`atlas\` or \`synthetic\`. Harbor
Relay uses a synthetic roster and fixed demo combat values. Atlas structure and
combat profiles are installed locally. A compatible combat profile must match
the saved phase digest. [Install local quest data](../development/atlas-advanced-quests.md).

The Advanced Quest simulation and refinement routes accept `?profile=saved` or
`?profile=projected`. API clients default to saved data. The console selects
projected and uses the same profile for replay submissions. Projected entries
include effective level, ATK, HP, NP rank, skill levels, Fou provenance and assumed
fields. The benchmark route defaults to projected and estimates precharged NP
damage against archived targets using baseline class relations.
Refinement returns a `CombatTrial` for the first reproducible clear it finds or `null`
if its search budget is exhausted without a clear.
The simulation options route accepts `prefer_recorded=true`. A clear that replays
against the selected roster is returned as `recorded_clear` with roster and equipment
options. The sampled trials are deferred in that response. A request without the flag,
or a request without a valid recorded clear, evaluates the usual alternatives.

`GET /api/v1/quest-model` returns the configured provider, model name and whether
the endpoint is external. It omits credentials. `POST /api/v1/quest-model/probe`
tests the supplied model name with a neutral prompt.
`POST /api/v1/accounts/{id}/operations/advanced-quests/{quest_id}/{phase}/analysis`
uses the selected `profile` and accepts `model`, `language` and `allow_external`.
The external provider requires explicit consent for quest requests. The response
contains a model explanation and optionally one trial that the simulator replayed.
Its `result.cleared` field is the authoritative outcome.

| POST | `/accounts/{id}/guidance` | Typed deterministic guidance |

Writes require `X-Chaldea-Request: 1`. Request bodies use `application/json` and are limited to 8,000,000 bytes. CLI clients can omit `Origin`. Clients providing it must match the request origin. The server does not enable CORS. Servant, Craft Essence and skill edits accept `expected_updated_at` to reject stale updates. Archive reads for development are offline by default. The caller can explicitly request an Atlas fetch for the pinned source revision. Verified replay always uses archived operands.

The gallery sidecar stores additive dossier facts in its existing JSON records. Run the offline discovery command to enrich an already-installed index. The gallery listing omits those details until a dossier opens. `sort` accepts `number`, `name` or `rarity`. `ownership` accepts `all`, `owned` or `unowned`. A material `variant` uses `item-ID` and a skill `variant` uses `slot-1` to `slot-3`. A resolved image must match a reference from that record and the local media inventory for the same revision.

Handled API errors include an `error` object with `code` and `message`. Typical statuses are 404 for missing owned copies, 409 for conflicts, 422 for invalid inputs and 429 for concurrent operation limits. Computed assessments can return HTTP 200 with a missing-data, unsupported or incomplete-search outcome. The replay payload uses integer basis points in the verified path. Synthetic operations retain their own scenario units and label the input scope.

Strategy reports also include `enemy_hp_by_wave`. The nested arrays carry the ordered enemy HP from the scenario used by the existing replay. The figures do not change candidate selection, search, or replay math.

## Future contract proposals

The following routes and sample envelopes document design targets beyond the implemented API. Use OpenAPI for the current field names and response shape.

| Endpoint proposal | Input | Output |
| --- | --- | --- |
| GET /api/v1/catalog/{region}/quests | Snapshot and phase | Quest and wave data with archive coverage |
| POST /api/v1/scans | Account, owned copy, crop and authorized local media reference | Scan ID and processing state |
| GET /api/v1/scans/{id} | Account, scan UUID | Observations, confidence and proposed level |
| POST /api/v1/scans/{id}/review | Review decision and correction | Review state, evidence and conflicts |
| POST /api/v1/strategies | VerifiedScenario v1, objective and budget | Ranked plans and replay traces |
| POST /api/v1/farming | Material, snapshot and access context | Samples, estimates and interval evidence |
| POST /api/v1/development | Owned copy, track, role, target and reason | Progress, materials and gaps |
| POST /api/v1/guidance | GuidanceRequest v1 and optional plan hash | Tool result, factual claims and missing inputs |
| GET /api/v1/accounts/{id}/regional-differences | NA and JP snapshot IDs | Spoiler-safe comparison |

Large jobs may return 202 plus a local job ID once cancellation and lifecycle have defined semantics. A frontend can poll or subscribe. Update requests should use conditional mutations when transport revisions exist. Error responses should omit raw media paths and malformed private field contents.

## Example response

```json
{
  "version": 1,
  "outcome": "feasible",
  "mechanics_version": "na-np-v1",
  "snapshot": {"region": "NA", "id": "atlas-v1-EXAMPLE"},
  "search": {"objective": "minimum-actions", "complete": true},
  "ranks": [{
    "team": [{"owned_id": "00000000-0000-0000-0000-000000000001", "essence_id": null}],
    "steps": [{
      "turn": 1,
      "action": "noble_phantasm",
      "gauge_before_bp": 10000,
      "gauge_after_bp": 9600,
      "minimum_damage": [12421]
    }]
  }],
  "evidence": [{"id": "rules", "region": "NA", "sha256": "EXAMPLE_SHA256"}]
}
```

```json
{
  "version": 1,
  "outcome": "missing-data",
  "issues": [{
    "code": "ACCOUNT_CONFIRMED_ATK_REQUIRED",
    "path": "builds.0.servant_id",
    "message": "Confirm Servant ATK before equipment."
  }],
  "ranks": []
}
```

Formula replay outcomes include feasible, incomplete-search, proven-infeasible-within-scope, missing-data and unsupported-mechanics. An incomplete result can contain validated ranks. Startup and integrity failures have separate machine codes. Use 404 for a missing selected object, 409 for conflicting writes, 422 for invalid requests, and a successful result envelope for a computed assessment with missing or unsupported gameplay conditions.

## Deployment review

An explicitly local loopback server is a starting option when a browser needs Python. Define origin and file-access rules before exposing it. A hosted app requires separate authentication, account isolation, data retention, browser-cache and third-party rights decisions. The current release keeps SQLite and adds no web services.

## Craft Essence gallery and recovery

The local NA archive reads the installed verified Atlas export. `GET /api/v1/gallery/NA/essences` provides `name`, `category`, `rarity`, `offset` and `limit` filters. `GET /api/v1/gallery/NA/essences/{catalog_id}` returns the effects, lore, growth tables and release provenance. It accepts an optional installed `revision`. The art endpoint accepts `purpose=thumbnail` (default) or `purpose=full`. Only the full `charaGraph` source serves full artwork. Unavailable art or revisions return 404.

`GET /api/v1/accounts/{account_id}/vision/jobs/{job_id}/essence-recovery` returns the reviewed choice set and saved-copy coverage. The existing preview and confirm endpoints validate each choice, the exact proposed fields, roster revision and signed approval. A choice updates a unique matching owned copy or explicitly adds a separately reviewed same-frame copy. Duplicate groups with unresolved saved identities require review. Derived stats are recorded with the pinned export, transcribed level and crop. A later change to the development values invalidates those calculations. No migration is required.
