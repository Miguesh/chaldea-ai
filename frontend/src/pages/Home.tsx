import {useState, type FormEvent} from "react";
import {api, apiPath, catalogEntry, useAction} from "../client";
import {Heraldry, Icon, PageTitle} from "../ui";
import {AtlasLibrary} from "./AtlasLibrary";
import {ExhibitionSettings} from "./ExhibitionArt";
import {ownedLink, Preferences} from "./Roster";
import type {Detail, Profile, Region, System} from "../types";

type Props = {
  system: System;
  detail: Detail | null;
  onSystem: () => Promise<void>;
  onProfile: (profile: Profile) => Promise<void>;
};

export function Home({system, detail, onSystem, onProfile}: Props) {
  const account = detail?.account;
  const profile = account?.profile;
  const roster = account?.servants ?? [];
  const entries = new Map<string, typeof roster[number]>();
  for (const item of roster) {
    const current = entries.get(item.reference.catalog_id);
    if (!current || (current.level.value === null && item.level.value !== null)) entries.set(item.reference.catalog_id, item);
  }
  const snapshots = system.snapshots.filter(snapshot => snapshot.region === profile?.region);
  const gaps = roster.filter(item => item.level.value === null || item.np_level.value === null).length;
  const reviews = detail?.pending_scan_count ?? 0;
  const synthetic = roster.some(item => item.reference.snapshot_id === "synthetic-v1") ||
    (snapshots.length > 0 && snapshots.every(snapshot => snapshot.synthetic));

  return <>
    <section className="home-profile" aria-labelledby="home-title">
      <div>
        {profile && <div className="hero-context"><span className="tag">{profile.region}</span>{synthetic && <span className="tag amber">Synthetic data</span>}</div>}
        <h2 id="home-title">{profile ? "Welcome back, Master" : "Welcome to Chaldea"}</h2>
        <p>{profile ? profile.display_name : "Establish your Master profile to begin your collection."}</p>
      </div>
      {profile && <div className="actions"><a href="#roster" className="button primary">Open roster <Icon name="arrow"/></a>
        <a href="#essences" className="button secondary">Craft Essence archive</a></div>}
    </section>
    {!account || !detail ? (system.database === "ready" ? <AccountSetup system={system} onSystem={onSystem} onProfile={onProfile}/> :
      <a className="button secondary" href="#settings">Set up your Master profile <Icon name="arrow"/></a>) :
      <div className="home-layout">
        <section className="collection-preview">
          <div className="panel-heading"><h2>My collection</h2><a href="#roster" className="text-link">View roster <Icon name="arrow"/></a></div>
          <dl className="home-ledger">
            <div><dt>Servant copies</dt><dd>{roster.length}</dd></div>
            <div><dt>Distinct Servants</dt><dd>{entries.size}</dd></div>
            <div><dt>Craft Essences</dt><dd>{account.craft_essences.length}</dd></div>
          </dl>
          {entries.size ? <ul className="preview-cards">{[...entries.values()].slice(0, 4).map(item => {
            const entry = catalogEntry(detail, item.reference);
            return <li key={item.id}><a href={item.reference.snapshot_id === "synthetic-v1" ? "#roster?copy=" + item.id : ownedLink(item, account.profile.id)}>
              <Heraldry entry={entry} synthetic={item.reference.snapshot_id === "synthetic-v1"}/>
              <strong>{entry?.name ?? item.reference.catalog_id}</strong>
              <small>{item.level.value === null ? "Level unknown" : "Lv. " + item.level.value}</small>
            </a></li>;
          })}</ul> : <div className="empty-state">
            <Icon name="roster"/><h3>Your collection awaits</h3>
            <p>{snapshots.length ? "Find a Servant in the catalog and register your first owned copy." : "Sync your regional catalog or load the synthetic catalog in Settings."}</p>
            <a className="text-link" href={snapshots.length ? "#roster" : "#settings"}>{snapshots.length ? "Browse roster" : "Open settings"} <Icon name="arrow"/></a>
          </div>}
        </section>
        <section className="home-journal"><h2>Master’s journal</h2>
          <a className="journal-entry" href="#roster"><Icon name="record"/><span><strong>Roster evidence</strong><small>{gaps ? gaps + (gaps === 1 ? " copy needs level or NP confirmation" : " copies need level or NP confirmation") : "No copies missing a level or NP level"}</small></span><Icon name="arrow"/></a>
          <div className="journal-entry"><Icon name="roster"/><span><strong>Pending scan reviews</strong><small>{reviews ? reviews + " awaiting review in the CLI" : "No scan reviews waiting"}</small></span></div>
          <a className="journal-entry" href="#progress"><Icon name="progress"/><span><strong>Servant development</strong><small>Check materials for an upgrade</small></span><Icon name="arrow"/></a>
          <a className="journal-entry" href="#roster/scanner?review=essences"><Icon name="essence"/><span><strong>Craft Essence recovery</strong><small>Review video evidence and proposed updates</small></span><Icon name="arrow"/></a>
        </section>
      </div>}
  </>;
}

export function Settings({system, detail, onSystem, onProfile}: Props) {
  const action = useAction();
  const profile = detail?.account.profile;
  const [region, setRegion] = useState<Region>(profile?.region ?? "NA");
  const activeRegion = profile?.region ?? region;
  const snapshots = system.snapshots.filter(snapshot => snapshot.region === activeRegion);

  async function install(kind: "demo" | "sync") {
    await api("/catalog/" + activeRegion + "/" + kind, {method: "POST"});
    await onSystem();
  }

  return <>
    <PageTitle title="Settings"/>
    <div className="settings-layout">
      <AtlasLibrary/>
      <ExhibitionSettings/>
      <AccountSetup system={system} onSystem={onSystem} onProfile={async created => {
        await onProfile(created);
        if (!profile) window.location.hash = "#home";
      }} multiple={Boolean(profile)}/>
      {profile && <section className="panel settings-profile"><h2>Account preferences</h2>
        <Preferences profile={profile} base={"/accounts/" + profile.id} onProfile={onProfile}/>
        <a className="text-link" href={apiPath + "/accounts/" + profile.id + "/backup"}>Export backup <Icon name="arrow"/></a>
      </section>}
      {system.database === "ready" && <section className="panel">
        <div className="panel-heading"><h2>Account catalog</h2><span className="tag">{activeRegion}</span></div>
        {!profile && <label>Catalog region<select value={region} onChange={event => setRegion(event.target.value as Region)}><option>NA</option><option>JP</option></select></label>}
        {snapshots.length ? <ul className="source-list">{snapshots.map(snapshot =>
          <li key={snapshot.snapshot_id}><strong>{snapshot.synthetic ? "Synthetic catalog" : "Atlas Academy"}</strong><small>{snapshot.upstream_version ?? snapshot.snapshot_id}</small></li>
        )}</ul> : <p>No catalog snapshot is installed for this region.</p>}
        {action.failure && <p className="notice error" role="alert">{action.failure}</p>}
        {action.busy && <p role="status">Updating the local catalog…</p>}
        <div className="actions"><button className="primary" disabled={action.busy} onClick={() => void action.run(() => install("sync"))}>Sync Atlas</button>
          <button className="secondary" disabled={action.busy} onClick={() => void action.run(() => install("demo"))}>Load synthetic catalog</button></div>
      </section>}
      <section className="panel"><h2>System information</h2><dl className="system-list">
        <div><dt>Database</dt><dd>{system.database}</dd></div><div><dt>Application</dt><dd>v{system.version}</dd></div>
        <div><dt>Access</dt><dd>Localhost</dd></div>
      </dl><details><summary>Engine capabilities</summary><ul>{system.capabilities.map(item => <li key={item}>{item}</li>)}</ul></details></section>
    </div>
  </>;
}

function AccountSetup({system, onSystem, onProfile, multiple = false}: Omit<Props, "detail"> & {multiple?: boolean}) {
  const action = useAction();
  const [file, setFile] = useState<File | null>(null);

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    void action.run(async () => {
      await onProfile(await api<Profile>("/accounts", {method: "POST", body: {name: fields.get("name"), region: fields.get("region")}}));
      form.reset();
    });
  }

  return <section className="panel account-setup">
    <h2>{multiple ? "Master accounts" : system.database === "ready" ? "Create your Master profile" : "Prepare your local workspace"}</h2>
    {action.failure && <p role="alert" className="notice error">{action.failure}</p>}
    {system.database !== "ready" ? <>
      <p>{system.database === "unavailable" ? "The database is unavailable. Check the selected database in the CLI." :
        system.database === "upgrade-required" ? "Apply the local schema migrations to continue." : "Initialize a local database to store your accounts and collection."}</p>
      {system.database !== "unavailable" && <button className="primary" disabled={action.busy} onClick={() => void action.run(async () => {
        await api("/system/initialize", {method: "POST"});
        await onSystem();
      })}>Initialize database</button>}
    </> : <>
      {multiple && <p>Switch between profiles from the account selector.</p>}
      <form className="account-form" onSubmit={create}>
        <label>Master name<input name="name" required maxLength={100} placeholder="Your Master name"/></label>
        <label>Game region<select name="region"><option value="NA">North America (NA)</option><option value="JP">Japan (JP)</option></select></label>
        <button className="primary" disabled={action.busy}>Create account</button>
      </form>
      <details><summary>Restore account backup</summary>
        <form onSubmit={event => {
          event.preventDefault();
          void action.run(async () => {
            if (!file || file.size > 8_000_000) throw new Error("Choose an account JSON backup under 8 MB.");
            await onProfile(await api<Profile>("/accounts/restore", {method: "POST", body: await file.text()}));
            setFile(null);
          });
        }}>
          <label>Backup file<input type="file" accept=".json,application/json" onChange={event => setFile(event.target.files?.[0] ?? null)}/></label>
          <button disabled={!file || action.busy}>Restore backup</button>
        </form>
      </details>
    </>}
  </section>;
}
