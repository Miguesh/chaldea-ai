# Architecture

CHALDE.AI is a modular monolith with a local CLI and a programmatic application service. `bootstrap.create_runtime` resolves configuration and connects the use cases to SQLite. Core game and account types are immutable standard-library dataclasses. Pydantic validates the SQLite and exchange boundaries.

```mermaid
flowchart TD
    CLI[CLI] --> App[Account use cases]
    Root[Composition root] --> App
    Root --> SQLite[SQLite adapter]
    App --> Ports[Repository and catalog provider contracts]
    Ports --> Domain[Domain models and evidence rules]
    SQLite --> Ports
    Provider[Synthetic catalog adapter] --> Ports
    SQLite --> DB[(Local SQLite)]
```

A write use case opens a transaction before looking up the account and catalog. The owned instance takes its region from the account. SQLite enforces the account-region and catalog-version references. Reads that assemble an account or backup use a consistent transaction snapshot. The owned instance UUID remains stable through field updates and restoration.

The [local account vision workflow](decisions/0014-local-account-vision.md) builds private proposals from source recordings separately from account writes. The import opens a write transaction when the reviewer commits a previewed roster update. The story setup service records explicit regional chapter choices through the same profile persistence.

See the [dependency rules](dependency-rules.md), [context map](domain-boundaries.md), [data model](data-model.md), and [decision index](decisions/README.md).
