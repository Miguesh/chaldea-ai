# Repository instructions

- CHALDE.AI is an independent FGO strategy assistant. Use user-provided data and legitimately accessible sources. Keep the game client untouched. Gameplay automation, client hooks, private traffic, credentials, summons, and purchases are outside scope.
- Read the relevant implementation, tests, architectural documentation, and migration history before editing. Keep changes task-scoped and preserve existing callers and data where reasonable. Document breaking changes in the changelog and affected contracts.
- Keep domain logic framework-independent. Application use cases depend on domain and ports. Infrastructure implements ports. Interfaces delegate to use cases. Wire concrete components in `bootstrap.py`.
- Use Python 3.12, explicit types, English identifiers and technical documentation, and small composable units. Explain any new dependency and keep the default runtime local and lightweight.
- Keep JP, NA, and snapshot identities distinct. Record source, version and time for catalog data and preserve evidence provenance. Represent unknown values explicitly. Surface conflicting observations and protect confirmed values. Never fabricate game data, probabilities, or mechanics.
- Keep consumable inventory outside the persistent model. Exclude private media, real accounts, credentials, local databases, and unauthorized assets from version control. Use synthetic or authorized fixtures.
- Append numbered migrations and apply them transactionally. Keep foreign keys enabled and test upgrades and rollback. Version incompatible interchange changes and document their migration or restore story.
- Install with `uv sync --locked`. Verify with `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`, and `uv run pytest`. Run relevant tests before reporting completion and report any checks you could not run.
- Update docs, ADRs, and examples when interfaces, persistence, architectural boundaries, or product behavior change.
