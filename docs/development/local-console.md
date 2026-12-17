# Run the local console

From the repository root on Windows, use Python 3.12 through uv and a supported Node.js version (20.19+ on Node 20 or 22.12+). This workflow was tested with Node 24 and Chrome. [Vite system requirements](https://vite.dev/guide/)

```powershell
.\scripts\start-local.ps1
```

Open http://127.0.0.1:8765 and select **Initialize database** if prompted. Create a profile and open **Settings**. Use **Load synthetic catalog** for the explicitly synthetic NA workflow or **Sync Atlas** for the real regional catalog. The server binds to IPv4 loopback and runs until you press Ctrl+C. Use `-Port 8766` for a different port, `-Database PATH` for a separate account database or `-SkipBuild` to reuse the current build.

The equivalent commands also work when PowerShell script execution is restricted.

```powershell
uv sync --locked
npm.cmd --prefix frontend ci --no-fund
npm.cmd --prefix frontend run build
uv run --locked python -m chaldea_ai serve
```

Run `uv run --locked python -m chaldea_ai serve --api-only` to omit the web build. The API schema is at http://127.0.0.1:8765/api/v1/openapi.json. Use `--db PATH` before `serve` or set `CHALDEA_DB` to use an existing SQLite file. See the [API contract](../architecture/API_CONTRACTS.md).

## Try the synthetic journey

For local video reconstruction, open **Roster → Spirit Origin Scanner** with an NA profile and an installed NA Atlas library. Select recordings in `cuenta_mia/`, analyze and review the proposed identities, crops, fields and copy assignments. Preview the import before confirming. **Roster → Story setup** is available independently. [Recording and annotation workflow](../research/scanner-collection-guide.md)

1. Create an NA profile in Home. In Settings, load the synthetic catalog and set the account team cost to 20.
2. In Roster, select **Add from catalog**, find **Synthetic Servant** and add a copy. Add a second copy to check that each has its own ID. Open one copy and use **Edit attributes** to set level 30 and NP level 1.
3. In Progress, select the edited copy and request a **Level** target of 32. The demo plan reports three demo stones and one demo seed.
4. In Operations, select **Synthetic training field** and run the optimizer. Review assumptions, actions, search completeness, damage and NP gauge. To replay a source-backed scenario, use a compatible JSON file and preload its Atlas inputs following the [verified planning workflow](verified-workflow.md).
5. Restart the server and reopen the roster. The default database is `.chaldea/chaldea.sqlite3`.

```powershell
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend test
```

Playwright starts the real local API against a temporary database and uses installed Chrome with two desktop, one tablet and two phone viewports. Synthetic screenshots are written to `frontend/.playwright-artifacts/astral/`. The suite covers setup, account switching, duplicate copies, skill evidence, materials, the synthetic formation and replay, deterministic guidance and persistence after a server restart.

## Data and backup

CLI commands, the web console and the existing offline dashboard share the selected SQLite account database. The Atlas archive stays in its separate `.atlas.sqlite3` sidecar. Use Settings or the CLI to export and restore the unchanged JSON v1 format. Copy both SQLite files with the server stopped if you need to preserve the full local database, scan observations and archived Atlas evidence together. Use private storage for backups and original recordings.

The browser persists the active account selection locally. Writes require a same-origin browser request with a custom header. The server enables no cross-origin resource sharing, API responses are marked `no-store` and the web interface exposes no local video or filesystem upload. File selection in the web console is limited to JSON account backups and verified scenario inputs. Write requests are capped at 8 MB, and the run endpoints bound concurrent compute.

## iPhone and network access

The current server accepts connections through Windows loopback. An iPhone on the same Wi-Fi has its own loopback address. Physical-device access therefore requires a separately designed, explicitly enabled LAN mode with access control, a trusted HTTPS endpoint and agreed host and origin rules. This build has no LAN binding, PWA manifest or service worker. An iPhone home-screen shortcut or future installed PWA still needs a reachable running Python backend for account and replay requests. Browser capabilities such as service workers require a secure context. [Secure contexts](https://developer.mozilla.org/en-US/docs/Web/Security/Defenses/Secure_Contexts) · [iPhone home-screen websites](https://support.apple.com/guide/iphone/bookmark-a-website-iph42ab2f3a7/ios)
