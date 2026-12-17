# Testing

```console
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest
```

Python modules are equivalent verification entry points when generated launchers are restricted. Use `uv run python -m pytest` and `uv run python -m mypy src`.

- Unit tests exercise structural invariants, updates, synthetic regional references, and evidence transitions.
- Integration tests exercise migrations, transaction rollback, account isolation, and the CLI backup workflow.
- Contract tests run use case and repository guarantees against the SQLite adapter and validate the synthetic provider contract.
- Architecture tests inspect source imports and prevent domain and application dependencies from pointing outwards.

Keep test databases and backups ephemeral. Pin clocks where assertions involve timestamps. Scanner evaluation and reporting are specified in the [research plan](../research/video-scanner.md).
