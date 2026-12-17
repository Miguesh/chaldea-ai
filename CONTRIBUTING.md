# Contributing

Read [AGENTS.md](AGENTS.md), the [architectural boundaries](docs/architecture/domain-boundaries.md), and the [development conventions](docs/development/conventions.md). Use synthetic fixtures and cover domain behavior at its normal entry points.

```console
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest
```

Install the optional Git hooks with `uv run pre-commit install`. Include migrations, compatibility notes, and documentation updates in the same change as the behavior they describe.
