import {useEffect, useState} from "react";
import {api, apiPath, useAction} from "../client";

type Scene = {revision_id: string; edition: string; desktop_media: string; mobile_media: string};
type Status = {
  enabled: boolean; health: "disabled" | "unchecked" | "ready" | "unavailable" | "invalid" | "storage-error";
  edition: string; last_success: string | null; stale: boolean; version: string | null; digest: string | null;
  authority_digest: string | null; assigned: number; matched: number; unresolved: number; unassigned: number | null;
  can_rollback: boolean; rolled_back: boolean; cache_bytes: number | null; cache_budget_bytes: number;
};

export function useExhibitionArt(identity: number, atlasRevision: string, eligible: boolean) {
  const [scene, setScene] = useState<Scene | null>(null);
  useEffect(() => {
    if (!eligible) return;
    const request = new AbortController();
    void api<Scene | null>(`/private-art/essences/NA/${identity}?atlas_revision=${encodeURIComponent(atlasRevision)}`,
      undefined, request.signal).then(result => {if (!request.signal.aborted) setScene(result);}).catch(() => {});
    return () => request.abort();
  }, [identity, atlasRevision, eligible]);
  return scene;
}

export function GeneratedLandscape({scene}: {scene: Scene}) {
  const [state, setState] = useState<"loading" | "ready" | "failed">("loading");
  const media = `${apiPath}/private-art/media/${scene.revision_id}/`;
  return <picture className="generated-scenery" data-generated={state} data-revision={scene.revision_id} aria-hidden="true">
    <source media="(max-width: 820px)" srcSet={media + scene.mobile_media}/>
    <img className="generated-landscape" src={media + scene.desktop_media} alt="" decoding="async"
      onLoad={event => {
        const image = event.currentTarget;
        const source = image.currentSrc;
        void image.decode().then(() => {if (image.currentSrc === source) setState("ready");})
          .catch(() => {if (image.currentSrc === source) setState("failed");});
      }} onError={() => setState("failed")}/>
  </picture>;
}

const healthLabel: Record<Status["health"], string> = {
  disabled: "Disabled", unchecked: "Awaiting first check", ready: "Connected",
  unavailable: "Art Studio unavailable", invalid: "Manifest rejected", "storage-error": "Local cache storage error",
};
const mebibytes = (bytes: number) => `${(bytes / 2 ** 20).toLocaleString(undefined, {maximumFractionDigits: 1})} MiB`;

export function ExhibitionSettings() {
  const action = useAction();
  const [status, setStatus] = useState<Status | null>(null);
  const [readError, setReadError] = useState(false);
  useEffect(() => {
    const request = new AbortController();
    void api<Status>("/private-art/status", undefined, request.signal)
      .then(result => setStatus(result)).catch(() => {if (!request.signal.aborted) setReadError(true);});
    return () => request.abort();
  }, []);

  function update(kind: "refresh" | "rollback") {
    void action.run(async () => {
      setStatus(await api<Status>(`/private-art/${kind}`, {method: "POST"}));
      setReadError(false);
    });
  }

  return <section className="panel exhibition-settings">
    <h2>Craft Essence environments</h2>
    {readError && <p role="alert">The local exhibition status could not be read.</p>}
    {action.failure && <p role="alert">{action.failure}</p>}
    {status && <dl className="system-list" aria-live="polite">
      <div><dt>Art Studio</dt><dd>{healthLabel[status.health]}</dd></div>
      <div><dt>Last successful refresh</dt><dd>{status.last_success ? new Date(status.last_success).toLocaleString() : "—"}</dd></div>
      <div><dt>Index</dt><dd>{status.rolled_back ? "Previous snapshot" : status.stale ? "Last verified snapshot (stale)" : status.version ? "Current" : "—"}</dd></div>
      <div><dt>Matched · unresolved</dt><dd>{status.matched} · {status.unresolved}</dd></div>
      <div><dt>Local WebP cache</dt><dd>{status.cache_bytes === null ? "Unavailable" : mebibytes(status.cache_bytes)} / {mebibytes(status.cache_budget_bytes)}</dd></div>
      {status.digest && <div><dt>{status.edition} · manifest {status.version}</dt><dd><code>{status.digest}</code></dd></div>}
    </dl>}
    <div className="actions">
      <button className="primary" disabled={action.busy || status?.enabled === false} onClick={() => update("refresh")}>Refresh private artwork</button>
      {status?.can_rollback && <button className="secondary" disabled={action.busy} onClick={() => update("rollback")}>Use previous index</button>}
    </div>
  </section>;
}
