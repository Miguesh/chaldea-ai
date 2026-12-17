# Dependency rules

| Layer | May import | Responsibilities |
| --- | --- | --- |
| Domain | Standard library and domain | Invariants, evidence, accounts, and pinned catalog identifiers |
| Application | Standard library, domain, and application | Use cases, transactions, DTOs, and repository/provider ports |
| Infrastructure | Domain, application, infrastructure, and justified external libraries | SQLite, serialization, files, and provider integration |
| Interfaces | Domain types, application, infrastructure boundary helpers, and bootstrap | CLI parsing, display, exit codes, and file input/output |
| Bootstrap | Application, domain, and infrastructure | Configuration and dependency injection |

An interface calls a use case for business behavior. CLI infrastructure imports are limited to serialization and diagnostics. SQLite repositories implement the application's protocols and hold their connection only for the surrounding transaction. The application never imports them.

Each bounded context owns its model and persistence policy. Other contexts consume explicit read contracts and refer to aggregates by identifiers or immutable snapshots. A workflow that spans contexts belongs in application orchestration.
