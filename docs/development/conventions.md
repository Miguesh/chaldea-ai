# Development conventions

Use English identifiers, technical documentation, and annotations. Use case names describe user operations. Use immutable domain values and inject ports and clocks when needed. Keep regional and snapshot identity explicit in API and persistence design. Compose functions and protocols at clear boundaries.

Prefer incremental edits scoped to a single owned ID. Use explicit error types for invalid input, missing records and conflicts. Logs use operation names and status. Keep account detail, original observations and secrets out of diagnostics. For future localized interfaces, map domain failures to stable codes and translate at the interface boundary.

Append migrations with ascending numeric prefixes and register them in the database adapter. Use one SQL statement at a time, preserve prior files, and test rollback as well as an existing-data upgrade for each new migration. Add a new backup codec when an incompatible interchange format is introduced. Maintain compatibility documentation and update the changelog when public behavior changes.

Review upstream licenses for packages and data separately. Keep user recordings, credentials, local exports, databases, and game assets out of Git.
