# Docker operation

The standard Compose file runs the console on host loopback at port 8765.
It initializes SQLite before starting the server and stores the database, Atlas
library, recordings directory and caches in `console-state`. Docker images
build the frontend, apply dependency lockfiles and use a non-root runtime user.

```console
docker compose up -d --build --wait
docker compose logs console
docker compose exec console python scripts/setup-demo.py
```

Open **Advanced Quests** on the **Synthetic Demo** account and select **Harbor Relay**.
Load a zero-spell trial in the turn editor and replay it. The demo needs no Atlas download.
The [Atlas data guide](atlas-advanced-quests.md) covers the optional NA catalog,
phase download and locally imported combat profiles.

## Run both repositories

Clone the two repositories into sibling directories named `CHALDEAI` and
`CHALDEAI-Art-Studio`. From `CHALDEAI`, run:

```console
docker compose -f compose.yaml -f compose.studio.yaml up -d --build --wait
```

Open [the console](http://127.0.0.1:8765) and [Art Studio](http://127.0.0.1:8766).
Use the same pair of Compose files for logs, exec, start and stop. The services
share an internal loopback namespace for the existing private delivery contract
and store their state in separate volumes. Both host ports are published on
127.0.0.1. Avoid forwarding these ports to other machines. These are single-user
local tools.

To restart both services, stop them first so Compose can start the console before
Studio joins its loopback namespace. This keeps the two state volumes.

```console
docker compose -f compose.yaml -f compose.studio.yaml stop
docker compose -f compose.yaml -f compose.studio.yaml up -d --wait
```

Use `CHALDEA_PORT` and `STUDIO_PORT` in the Compose environment to avoid port
conflicts. If you already started the console alone, Compose will recreate the
container when adding the Studio port and reuse the existing state volume.
Use the same Compose project name to keep the same volume.

Local Studio can approve privately verified local derivatives. For a remote-only
exhibition, set `CHALDEA_STUDIO_ALLOW_LOCAL=0` and configure Studio with private S3/R2
credentials. Existing private S3-backed editions still validate object metadata
and content integrity. The combined Compose file omits publication credentials and
public bucket settings. [Art Studio setup](https://github.com/Miguesh/chaldea-art-studio).

Ollama and ComfyUI can run on the host. The Docker configuration uses
`host.docker.internal` for these host services. On Linux, if a provider only
listens on the host loopback interface, configure it for the Docker bridge or a
private service endpoint reachable from the containers. Keep its listening address
and firewall scoped to the local installation. [Docker networking](https://docs.docker.com/compose/how-tos/networking/).

## Backup and restore

Use **Settings → Account backups** for a portable individual account. For a full
backup of the volume, first stop services to include a consistent SQLite state.
Use these examples with the same Compose files and project name throughout.

```console
docker compose stop
docker compose cp console:/state/. ./backup-console
docker compose start
```

With the combined stack, also copy `studio:/state/.` into a separate private backup
directory. A full Studio backup includes job history, asset revisions, assignments,
and local objects. Back up your private remote store independently when used.

To restore a full backup, choose a new Compose project with empty volumes. Create
its containers without starting them, copy each backup into that service's
`/state/`, then assign ownership to the container runtime user before the first run.

```console
docker compose -p chaldea-restored up --no-start
docker compose -p chaldea-restored cp ./backup-console/. console:/state/
docker compose -p chaldea-restored run --rm --no-deps --user root console chown -R chaldea:chaldea /state
docker compose -p chaldea-restored up -d --wait
```

Use an unused host port for the restored installation. Run the analogous copy
and ownership steps for Studio. Use `docker compose up -d --build --wait` to
update an existing installation. Preserve your volumes and keep backups private.

## Diagnosing startup

- Check `docker compose ps` and `docker compose logs console`.
- If no Atlas phase appears, run the Atlas library setup above and use an NA account.
- If a model fails its test, confirm it is reachable from the container and that
  the model name matches the provider. [Model settings](quest-models.md).
- If Studio has an empty exhibition, approve and assign derivatives first. For
  local storage use the combined stack's local allowance. For R2 use a private
  bucket and let Studio verify remote objects before approval.
