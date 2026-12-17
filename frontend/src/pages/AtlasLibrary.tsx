import {useEffect, useState} from "react";
import {api, useAction} from "../client";
import {Icon} from "../ui";

type Changes = {added: number; updated: number; removed: number};
type AtlasStatus = {
  revision: string | null;
  updated_at: string | null;
  datasets: {
    dataset: string; label: string; url: string; records: number | null; changes: Changes | null;
  }[];
  media: {available: number; pending: number; unavailable: number; bytes: number};
};

type Refresh = {outcome: "updated" | "current"; status: AtlasStatus};
const count = new Intl.NumberFormat();
const size = new Intl.NumberFormat(undefined, {maximumFractionDigits: 2});

export function AtlasLibrary() {
  const [status, setStatus] = useState<AtlasStatus | null>(null);
  const [message, setMessage] = useState("");
  const read = useAction();
  const refresh = useAction();

  async function readStatus() {
    setStatus(await api<AtlasStatus>("/atlas/exports"));
  }

  useEffect(() => {void read.run(readStatus);}, []);

  function update(media: boolean) {
    setMessage("");
    void refresh.run(async () => {
      const result = await api<Refresh>("/atlas/exports/refresh" + (media ? "?media=true" : ""), {method: "POST"});
      setStatus(result.status);
      if (media) {
        const {available, pending, unavailable} = result.status.media;
        setMessage(`${count.format(available)} media files available. ${count.format(pending)} pending · ${count.format(unavailable)} unavailable at Atlas.`);
      } else {
        setMessage(result.outcome === "updated" ? "New Atlas revision installed. The Servant library is up to date." :
          "You already have the current Atlas revision.");
      }
    });
  }

  const installed = status?.datasets.filter(dataset => dataset.records !== null).length ?? 0;
  const media = status?.media;
  return <section className="panel atlas-library" aria-labelledby="atlas-library-title">
    <header className="atlas-header">
      <div className="atlas-title">
        <span className="atlas-symbol" aria-hidden="true"><Icon name="record"/></span>
        <div><p className="scene-kicker">North America</p><h2 id="atlas-library-title">Atlas data library</h2></div>
      </div>
      {status?.revision && <span className="tag mana">Revision <code>{status.revision}</code></span>}
    </header>
    <p className="atlas-description">Refresh the regional exports and the Servant library from Atlas Academy.</p>
    {status && <dl className="atlas-metrics">
      <div><dt>Data exports</dt><dd>{installed}<small> / {status.datasets.length}</small></dd></div>
      <div><dt>Local media</dt><dd>{count.format(status.media.available)}</dd></div>
      <div><dt>Media on disk</dt><dd>{size.format(status.media.bytes / 1_000_000_000)} <small>GB</small></dd></div>
    </dl>}
    <div className="atlas-controls">
      <div className="actions">
        <button className="primary" disabled={refresh.busy || read.busy} onClick={() => update(false)}>Refresh Atlas data</button>
        {media && media.pending > 0 && <button className="secondary" disabled={refresh.busy}
          onClick={() => update(true)}>Download pending media ({count.format(media.pending)})</button>}
        {read.failure && <button disabled={read.busy || refresh.busy} onClick={() => void read.run(readStatus)}>Retry library status</button>}
        <a className="text-link" href="#servants">Browse Servants <Icon name="arrow"/></a>
      </div>
      {status?.updated_at && <small>Installed <time dateTime={status.updated_at}>
        {new Date(status.updated_at).toLocaleString(undefined, {dateStyle: "medium", timeStyle: "short"})}</time></small>}
    </div>
    {read.busy && <p role="status">Reading the local Atlas inventory…</p>}
    {refresh.busy && <p role="status">Checking Atlas and saving changes…</p>}
    {message && <p role="status" className="atlas-result">{message}</p>}
    {(refresh.failure || read.failure) && <p className="notice error" role="alert">{refresh.failure || read.failure}</p>}
    {media && (media.pending > 0 || media.unavailable > 0) && <p className="atlas-availability">
      {media.pending > 0 && <span>{count.format(media.pending)} media files awaiting download</span>}
      {media.unavailable > 0 && <span>{count.format(media.unavailable)} sources unavailable at Atlas (404)</span>}
    </p>}
    {status && <details className="atlas-sources">
      <summary>Data sources and revision changes</summary>
      <ul className="source-list" aria-label="Atlas NA exports">{status.datasets.map(dataset => <li key={dataset.dataset}>
        <a href={dataset.url} target="_blank" rel="noreferrer">{dataset.label} <span aria-hidden="true">↗</span><span className="sr-only"> (opens in a new tab)</span></a>
        <small>{dataset.records === null ? "Pending" : `${count.format(dataset.records)} records`}</small>
        {dataset.changes && <small className="atlas-delta">
          {count.format(dataset.changes.added)} added · {count.format(dataset.changes.updated)} updated · {count.format(dataset.changes.removed)} removed
        </small>}
      </li>)}</ul>
    </details>}
  </section>;
}
