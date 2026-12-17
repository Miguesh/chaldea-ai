# Install Advanced Quest data locally

Harbor Relay and the synthetic demo roster run without downloads. To use the NA Atlas catalog, explicitly install it in the local library.

```sh
docker compose exec -T console chaldea catalog atlas-exports
docker compose exec -T console chaldea catalog atlas-quests --fetch
docker compose exec -T console chaldea catalog atlas-quests
```

Use the same Compose project name and environment file as at startup. For a native checkout use the same `chaldea catalog` commands via `uv run --locked`. The data directory is configured by `CHALDEA_ATLAS_ROOT`. Its default is `data/atlas/NA` in a native checkout and `/state/atlas/NA` in Docker. The container keeps it in the `console-state` volume.

## What each installation enables

| Data | Installation | Result |
| --- | --- | --- |
| NA catalog and quest index | `catalog atlas-exports` | Names, roster data and the list of quests available at the installed revision |
| Phase structure and class table | `catalog atlas-quests --fetch` | Waves, enemy facts and NP comparisons. The fetch records the default Atlas encounter variant and SHA-256 of each phase response. |
| Reviewed combat profiles | Import authorized local profile JSON alongside the matching manifest | Turn simulation for phases with a matching digest |

The phase fetch checks that Atlas reports the same NA revision as the installed catalog before downloading, then checks it again at the end. A failed fetch leaves the last installed quest data in place. The status command reports structural phases, playable phases and any local profiles that no longer match the installed phase digests. The engine does not infer checked encounter behavior from a raw phase download.

## Import an existing reviewed dataset

For a native installation, extract your authorized files to a local directory and run:

```sh
uv run --locked chaldea catalog atlas-quests --manifest path/to/atlas-quest-manifest.json --profiles path/to/atlas-quest-profiles.json
```

For Docker, copy both files into the volume before importing them.

```sh
docker compose cp ./atlas-quest-manifest.json console:/state/atlas-quest-manifest.json
docker compose cp ./atlas-quest-profiles.json console:/state/atlas-quest-profiles.json
docker compose exec -T console chaldea catalog atlas-quests \
  --manifest /state/atlas-quest-manifest.json --profiles /state/atlas-quest-profiles.json
```

The loader validates all supplied files before installing them and matches each combat profile to a phase by quest ID, phase number and SHA-256. A new Atlas fetch can change phase digests even when quest IDs stay the same. Earlier profiles are retained on disk and are skipped for incompatible phases. The index and roster are read from the installed NA catalog, and structural and combat evidence have their own revision.

The structural manifest contains an NA provider revision, the class table and phase records. Its schema is defined in [advanced_quest_manifest.py](../../src/chaldea_ai/infrastructure/advanced_quest_manifest.py). The combat profile file contains a revisioned collection of encounter definitions with the matched phase digest. Its schema is defined in [atlas_quest_data.py](../../src/chaldea_ai/infrastructure/atlas_quest_data.py). The installer accepts data objects and supported effects. Treat these files as local data and keep copies separate from account databases and recorded replays.

To try the current Atlas index with fictional ownership, optionally run `docker compose exec -T console python scripts/setup-demo.py --atlas` and select **Demo Advanced Quests**. This profile is separate from **Synthetic Demo**. Real and synthetic accounts have different snapshot identities.

[Atlas Academy API documentation](https://api.atlasacademy.io/docs)
