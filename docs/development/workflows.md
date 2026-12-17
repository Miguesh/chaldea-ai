# Catalog, scanning and strategy workflows

Run these commands from the repository root with CPython 3.12 and uv. Replace uppercase placeholders with IDs printed by the relevant commands. `--db PATH` goes before the command group when using another database.

```console
uv sync --locked
uv run python -m chaldea_ai db init
uv run python -m chaldea_ai --help
```

`db init` upgrades an existing Phase 0 database to schema 2. Account backups from schema 1 remain readable.

## Synthetic walkthrough

```console
uv run python -m chaldea_ai catalog seed-demo --region NA
uv run python -m chaldea_ai account create --name "Demo Master" --region NA
uv run python -m chaldea_ai account edit ACCOUNT_ID --team-cost 30 --objective "Practice three waves"
uv run python -m chaldea_ai servant add ACCOUNT_ID --catalog-id demo-servant-001 --snapshot synthetic-v1 --level 30
uv run python -m chaldea_ai servant edit ACCOUNT_ID SERVANT_ID --np-level 1
uv run python -m chaldea_ai essence add ACCOUNT_ID --catalog-id demo-essence-001 --snapshot synthetic-v1
uv run python -m chaldea_ai strategy demo-data --output .chaldea/demo-planning.json
uv run python -m chaldea_ai strategy np --region NA --np-level 1 --gauge 100
uv run python -m chaldea_ai strategy plan ACCOUNT_ID .chaldea/demo-planning.json demo-field
uv run python -m chaldea_ai strategy farm ACCOUNT_ID .chaldea/demo-planning.json demo-stone --accessible demo-field
uv run python -m chaldea_ai strategy nurture ACCOUNT_ID .chaldea/demo-planning.json --servant SERVANT_ID --track level --target 32
uv run python -m chaldea_ai account dashboard ACCOUNT_ID --output .chaldea/demo-roster.html
```

Open `.chaldea/demo-roster.html` locally to search and filter owned copies. The dashboard is a read-only export and contains private roster data. File output commands require an unused filename.

To record other fields, use `servant edit --help`, `essence edit --help`, or `account edit --help`. To update a single skill use `servant set-skill ACCOUNT_ID SERVANT_ID SKILL_ID --level 3`. Use `--append --locked` for a confirmed locked Append Skill. Use `account class-score ACCOUNT_ID CLASS_ID EFFECT_ID --unit percent --value 3` to enter one accumulated effect. Omitting `--value` records an unknown effect.

## Atlas catalog and materials

```console
uv run python -m chaldea_ai catalog sync-atlas --region NA
uv run python -m chaldea_ai catalog sync-atlas --region JP
uv run python -m chaldea_ai catalog snapshots --region NA
uv run python -m chaldea_ai catalog search --region NA --snapshot NA_SNAPSHOT --kind servant --name SEARCH_TEXT
uv run python -m chaldea_ai servant add ACCOUNT_ID --catalog-id ATLAS_ID --snapshot NA_SNAPSHOT
uv run python -m chaldea_ai servant edit ACCOUNT_ID SERVANT_ID --ascension 0
uv run python -m chaldea_ai strategy atlas-upgrades ACCOUNT_ID SERVANT_ID --output .chaldea/atlas-costs.json
uv run python -m chaldea_ai strategy nurture ACCOUNT_ID .chaldea/atlas-costs.json --servant SERVANT_ID --track ascension --target 1
```

Use the returned Atlas entity ID for `--catalog-id`. The collection number is a display reference. A repeat import of the same normalized revision preserves the original retrieval timestamp. Capture a Servant's first detail response while its pinned upstream revision is current. Captured details or saved planning files remain usable offline for that snapshot. Atlas uses skill slots like `skill:1` and Append Skill slots like `append:100`. Set the owned skill progress with the corresponding slot ID before calculating a target.

For a NA account that opts in to spoilers with `account edit ACCOUNT_ID --spoilers show`, run `strategy jp-differences ACCOUNT_ID --na NA_SNAPSHOT --jp JP_SNAPSHOT`. Results state which entries occur in the JP snapshot only. NA timing remains unknown and the account region stays NA.

## Review a video reading

Install FFmpeg and Tesseract with English language data. Record an existing Servant's detail screen with the current level displayed continuously. Choose a normalized crop containing just the level digits. For example `0.30,0.20,0.10,0.07` means 30% across and 20% down with width 10% and height 7% of that recording. The correct crop depends on the video.

```console
uv run python -m chaldea_ai scan capture ACCOUNT_ID SERVANT_ID recording.mov --crop 0.30,0.20,0.10,0.07
uv run python -m chaldea_ai scan show ACCOUNT_ID SCAN_ID
uv run python -m chaldea_ai scan apply ACCOUNT_ID SCAN_ID
uv run python -m chaldea_ai scan apply ACCOUNT_ID OTHER_SCAN_ID --level 60 --replace-confirmed
```

Each scan targets the chosen owned ID. It cannot discover or merge duplicate copies. Inconsistent or low-confidence readings can be corrected with `--level`, and `scan dismiss` leaves the roster alone. Replacement of a different confirmed level requires `--replace-confirmed` and fails if the level changed after capture. Temporary frames are removed after extraction. The database keeps sampled observations and review state.

Evaluate authorized clips with `scan evaluate PATH.csv`. Relative video paths are interpreted from the CSV directory.

```csv
video,level,crop
level-30.mov,30,"0.30,0.20,0.10,0.07"
level-80.mp4,80,"0.28,0.19,0.11,0.07"
```

## Planning evidence

Generate the version 1 synthetic example with `strategy demo-data` to inspect the input structure. A planning input carries a region, snapshot ID, origin, and `scope`. Use `synthetic` for the demo, `user-supplied` for authorized measured scenarios and samples, and `atlas-academy` for provider-generated upgrade-only files. Record evidence or experiment references in the source fields. Inputs and reports carry a file hash for traceability.

- Upgrade transitions advance a single level for a track such as `level`, `ascension`, `skill:ID`, or `append:ID`. Missing starting progress or a missing transition yields an unknown total. Costs describe requirements independent of owned material balances.
- Farming estimates use `total_drops / runs` for the sample mean. AP per item is an estimate derived from that mean. A 95% Wilson interval for the chance of at least one drop requires a declared independent-run sample. When access is unprovided it stays unknown. Supply `--accessible QUEST_ID` repeatedly to filter to accessible quests.
- NA replay builds must match a confirmed owned level and NP level in the pinned release. Supply wave HP, a lower bound on damage for every enemy, and a lower bound on refund under the stated build. Only self-charge and full-wave NP clears are modeled. Real damage, equipment effects and quest-specific mechanics require additional evidence. The ranking favors fewer actions, then lower team cost. A rank is conditional on the scenario inputs, and `search_complete` exposes a work budget limit.
- Use `--ollama-model MODEL` with `strategy plan` to optionally send anonymous facts to a local Ollama server at `127.0.0.1:11434`. The app checks that the result only orders the same facts. Model failure leaves the deterministic explanation available. [Ollama chat endpoint](https://docs.ollama.com/api/chat)
