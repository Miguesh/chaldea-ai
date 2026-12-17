# CHALDE.AI

**A local-first strategy planner with versioned inputs, deterministic combat replays, and optional local AI.**

Portfolio project by [Miguesh](https://github.com/Miguesh).

CHALDE.AI turns roster evidence into an auditable strategy. It records where inputs came from, distinguishes confirmed attributes from projections, and replays decisions turn by turn. An optional model can explain a candidate sequence. The simulator checks the result.

## Run the portfolio demo

Start from a clean Docker Compose project.

```sh
docker compose --env-file .env.example -p chaldea-demo up -d --build --wait
docker compose --env-file .env.example -p chaldea-demo exec -T console python scripts/setup-demo.py
docker compose --env-file .env.example -p chaldea-demo exec -T console python scripts/smoke-quest-demo.py
```

Open [Advanced Quests](http://127.0.0.1:8765/#operations?mode=advanced), select **Synthetic Demo** and open **Harbor Relay**. Load a zero-spell trial into the turn editor and select **Run turn sequence**. The fixture clears in two turns. The smoke command reruns the same sequence without **Signal Lock** to verify how evasion changes the result. Harbor Relay uses original synthetic data and runs without Atlas, a GPU or an API key.

![Harbor Relay turn replay with its two-turn outcome and per-turn combat events](docs/assets/harbor-relay.png)

## What the project demonstrates

| Role | Evidence in the demo |
| --- | --- |
| Data Analyst / BI Analyst | Trace an outcome back to the roster, enemy states and the events of each turn. Separate assumptions, inputs and observed outcomes. |
| Data Scientist | Compare a baseline and one controlled change with the same team, starting state, seed and roll policy. Report the result for that scenario. |
| AI Engineer | Configure Ollama, another local server or a compatible HTTPS API. The model chooses among replay candidates and the server validates the selected sequence. |

The [portfolio case study](docs/portfolio.md) explains the experiment and the boundary between a reproducible replay and an evaluation of model quality. The companion [Art Studio project](https://github.com/Miguesh/chaldea-art-studio) demonstrates data lineage for versioned visual assets.

## Optional Atlas data and model setup

The [Atlas installation guide](docs/development/atlas-advanced-quests.md) covers three layers. The local NA catalog supplies the roster and quest index. An optional download records each phase and its source digest. Verified combat profiles install separately and only activate when their phase digests match.

- [Docker setup, volumes and backups](docs/development/docker.md)
- [Model configuration](docs/development/quest-models.md)
- [Architecture and data model](docs/architecture/overview.md)
- [API contracts](docs/architecture/API_CONTRACTS.md)
- [Private Art Studio integration](docs/development/private-exhibition.md)

## License

Original CHALDE.AI code and documentation are copyright 2026 Miguesh under the [MIT License](LICENSE). [Third-party notices](THIRD_PARTY_NOTICES.md) cover the frontend fonts, dependencies and external services. CHALDE.AI is an independent companion for Fate/Grand Order.
