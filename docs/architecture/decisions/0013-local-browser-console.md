# ADR 0013 — Same-origin local browser console

Accepted for the first v0.4.0 slice. This resolves the local browser interface part of [ADR 0010](0010-interface-and-deployment.md).

Use FastAPI as a versioned transport adapter over the existing application services. Serve the compiled Vite, React and TypeScript bundle from the same Uvicorn origin. Node is needed to build and test the console. The deployed local process is Python. This slice needs client interactivity without server rendering, a Node production service, external authentication or a second origin.

Keep Pydantic at the transport boundary. Reuse the existing account backup and verified scenario codecs. Preserve the account database, Atlas sidecar, CLI and HTML export. Browser state can remember the active profile, while authoritative account facts and all calculations stay in the Python application.

Use explicit local initialization, loopback binding and host validation. Browser state mutations require the custom header and a supported same-origin request. Keep bounded replay and guidance work in synchronous request handlers managed by the server thread pool. A separate cancellable job lifecycle is deferred until latency or workload warrants it.

Keep LAN access, authentication for other devices, installability and offline writes deferred. See the [local console guide](../../development/local-console.md) and the [transport contract](../API_CONTRACTS.md).

The cinematic catalog uses the same origin and existing Atlas sidecars. The presentation registry stores regional reference and dossier metadata. The loopback resolver reads specific matching files from the separate local media inventory. The account database and backup formats remain independent of artwork. Browser-local view preferences record the catalog layout and each profile's featured Servant.
