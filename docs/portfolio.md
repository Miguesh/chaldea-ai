# Portfolio case study · Harbor Relay

**Miguesh · Data analysis, BI, data science and AI engineering**

CHALDE.AI answers a planning question with an experiment. Given the same roster, starting state and seed, does a proposed sequence clear the quest, and what changes if a specific decision is removed?

## Reproduce the result

Use the [README quick start](../README.md#run-the-portfolio-demo) to open Harbor Relay. Its original scenario has one Sentinel with opening evasion and a second HP bar. The synthetic Servant can use Signal Lock to hit through evasion and Capacitor to charge its NP. A bounded search produces a zero-spell clear. Load it in the editor to inspect the target, ordered skills, NP and cards for each turn.

To compare both runs outside the browser:

```sh
docker compose --env-file .env.example -p chaldea-demo exec -T console \
  python scripts/smoke-quest-demo.py --output /state/harbor-relay.json
docker compose --env-file .env.example -p chaldea-demo cp console:/state/harbor-relay.json ./harbor-relay.json
```

The JSON contains both event traces. The first run clears the encounter in two turns without command spells. Removing Signal Lock while keeping the seed, roll policy, team, targets and other actions fixed makes that same sequence fail to clear. This comparison explains the contribution of one decision for one scenario.

## Data and analytics perspective

| Grain | What to track | Why it matters |
| --- | --- | --- |
| One replay | Team, seed, assumptions, enemy policy, spell budget and outcome | Compare plans under the same conditions |
| One turn | Chosen actions, enemy targets, remaining HP and gauge | Locate the turn where outcomes diverge |
| One event | Actor, target, effect, numeric value and remaining duration | Explain a blocked attack, charge or expired buff |

For a BI walkthrough, chart remaining enemy HP by turn for both runs and join the divergence to the events that explain it. Keep observed outcomes separate from mechanics the simulator omits. A benchmark across random seeds or alternative enemy policies would be a distinct experiment.

## AI engineering perspective

The model receives a bounded set of candidate trials and is asked to explain one. The API validates its structured answer and reruns a chosen trial before reporting a verified result. The same simulator works with model analysis disabled. Changing providers affects the explanation path. Fixed simulator inputs reproduce the same modeled turn sequence.

[Model configuration](development/quest-models.md) · [Local Atlas data and provenance](development/atlas-advanced-quests.md)
