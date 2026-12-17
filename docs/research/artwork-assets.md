# Servant artwork registry and delivery

## Current status

CHALDE.AI has a local NA and JP artwork index, a Servant dossier route and a processing workflow for approved artwork. The loopback console can display the downloaded NA portraits and Saint Graphs from the local Atlas inventory. Lookup matches the region, installed Atlas revision, Servant, appearance and original Atlas URL. The same spoiler preferences govern the dossier and its image requests.

The approved artwork manifest remains the source for curated standing figures. The console uses an individual downloaded Saint Graph in the scene when a standing figure is unavailable. The local catalog folders stay private and outside the frontend build.

## Sources and eligibility

The audited source is the Atlas Nice Servant regional export. Select `normal` or `heroine` records with a positive `collectionNo` and keep identifiers and URLs in their source region. The English JP endpoint changes labels while retaining JP identity. This is the playable collection subset of the specified provider snapshots.

Base figures and cards use the named `extraAssets` families. Atlas nests figure form and multi-figure records under numeric part IDs before ascension or costume. The index retains those part IDs and counts aliases in multiple families separately. Story variants are excluded. Regional Nice exports do not provide a universal rights or release confirmation for each image. Permissioned import v2 requires the operator to establish release status separately.

Public Atlas links were checked against the provider’s JSON and OpenAPI schema. The viewer references were useful for locating the Nice exports and the distinction between cards, figure bundles and source assets. The Asset Storage lists expose bundle paths, byte sizes and CRCs. They provide no reviewed standing-figure or expression rectangles for the merged rasters. A `_merged.png` URL therefore does not identify a safe crop on its own.

[Atlas DB](https://apps.atlasacademy.io/db/) · [Atlas OpenAPI](https://api.atlasacademy.io/openapi.json) · [NA Nice export](https://api.atlasacademy.io/export/NA/nice_servant.json) · [JP Nice export](https://api.atlasacademy.io/export/JP/nice_servant.json) · [JP English export](https://api.atlasacademy.io/export/JP/nice_servant_lang_en.json) · [NA Asset Storage](https://api.atlasacademy.io/export/NA/asset_storage.json) · [JP Asset Storage](https://api.atlasacademy.io/export/JP/asset_storage.json)

[Chaldea source](https://github.com/chaldea-center/chaldea) · [Fate Holo Codex technical reference](https://github.com/EduardoFloresGuzman/fate-card-viewer-v2/blob/main/docs/atlas-academy-api-reference.md)

## Discovered coverage

| Family | NA 3f038c references | JP b1f02a references |
| --- | ---: | ---: |
| charaGraph | 1,800 | 2,053 |
| charaFigure | 1,380 | 1,578 |
| faces | 1,800 | 2,053 |
| narrowFigure | 1,800 | 2,053 |
| commands | 1,380 | 1,578 |
| status | 1,380 | 1,578 |
| charaFigureForm | 138 | 239 |
| charaFigureMulti | 34 | 44 |
| charaFigureMultiCombine | 16 | 16 |
| charaFigureMultiLimitUp | 16 | 16 |
| Total | 9,744 | 11,208 |

NA contains 420 collection records and JP contains 475. The selected raw JSON files total 115,733,774 bytes. The SQLite artwork index occupied 3,534,848 bytes after the offline rebuild. The Atlas sidecar occupied 115,879,936 bytes and passed integrity verification for two manifests and six response links. The source-raster dimensions, transparency, storage and rendered quality of official images remain unmeasured. This run held zero official images locally.

The local registry preserves region, entity ID, collection number, revision, family, appearance, part, actual source URL and reference-only and unverified status. The private processing register adds operator-reviewed rights, approved provenance, source digest, dimensions, alpha bounds, stored paths, byte sizes and transformation history for each processed asset.

## Install or rebuild an index

```powershell
uv sync --locked
uv run --locked python scripts/discover_showcase_assets.py --region both --english
uv run --locked python scripts/discover_showcase_assets.py --region both --english --offline
uv run --locked python -m chaldea_ai catalog verify-archive
```

The command reads complete archived exports first and prefers matching-revision archived Servant details for artwork references where available. In an archive with only individual details, offline mode publishes a partial index. Use `--refresh` to check for a newer upstream revision and `--db PATH` to select a different account's sidecars. The default index sits beside the account and Atlas databases as `chaldea.sqlite3.artwork.sqlite3`. The command accepts the JP native export by omitting `--english`. HTTP gallery reads never retrieve Atlas data.

## Rights and approved import

The FGO fan guidelines distinguish original work from copying the game's images and icons. The official notice warns against publishing pre-release information. For official figures, Saint Graphs, portraits, costumes and icons, obtain a documented grant from the applicable rights holder or its authorized licensing representative for the exact files, territory, local display, derivative processing, caching and any intended redistribution. The official credit identifies TYPE-MOON / FGO PROJECT. Atlas API or CDN access supplies no grant for those files. No such grant was supplied for this workspace. [Official fan guidelines](https://www.fate-go.jp/guidelines/) · [Official notice on pre-release data](https://news.fate-go.jp/2021/1101mhemh/)

Use a private directory outside Git for the approval manifest and originals. The previous v1 local file format is still accepted. Prefer v2 with an explicit `released_confirmed` boolean per entry. The global `rights_confirmed` boolean and each asset’s `rights_reference` and `credit` are required. Record the actual grant and its scope in the private evidence.

For a local file, supply `file` from the manifest directory. For a remote reference, supply `source_url` instead and use `--allow-remote`. Remote imports require v2, the exact regional URL in the installed registry, and the claimed family, variant and part to match it. They use bounded HTTPS requests to the recognized Atlas hosts and reject redirects. Each file is capped at 12 MB and 24 million pixels, and only static PNG, JPEG, WebP and AVIF are supported.

An entry includes `region`, `catalogId`, `kind`, `variant`, `credit` and `rights_reference`. Use `figure` for standing artwork and `card` for Saint Graphs. `portrait`, `command` and `status` are distinct kinds. Secondary local asset kinds include `class`, `skill`, `material` and `craft-essence`. `part` identifies a source figure form if applicable. For a merged figure, supply an independently reviewed `layout.figure` and any `layout.expressions` rectangles. The coordinate order is left, top, right, bottom in pixels after orientation correction.

```powershell
uv run --locked python scripts/stage_showcase_art.py C:\private\artwork.json
uv run --locked python scripts/stage_showcase_art.py C:\private\remote-artwork.json --allow-remote
npm.cmd --prefix frontend run build
```

The processor checks image bounds, splits reviewed expressions, trims transparent standing figures, preserves aspect ratio, and generates WebP up to 1,800 pixels plus a thumbnail up to 360 pixels on the longest edge. It keeps original bytes, expression tiles and the processing register in a private `.artwork-originals` directory. Only derivatives and public credit go into the existing ignored publication directory. Images use hash URLs and a private cache of up to 24 hours. An empty approved manifest removes published derivatives on the next build. Clear browser caches when a grant requires immediate withdrawal from devices. Private originals are retained for provenance and managed under the grant.

## Browser behavior

`#servants` lists 18 searchable regional catalog entries per page. A dossier opens at `#servants/NA/800100` for Mash, for example. The three dedicated themes remain available. Other Servants use a class-tinted fallback. NA dossiers show all indexed ascensions and open on the highest one. JP dossiers and costume variants follow the profile’s spoiler preference. A JP profile can browse JP, and an NA profile can do so after enabling regional spoilers.

The hero uses the selected appearance’s standing figure or Saint Graph when available. The dossier switches ascensions, costumes and approved figure forms independently of owned progression. The Saint Graph gallery displays the available cards as thumbnails and opens the selected card at full size. Gallery images load on demand. Scene positioning is configured per featured theme with defaults for the rest.

The Showpage also links to the Servant's Image Assets tab on Atlas Academy. This opens the original gallery in a new tab and may show later appearances. CHALDE.AI makes no artwork request to Atlas while displaying this link.

## Verification and measured sizes

- The Chrome captures show the live local index and the real catalog records for Morgan, Altria Caster, Oberon, Mash Kyrielight and Altria Pendragon at 1440 × 960 and 390 × 844. Twelve captures are under `frontend/.playwright-artifacts/artwork-registry/`. The observed pages made zero off-origin requests and showed the original scene while approved art was absent.
- Automated browser tests staged original test geometry through the actual pipeline on both viewports. They exercised containment, reduced motion, highest approved standing figure, distinct final illustration, costume switching, failed image fallback and unchanged owned progression.
- A synthetic source sheet measured 220 × 120 pixels and 661 bytes. Its alpha-trimmed 50 × 80 figure and thumbnail each measured 164 bytes as WebP. Its separate 40 × 50 expression tile measured 86 bytes. These are test measurements and indicate neither the size nor crop of official files.
- In a warmed loopback run, an 18-row NA catalog request returned 3,995 bytes with a median of 2.93 ms. Morgan’s guest dossier returned 1,593 bytes with a median of 2.12 ms. Each measure used seven requests after one warmup. This is local metadata latency, excluding approved image downloads and rendering.
