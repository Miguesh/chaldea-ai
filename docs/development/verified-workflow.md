# Reproduce Atlas evidence and run a formula-backed assessment

Initialize the normal account database. Explicit live Atlas commands write into a sidecar next to the selected database. Replace SNAPSHOT with the ID returned by the catalog sync.

```console
uv sync --locked
uv run python -m chaldea_ai db init
uv run python -m chaldea_ai catalog sync-atlas --region NA
uv run python -m chaldea_ai catalog evidence --region NA --snapshot SNAPSHOT --rules
uv run python -m chaldea_ai catalog evidence --region NA --snapshot SNAPSHOT --quest QUEST_ID --phase 1
uv run python -m chaldea_ai catalog evidence --region NA --snapshot SNAPSHOT --servant ATLAS_ID
uv run python -m chaldea_ai catalog verify-archive
uv run python -m chaldea_ai catalog sync-atlas --region NA --offline-snapshot SNAPSHOT
```

Use the evidence command with --materials or --essence ATLAS_ID for the other normalized families. Add --offline to force archive-only access. The upgrade export also accepts --offline. If an archive family is missing and the provider has changed revision, obtain evidence under a new snapshot and preserve older evidence for existing calculations. The sidecar has a name ending in .atlas.sqlite3. Copy it and the account database separately with CHALDE.AI closed for a full local backup.

## Prepare an account and scenario

Record the owned Servant's level, ATK before equipment, and NP level. Record the confirmed team cost limit. A plain self-charge requires a confirmed active skill level by slot, such as 1. The archive provides variant ID, charge values and cooldowns. Equipment needs a specific owned UUID, confirmed level and limit break, and archived growth and cap tables. The current formula supports standard Craft Essences without effects. A strengthened variant with a quest condition requires a confirmed strengthening entry keyed as quest:ID or quest:ID:PHASE through the account data contract.

Review the phase, access, enemy configuration, starting gauge and each effective modifier. A zero modifier is an assertion backed by that review. If a buff, enemy behavior, Class Score effect or equipment effect is unresolved, declare it in conditions.unsupported. An external support or Mystic Code condition yields an unsupported-mechanics response.

Example request shape for one wave and one enemy. Fill in actual IDs and reviewed inputs. Provide one inner array of modifiers per wave, in enemy order.

```json
{
  "version": 1,
  "region": "NA",
  "snapshot_id": "atlas-v1-EXAMPLE",
  "quest_id": 12345,
  "phase": 1,
  "team_size": 1,
  "source": "Local review of the quest, gauge and effective modifiers",
  "conditions": {"quest_access_confirmed": true, "effects_reviewed": true, "unsupported": []},
  "builds": [{
    "servant_id": "00000000-0000-0000-0000-000000000001",
    "np_variant_id": 12345,
    "starting_charge": 100,
    "charge_skill_id": null,
    "essence_id": null,
    "modifiers": [[{
      "card_damage": 0, "card_refund": 0, "attack": 0, "defense": 0, "power": 0,
      "np_damage": 0, "refund": 0, "special_defense": 0, "flat_damage": 0,
      "target_flat_damage": 0
    }]]
  }]
}
```

Modifiers are in parts per thousand except flat damage in points. Starting charge is an integer percent. Exact replay gauge and refund ranges use hundredths of a percent.

```console
uv run python -m chaldea_ai strategy verified-plan ACCOUNT_ID scenario.json --objective minimum-actions
```

By default the request runs offline. Add --fetch to retrieve missing evidence if Atlas still serves the pinned revision. The report returns input hash, mechanics version, evidence URLs and hashes, phase, conditions, candidate damage/refund ranges and each feasible rank's replay. An incomplete search can contain validated plans. Proven infeasibility applies to the supplied model and candidates. Use strategy plan for older files with user-supplied bounds.

## Typed guidance

```json
{"version": 1, "goal": "account"}
```

```console
uv run python -m chaldea_ai strategy advise ACCOUNT_ID request.json
```

Other goals are team with quest_id, farm with material_id, and development with track and target. Provide a pinned planning file with --data for those goals. Development accepts a focus with role and target_provenance. The result identifies the tool and includes references for structured numerical claims.
