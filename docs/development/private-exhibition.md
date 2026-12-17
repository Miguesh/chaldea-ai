# Private Craft Essence exhibition

A private NA exhibition uses `chalde-ai`, `craft_essence`, `hero-background` and `exhibition-v1`. Art Studio owns the assignments and keeps its private Cloudflare R2 configuration. The console looks up an environment by its NA regional catalog ID. The shared dossier keeps the original Atlas illustration, viewer and owned-copy records independent of the environment.

## Start and refresh

Use the [combined Docker setup](docker.md#run-both-repositories) to run both services.
For a native setup, start Art Studio on port 8766 and CHALDE.AI on port 8765.
Configure private storage in Art Studio and set the consumer settings below before
opening the console. A local Studio can also serve verified local derivatives when
\`CHALDEA_ART_ALLOW_LOCAL=1\` is set.

Open **Settings → Craft Essence environments → Refresh private artwork**. Check **Connected**, the matched and unresolved counts, the digest and the last refresh time. **Use previous index** becomes available after two different valid snapshots. Rollback selects the previous view intersected with current authority. Removed or replaced revisions use the local exhibition until returning to the current index with **Refresh private artwork**.

## Configuration and failures

| Environment variable | Default | Purpose |
| --- | --- | --- |
| `CHALDEA_ART_ENABLED` | `1` | Set to `0` before startup to use local scenery only. |
| `CHALDEA_ART_STUDIO_URL` | `http://127.0.0.1:8766` | Explicit loopback HTTP origin for server-side reads. |
| `CHALDEA_ART_CONSUMER` | `chalde-ai` | Consumer registered by Art Studio. |
| `CHALDEA_ART_EDITION` | `exhibition-v1` | Edition expected in every assignment. |
| `CHALDEA_ART_REFRESH_SECONDS` | `300` | Refresh interval while the exhibition is in use. |
| `CHALDEA_ART_STALE_SECONDS` | `86400` | Maximum age of the last confirmed index for cached delivery. |
| `CHALDEA_ART_CACHE_MB` | `256` | Local derivative budget in MiB. `0` disables derivative storage. |
| `CHALDEA_ART_LEGACY_COUNT` | `533` | Initial coverage required if the running Studio still exposes the 1.0 endpoint. `0` requires 1.1. |

The 1.1 Studio index declares inventory coverage, including explicit unassigned identities, and includes a canonical digest. The compatibility path accepts the installed Studio 1.0 manifest with the configured initial count. Later omissions require individual corroboration from Studio before invalidation. A large revocation uses the 1.1 index. Both paths use the same IDs, validation and media route. Refresh failures retain the last confirmed metadata. Previously fetched derivatives remain eligible for their exact revision within the stale window. Missing, corrupt or inaccessible media fall back to the existing exhibition scene.

The index and bounded WebP cache sit next to the selected database in `<database-filename>.exhibition/`. The default path is `.chaldea/chaldea.sqlite3.exhibition`. Only viewed 1080 px or 1536 px derivatives enter the console cache. The original PNG masters remain in Studio. The console verifies the byte count, the MIME, the WebP header and SHA-256 before delivery. Browser responses use same-origin URLs and `private, no-store`. The Studio cache covers its own R2 reads. Set `CACHE_BUDGET_MB=0` on Studio if operating without a second remote read cache.

The player console and Art Studio must run for uncached delivery. ComfyUI and Ollama can remain off. For a future independent private deployment, implement a separate provider using a versioned private manifest and server-side read-only R2 access restricted to the required objects, or an authenticated delivery service. Publication has its own rights review and delivery configuration.
