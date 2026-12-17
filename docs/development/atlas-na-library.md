# Atlas Academy NA data library

CHALDE.AI uses the hosted Atlas Academy API for the North American data library. The Atlas GitHub repository publishes the API server code under AGPL-3.0. Its self-hosted setup also requires regional game data, PostgreSQL and Redis. The public game-data exports and the referenced artwork and audio have their own provenance. The loopback gallery displays downloaded NA portraits and Saint Graphs for the installed revision. Curated standing figures use the approved import workflow. [Atlas source and setup](https://github.com/atlasacademy/fgo-game-data-api) · [Atlas license](https://github.com/atlasacademy/fgo-game-data-api/blob/master/LICENSE) · [Gallery artwork workflow](../research/artwork-assets.md)

## Sources

The refresh service reads the NA hash and timestamp from [Atlas revision info](https://api.atlasacademy.io/info). The [API documentation](https://api.atlasacademy.io/docs), [OpenAPI schema](https://api.atlasacademy.io/openapi.json), and [Atlas DB viewer](https://apps.atlasacademy.io/db/) provide the source definitions and public views. The export list below matches the source registry in `chaldea_ai.infrastructure.atlas_exports`.

| Export | Purpose |
| --- | --- |
| [NA Servant](https://api.atlasacademy.io/export/NA/nice_servant.json) | Servant records, skills, ascensions, and gallery asset references |
| [NA Servant with lore](https://api.atlasacademy.io/export/NA/nice_servant_lore.json) | Servant profile text, credits, and voice references |
| [NA Craft Essence](https://api.atlasacademy.io/export/NA/nice_equip.json) | Equipment records, effects, card art and thumbnails |
| [NA Craft Essence with lore](https://api.atlasacademy.io/export/NA/nice_equip_lore.json) | Equipment profiles and credits |
| [NA War](https://api.atlasacademy.io/export/NA/nice_war.json) | Story and quest areas, stage records, maps and banners |
| [NA Event](https://api.atlasacademy.io/export/NA/nice_event.json) | Events, reward and mission metadata, released banners |
| [NA Command Code](https://api.atlasacademy.io/export/NA/nice_command_code.json) | Command Codes, effects and art |
| [NA Material and Item](https://api.atlasacademy.io/export/NA/nice_item.json) | The shared export for both labels, with item and material icons |
| [NA Mystic Code](https://api.atlasacademy.io/export/NA/nice_mystic_code.json) | Mystic Codes, skills, and Master outfit art |
| [NA Master Mission](https://api.atlasacademy.io/export/NA/nice_master_mission.json) | Mission schedules, requirements and rewards |
| [NA Illustrator](https://api.atlasacademy.io/export/NA/nice_illustrator.json) | Illustrator names and IDs |
| [NA Voice Actor](https://api.atlasacademy.io/export/NA/nice_cv.json) | Voice actor names and IDs |
| [NA BGM](https://api.atlasacademy.io/export/NA/nice_bgm.json) | Track metadata and released music references |
| [NA Asset Storage](https://api.atlasacademy.io/export/NA/asset_storage.json) | Internal bundle IDs, paths, byte sizes and CRCs |

The optional media download follows the public HTTPS URLs supplied by these exports under `https://static.atlasacademy.io/NA/`. Its inputs include Servant gallery artwork, Craft Essences, Command Codes, Mystic Codes, items, skill and buff icons, map overviews, released event banners and released BGM. Asset Storage is kept as bundle metadata. Voice-line and script references remain in the original JSON. The approved import continues to use its own manifest, reviewed figure layouts and asset credits.

## Update the library

In **Settings → Atlas data library**, select **Refresh Atlas data**. The view shows the installed revision, the local inventory and all 14 sources. Open **Data sources and revision changes** to see records added, updated and removed. When the new revision references missing media, **Download pending media** retrieves those files and retains local matches. A 404 marks a URL unavailable for the installed revision. Other media failures remain pending for another attempt.

The same workflow is available from the project root.

```powershell
uv run --locked python -m chaldea_ai catalog atlas-exports --status
uv run --locked python -m chaldea_ai catalog atlas-exports
uv run --locked python -m chaldea_ai catalog atlas-exports --media
```

- The same revision uses the installed exports. A new revision checks the 14 upstream snapshots in a staging directory. Where Atlas provides an `ETag`, the next refresh can reuse a verified local response after a `304 Not Modified`. The service validates the exports, records their SHA-256 hashes and byte lengths, and checks the NA release again before installing the directory.
- Each installed revision has an `export-inventory.json` and an `exports/` directory under `data/atlas/NA/`. The update compares record IDs, or bundle paths for Asset Storage. Earlier revisions remain available on disk. A failed capture leaves the previous complete capture available.
- The update rebuilds the NA Servant gallery index from `nice_servant.json`. Account catalogs continue to use the regional snapshot controls in Settings. The new library also works before the account database is initialized.
- `media-inventory.json` tracks available files, pending URLs and source failures. Media paths are relative to `data/` and can refer to files retained in an older revision or in the first-ascension artwork directory. A URL already present on disk is reused. A new source URL is eligible for download; the inventory preserves its SHA-256 and byte length.

The loopback endpoints are `GET /api/v1/atlas/exports` and `POST /api/v1/atlas/exports/refresh`. Add `?media=true` to the POST to retrieve missing media. The POST uses the console's local write header and returns the installed revision with a `current` or `updated` outcome. The data folders are kept outside the frontend build and are ignored by Git.
