"""Verify the offline Advanced Quest and an evasion counterfactual through the API."""

import argparse
import json
from pathlib import Path

import httpx


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Save the synthetic replay evidence as JSON")
    args = parser.parse_args()
    with httpx.Client(
        base_url="http://127.0.0.1:8765/api/v1", trust_env=False, timeout=30
    ) as client:
        accounts = client.get("/accounts").raise_for_status().json()
        demo = next(item for item in accounts if item["display_name"] == "Synthetic Demo")
        root = f"/accounts/{demo['id']}/operations/advanced-quests"
        index = client.get(root).raise_for_status().json()
        if index["dataset"] != "synthetic" or index["reference_revision"] is not None:
            raise RuntimeError("The demo must use its original offline dataset")
        quest = index["quests"][0]
        path = f"{root}/{quest['id']}/{quest['phases'][0]}/simulation"
        options = client.get(path).raise_for_status().json()
        trial = next(
            item
            for item in options["combat_trials"]
            if item["result"]["cleared"] and item["spells"] == 0
        )
        scenario = trial["result"]["combat"]
        turns = [item["actions"] for item in trial["result"]["turns"]]
        inputs = {"team": trial["team"], "combat": scenario, "turns": turns, "roll": trial["roll"]}
        headers = {"X-Chaldea-Request": "1", "Content-Type": "application/json"}
        result = client.post(path, headers=headers, json=inputs).raise_for_status().json()
        without_lock = [
            {**turn, "skills": [skill for skill in turn["skills"] if skill["slot"] != 1]}
            for turn in turns
        ]
        control = (
            client.post(path, headers=headers, json={**inputs, "turns": without_lock})
            .raise_for_status()
            .json()
        )
    if not result["cleared"] or control["cleared"]:
        raise RuntimeError("Signal Lock must change the outcome of this fixed replay")
    report = {
        "dataset": "synthetic",
        "quest": quest["name"],
        "seed": scenario["seed"],
        "targeting": scenario["targeting"],
        "command_spells": 0,
        "turns": len(result["turns"]),
        "cleared": result["cleared"],
        "cleared_without_signal_lock": control["cleared"],
        "replay": result,
        "counterfactual": control,
    }
    if args.output:
        with args.output.open("x", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2)
    print(
        f"{quest['name']}: clear in {report['turns']} turns with no spells. "
        "The control did not clear."
    )


if __name__ == "__main__":
    main()
