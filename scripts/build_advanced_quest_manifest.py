"""Build the compact local Advanced Quest manifest from an archived Atlas batch."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from chaldea_ai.infrastructure.atlas_quest_data import phase_record

# Verified enemy sets in phases where the unqualified endpoint also offers other encounters.
_PREFERRED_ENEMY_HASH = {
    (94067301, 1): "1_0302_e7c5c9c",
    (94070703, 1): "1_2721_ba379ca",
    (94070801, 1): "1_1604_10400ad",
    (94070802, 1): "1_0108_ab1a283",
    (94071801, 1): "1_1501_1384bee",
    (94071802, 1): "1_0305_c3da67f",
    (94071803, 1): "1_0107_e6127aa",
    (94076702, 1): "1_1911_71b26a8",
    (94076703, 1): "1_0417_24d096b",
    (94082201, 1): "1_0503_68a04b6",
    (94085901, 1): "1_0503_c494db7",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    batch = json.loads((args.batch / "batch.json").read_text(encoding="utf-8"))
    manifest_ref = args.batch / "variants.json"
    variants = (
        {
            (row["quest"], row["phase"], row["enemy_hash"]): row["digest"]
            for row in json.loads(manifest_ref.read_text(encoding="utf-8"))
        }
        if manifest_ref.is_file()
        else {}
    )
    phases = []
    for quest, phase, digest, stages in sorted(batch["records"]):
        raw = (args.batch / f"{quest}-{phase}.json").read_bytes()
        data = json.loads(raw)
        if (
            sha256(raw).hexdigest() != digest
            or len(data["stages"]) != stages
            or (data["id"], data["phase"], data["warId"]) != (quest, phase, 1006)
        ):
            raise ValueError(f"Archive verification failed for {quest}/{phase}.")
        if len(data["availableEnemyHashes"]) > 1:
            chosen = _PREFERRED_ENEMY_HASH.get((quest, phase))
            if chosen is None or chosen not in data["availableEnemyHashes"]:
                raise ValueError(f"Confirm the enemy set for {quest}/{phase} before publishing.")
            digest = variants.get((quest, phase, chosen))
            specific = (args.batch / f"{quest}-{phase}-{chosen}.json").read_bytes()
            data = json.loads(specific)
            if digest != sha256(specific).hexdigest() or (
                data["id"],
                data["phase"],
                data["warId"],
                data["enemyHash"],
            ) != (quest, phase, 1006, chosen):
                raise ValueError(f"Enemy set {chosen} failed verification for {quest}/{phase}.")
        phases.append(phase_record(data, digest))
    class_raw = (args.batch / "NiceClassRelation.json").read_bytes()
    class_source = json.loads(
        (args.batch / "class-table-info.json").read_text(encoding="utf-8-sig")
    )
    classes = json.loads(class_raw)
    targets = {
        enemy["class_name"]
        for record in phases
        for wave in record["wave_data"]
        for enemy in wave["enemies"]
    }
    manifest = {
        "region": "NA",
        "provider": batch["revision"],
        "phases": phases,
        "class_table": {
            "digest": sha256(class_raw).hexdigest(),
            "revision": class_source["NA"]["hash"],
            "outgoing": {
                attacker: {target: rate for target, rate in rates.items() if target in targets}
                for attacker, rates in classes.items()
            },
        },
    }
    args.destination.write_text(
        json.dumps(manifest, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
