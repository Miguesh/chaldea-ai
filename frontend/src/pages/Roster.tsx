import {useId, useLayoutEffect, useMemo, useState} from "react";
import {api, catalogEntry, useAction} from "../client";
import {Heraldry, Icon, Modal, PageTitle, ServantClassIcon} from "../ui";
import type {Detail, Entry, Essence, ItemKind, Profile, Servant, System} from "../types";

type Tab = ItemKind | "score";
type OwnedCopy = Servant | Essence;
type CopyView = "Overview" | "Skills" | "Append Skills" | "Development" | "Evidence";
const pageSize = 48;
const isSynthetic = (item: OwnedCopy) => item.reference.snapshot_id === "synthetic-v1";
const referenceKey = (ref: Entry["reference"]) => [ref.region, ref.snapshot_id, ref.kind, ref.catalog_id].join("/");
const rosterTab = () => {
  const tab = new URLSearchParams(location.hash.split("?")[1]).get("tab");
  return tab === "score" || tab === "craft_essence" ? tab : "servant";
};
export const rosterLink = (kind: ItemKind) => "#roster?tab=" + kind;
export const ownedLink = (item: OwnedCopy, account: string) =>
  `#roster/${item.reference.kind === "servant" ? "servant" : "essence"}/${item.id}?account=${account}`;

type CollectionState = {query: string; classFilter: string; rarity: string; progression: string; sort: string; layout: "grid" | "list"; shown: number; scroll: number};
const defaultState: CollectionState = {query: "", classFilter: "", rarity: "", progression: "", sort: "name", layout: "grid", shown: pageSize, scroll: 0};
const collectionKey = (account: string, tab: Tab) => `chaldea-roster/${account}/${tab}`;
function previousCollection(account: string, tab: Tab): CollectionState {
  try {
    const stored = sessionStorage.getItem(collectionKey(account, tab));
    return stored ? {...defaultState, ...JSON.parse(stored)} : defaultState;
  } catch { return defaultState; }
}

export function Roster({detail, system, onChanged}: {detail: Detail; system: System; onChanged: () => Promise<void>}) {
  const {profile, servants, craft_essences} = detail.account;
  const [tab, setTab] = useState<Tab>(rosterTab);
  const [initial] = useState(() => previousCollection(profile.id, rosterTab()));
  const [selection, setSelection] = useState(() => new URLSearchParams(location.hash.split("?")[1]).get("copy") ?? "");
  const [catalogOpen, setCatalogOpen] = useState(false);
  const [query, setQuery] = useState(initial.query);
  const [classFilter, setClassFilter] = useState(initial.classFilter);
  const [rarity, setRarity] = useState(initial.rarity);
  const [progression, setProgression] = useState(initial.progression);
  const [sort, setSort] = useState(initial.sort);
  const [layout, setLayout] = useState<"list" | "grid">(initial.layout);
  const [shown, setShown] = useState(initial.shown);
  useLayoutEffect(() => {
    if (initial.scroll) window.scrollTo(0, initial.scroll);
  }, [initial]);
  const base = "/accounts/" + profile.id;
  const isServant = tab === "servant";
  const items = isServant ? servants : craft_essences;
  const active = items.find(item => item.id === selection);
  const itemPath = isServant ? "servants" : "essences";
  const snapshots = system.snapshots.filter(entry => entry.region === profile.region);
  const entries = useMemo(() => new Map(detail.catalog.flatMap(group =>
    group.entries.map(entry => [referenceKey(entry.reference), entry] as const))), [detail.catalog]);
  const catalog = items.map(item => ({item, entry: entries.get(referenceKey(item.reference))}));
  const copies = new Map<string, number>();
  for (const item of items) copies.set(item.reference.catalog_id, (copies.get(item.reference.catalog_id) ?? 0) + 1);
  const classNames = [...new Set(catalog.flatMap(({entry}) => entry?.class_name ? [entry.class_name] : []))].sort();
  const searchTerm = query.trim().toLocaleLowerCase();
  const filtered = catalog.filter(({item, entry}) => {
    const name = (entry?.name ?? item.reference.catalog_id).toLocaleLowerCase();
    const progress = "np_level" in item ? item.np_level.value : item.limit_break.value;
    const hasUnknown = [item.level.value, item.level_cap.value, item.hp.value, item.atk.value, progress].some(value => value === null);
    return (name.includes(searchTerm) || item.id.includes(searchTerm))
      && (!classFilter || entry?.class_name === classFilter) && (!rarity || entry?.rarity === Number(rarity))
      && (!progression || (progression === "unknown" ? hasUnknown : progress === Number(progression)));
  }).sort((left, right) => {
    const byName = (left.entry?.name ?? left.item.reference.catalog_id).localeCompare(right.entry?.name ?? right.item.reference.catalog_id);
    if (sort === "level") return (right.item.level.value ?? -1) - (left.item.level.value ?? -1) || byName;
    if (sort === "rarity") return (right.entry?.rarity ?? -1) - (left.entry?.rarity ?? -1) || byName;
    return byName;
  });

  function changeFilter(change: (value: string) => void, value: string) {
    change(value);
    setShown(pageSize);
  }

  function saveCollection() {
    sessionStorage.setItem(collectionKey(profile.id, tab), JSON.stringify(
      {query, classFilter, rarity, progression, sort, layout, shown, scroll: window.scrollY},
    ));
  }

  return <>
    <PageTitle title="My Chaldea" description="Your Servants, Craft Essences and Class Score.">
      <a className="secondary" href="#roster/scanner">Spirit Origin Scanner</a>
      <a className="secondary" href="#roster/story">Story setup</a>
      {tab === "craft_essence" && <a className="secondary" href="#essences">Craft Essence archive</a>}
      {tab !== "score" && <button className="primary" onClick={() => setCatalogOpen(true)}><Icon name="plus"/> Add from catalog</button>}
    </PageTitle>
    <div className="tabbar" aria-label="Roster categories">
      {([["servant", "Servants"], ["craft_essence", "Craft Essences"], ["score", "Class Score"]] as const).map(([id, label]) =>
        <button key={id} aria-pressed={tab === id} onClick={() => {
          if (id === tab) return;
          saveCollection();
          const stored = previousCollection(profile.id, id);
          history.replaceState(null, "", "#roster?tab=" + id);
          setTab(id); setQuery(stored.query); setClassFilter(stored.classFilter); setRarity(stored.rarity);
          setProgression(stored.progression);
          setSelection(""); setShown(stored.shown); setSort(stored.sort); setLayout(stored.layout);
        }}>{label}</button>)}
    </div>
    {tab === "score" ? <ClassScore detail={detail} base={base} onChanged={onChanged}/> :
      <section className="collection-layout" aria-label={isServant ? "Owned Servants" : "Owned Craft Essences"}>
        <div className="filters">
          <label className="wide-control">Search collection<input value={query} onChange={event => changeFilter(setQuery, event.target.value)} placeholder="Name or copy ID"/></label>
          {isServant && classNames.length > 0 && <label>Class<select value={classFilter} onChange={event => changeFilter(setClassFilter, event.target.value)}><option value="">All classes</option>{classNames.map(name => <option key={name}>{name}</option>)}</select></label>}
          <label>Rarity<select value={rarity} onChange={event => changeFilter(setRarity, event.target.value)}><option value="">All rarities</option>{[0, 1, 2, 3, 4, 5].map(value => <option key={value} value={value}>{value} ★</option>)}</select></label>
          <label>Development<select value={progression} onChange={event => changeFilter(setProgression, event.target.value)}>
            <option value="">All copies</option><option value="unknown">Missing attributes</option>
            {(isServant ? [1, 2, 3, 4, 5] : [0, 1, 2, 3, 4]).map(value =>
              <option key={value} value={value}>{isServant ? `NP ${value}` : value === 4 ? "Max Limit Break" : `Limit Break ${value}/4`}</option>)}
          </select></label>
          <label>Sort by<select value={sort} onChange={event => changeFilter(setSort, event.target.value)}><option value="name">Name</option><option value="level">Highest level</option><option value="rarity">Highest rarity</option></select></label>
          <label>View<select value={layout} onChange={event => setLayout(event.target.value as "list" | "grid")}><option value="grid">Cards</option><option value="list">List</option></select></label>
        </div>
        {filtered.length ? <>
          <p className="collection-count">{Math.min(shown, filtered.length)} of {filtered.length} {filtered.length === 1 ? "copy" : "copies"}</p>
          <ul className={"owned-list " + layout}>{filtered.slice(0, shown).map(({item, entry}) =>
            <li key={item.id}><CollectionCard item={item} entry={entry} copies={copies.get(item.reference.catalog_id) ?? 1}
              onOpen={() => {
                if (isSynthetic(item)) setSelection(item.id);
                else {
                  saveCollection();
                  location.hash = ownedLink(item, profile.id);
                }
              }}/></li>)}</ul>
          {shown < filtered.length && <button className="secondary" onClick={() => setShown(shown + pageSize)}>Show more copies</button>}
        </> : <div className="empty-state"><Icon name="roster"/><h2>{items.length ? "No matching copies" : "Your collection awaits"}</h2>
          <p>{items.length ? "Try changing the name, class or rarity filters." : "Review your video scan or register a copy from the catalog."}</p>
          {!items.length && <a className="secondary" href="#roster/scanner">Review video scan</a>}
          {!items.length && <button className="secondary" onClick={() => setCatalogOpen(true)}>Browse catalog</button>}
        </div>}
      </section>}
    {catalogOpen && tab !== "score" && <CatalogSheet kind={tab} region={profile.region} snapshots={snapshots}
      path={base + "/" + itemPath} onAdded={onChanged} onDismiss={() => setCatalogOpen(false)}/>}
    {active && <CopyDetails key={active.id} item={active} entry={catalogEntry(detail, active.reference)}
      path={base + "/" + itemPath + "/" + active.id} onChanged={onChanged} onDismiss={() => {
        setSelection("");
        if (location.hash.includes("?copy=")) history.replaceState(null, "", "#roster");
      }}/>}
  </>;
}

function CollectionCard({item, entry, copies, onOpen}: {item: OwnedCopy; entry?: Entry; copies: number; onOpen: () => void}) {
  const servant = "np_level" in item ? item : null;
  const name = entry?.name ?? item.reference.catalog_id;
  return <button className={"owned-row " + (servant ? "owned-servant-card" : "owned-essence-card")} onClick={onOpen}>
    <Heraldry entry={entry} kind={servant ? "servant" : "essence"} synthetic={isSynthetic(item)}/>
    <span className="copy-caption">
      <span className="class-line">{servant && entry?.class_name && <ServantClassIcon className={entry.class_name}/>}
        {entry?.class_name ?? (isSynthetic(item) ? "Synthetic" : servant ? "Class unrecorded" : "Craft Essence")}
        {entry?.rarity != null && <span className="rarity" aria-label={entry.rarity + " stars"}>{entry.rarity ? "★".repeat(entry.rarity) : "0 ★"}</span>}</span>
      <strong>{name}</strong>
      <span className="card-facts"><span>{item.level.value === null ? "Level unknown" : "Lv. " + item.level.value + (item.level_cap.value === null ? "" : "/" + item.level_cap.value)}</span>
        {servant && <span>{servant.np_level.value === null ? "NP unknown" : "NP " + servant.np_level.value}</span>}</span>
      {servant && <span className="card-skills">{servant.active_skills.length ? "Skills " + servant.active_skills.map(skill => skill.level.value ?? "unknown").join(" / ") : "Skills unrecorded"}</span>}
      {!servant && "limit_break" in item && <>
        <span className="card-skills">{item.limit_break.value === null ? "Limit Break unknown" :
          <><span className="limit-markers" aria-hidden="true">{[0, 1, 2, 3].map(index => index < (item.limit_break.value ?? 0) ? "◆" : "◇").join("")}</span>
            {" "}{item.limit_break.value === 4 ? "Max Limit Break" : `LB ${item.limit_break.value}/4`}</>}</span>
        {(item.atk.value !== null || item.hp.value !== null) && <span className="card-facts">
          <span>ATK {item.atk.value ?? "—"}</span><span>HP {item.hp.value ?? "—"}</span></span>}
      </>}
      {copies > 1 && <small>{copies} owned copies</small>}
    </span>
  </button>;
}

function CatalogSheet({kind, region, snapshots, path, onAdded, onDismiss}: {
  kind: ItemKind; region: string; snapshots: System["snapshots"]; path: string;
  onAdded: () => Promise<void>; onDismiss: () => void;
}) {
  const [snapshot, setSnapshot] = useState("");
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<{items: Entry[]; total: number; query: string} | null>(null);
  const [added, setAdded] = useState("");
  const action = useAction();
  const selected = snapshots.find(item => item.snapshot_id === snapshot) ?? snapshots[0];

  async function search(name: string, append = false) {
    if (!selected) return;
    const params = new URLSearchParams({snapshot: selected.snapshot_id, name, kind, offset: String(append ? result?.items.length ?? 0 : 0)});
    const response = await api<{items: Entry[]; total: number}>("/catalog/" + region + "/entries?" + params);
    setResult({items: append ? [...(result?.items ?? []), ...response.items] : response.items, total: response.total, query: name});
  }

  return <Modal title="Catalog search" onDismiss={onDismiss}>
    <p role="status" className="catalog-confirmation">{added}</p>
    {action.failure && <p className="notice error" role="alert">{action.failure}</p>}
    {selected ? <form onSubmit={event => {event.preventDefault(); setAdded(""); void action.run(() => search(query));}}>
      <label>Catalog snapshot<select disabled={action.busy} value={selected.snapshot_id} onChange={event => {
        setSnapshot(event.target.value); setResult(null); setAdded("");
      }}>{snapshots.map(item => <option key={item.snapshot_id} value={item.snapshot_id}>{item.synthetic ? "Synthetic catalog" : "Atlas · " + (item.upstream_version ?? item.snapshot_id)}</option>)}</select></label>
      <label>Find by name<input value={query} onChange={event => setQuery(event.target.value)} placeholder={kind === "servant" ? "Servant name" : "Craft Essence name"}/></label>
      <button className="primary" disabled={action.busy}>Search catalog</button>
    </form> : <p>No catalog installed for {region}. <a href="#settings" onClick={onDismiss}>Open Settings</a> to sync Atlas or load the synthetic catalog.</p>}
    {result && (result.items.length ? <ul className="catalog-results">{result.items.map(entry =>
      <li key={entry.reference.catalog_id}><Heraldry entry={entry} kind={kind === "servant" ? "servant" : "essence"} synthetic={selected?.synthetic}/>
        <span><strong>{entry.name}</strong><small>{entry.class_name ?? (selected?.synthetic ? "Synthetic entry" : entry.reference.catalog_id)}</small></span>
        <button disabled={action.busy} onClick={() => void action.run(async () => {
          await api(path, {method: "POST", body: {catalog_id: entry.reference.catalog_id, snapshot_id: entry.reference.snapshot_id}});
          await onAdded();
          setAdded(entry.name + " added to your collection.");
        })}>Add copy<span className="sr-only"> of {entry.name}</span></button>
      </li>)}</ul> : <p className="empty">No catalog entries match this search.</p>)}
    {result && result.items.length < result.total && <button disabled={action.busy} onClick={() => void action.run(() => search(result.query, true))}>More catalog results</button>}
  </Modal>;
}

function CopyDetails({item, entry, path, onChanged, onDismiss}: {
  item: OwnedCopy; entry?: Entry; path: string; onChanged: () => Promise<void>; onDismiss: () => void;
}) {
  return <Modal title={entry?.name ?? item.reference.catalog_id} onDismiss={onDismiss}>
    <div className="character-profile"><Heraldry entry={entry} kind={"np_level" in item ? "servant" : "essence"} synthetic={isSynthetic(item)}/>
      <div><span className="tag">{item.reference.region}</span><p>{entry?.class_name}</p>
        <p>Owned copy {item.id.slice(0, 8)}</p>{entry?.rarity != null && <p className="rarity">{entry.rarity} ★</p>}</div>
    </div>
    <OwnedCopyPanel item={item} path={path} onChanged={onChanged} onRemoved={onDismiss}/>
  </Modal>;
}

export function OwnedDossierContext({item, detail, onChanged}: {item: OwnedCopy; detail: Detail; onChanged: () => Promise<void>}) {
  const profile = detail.account.profile;
  const type = item.reference.kind === "servant" ? "servants" : "essences";
  const copies = detail.account[type === "servants" ? "servants" : "craft_essences"].filter(copy =>
    copy.reference.region === item.reference.region && copy.reference.catalog_id === item.reference.catalog_id);
  const back = rosterLink(item.reference.kind);
  return <section className="owned-dossier panel" id="owned-copy-details" aria-label="Owned copy details">
    <div className="panel-heading"><h2>{type === "servants" ? "My Spirit Origin" : "My copy"}</h2><a className="secondary" href={back}>Back to my collection</a></div>
    {copies.length > 1 && <label>Owned copy
      <select aria-label="Owned copy" value={item.id} onChange={event => {
        const next = copies.find(copy => copy.id === event.target.value);
        if (next) location.hash = ownedLink(next, profile.id);
      }}>{copies.map((copy, index) => <option value={copy.id} key={copy.id}>
        Copy {index + 1} · {copy.level.value === null ? "Level unknown" : "Lv. " + copy.level.value}
        {"np_level" in copy && copy.np_level.value !== null ? " · NP " + copy.np_level.value : ""}
      </option>)}</select>
    </label>}
    <OwnedCopyPanel key={item.id} item={item} path={`/accounts/${profile.id}/${type}/${item.id}`}
      onChanged={onChanged} onRemoved={() => {location.hash = back;}}/>
  </section>;
}

function OwnedCopyPanel({item, path, onChanged, onRemoved}: {
  item: OwnedCopy; path: string; onChanged: () => Promise<void>; onRemoved: () => void;
}) {
  const [view, setView] = useState<CopyView>("Overview");
  const [editing, setEditing] = useState(false);
  const servant = "np_level" in item ? item : null;
  const tabs: CopyView[] = servant ? ["Overview", "Skills", "Append Skills", "Development", "Evidence"] : ["Overview", "Evidence"];
  const stats = [["Level", item.level], ["Level cap", item.level_cap], ["ATK", item.atk], ["HP", item.hp],
    ...(servant ? [["NP level", servant.np_level], ["Ascension", servant.ascension]] as const :
      "limit_break" in item ? [["Limit break", item.limit_break]] as const : [])] as const;
  return <>
    <div className="tabbar detail-tabs" aria-label="Copy details">{tabs.map(tab =>
      <button key={tab} aria-pressed={view === tab} onClick={() => {setView(tab); setEditing(false);}}>{tab}</button>)}</div>
    {view === "Overview" && (editing ? <section className="copy-panel"><h3>Edit attributes</h3>
      <OwnedEditor item={item} path={path} onChanged={onChanged} onRemoved={onRemoved}/>
      <button className="quiet" type="button" onClick={() => setEditing(false)}>Back to overview</button>
    </section> : <><dl className="stat-grid">{stats.map(([label, evidence]) =>
      <div key={label}><dt>{label}</dt><dd>{evidence.value ?? "Unknown"}</dd>
        {"limit_break" in item && label === "Limit break" && evidence.value === 4 && <small>Max Limit Break</small>}
        {evidence.status === "derived" && <small>Derived from Atlas growth</small>}</div>)}</dl>
      <button className="primary" onClick={() => setEditing(true)}>Edit attributes</button></>)}
    {servant && (view === "Skills" || view === "Append Skills") &&
      <Skills key={view + item.updated_at} item={servant} path={path} kind={view === "Skills" ? "active" : "append"} onChanged={onChanged}/>}
    {view === "Development" && <div className="detail-split"><p>Plan material requirements for this owned copy and a specific target.</p>
      <a className="button primary" href={"#progress?copy=" + item.id}>Plan an upgrade <Icon name="arrow"/></a></div>}
    {view === "Evidence" && <div className="detail-split">
      <ul className="source-list">{stats.map(([label, evidence]) => <li key={label}>
        <span>{label}<strong>{evidence.status}</strong></span>
        {evidence.provenance?.observation_reference && <small>{evidence.provenance.observation_reference}</small>}
      </li>)}</ul>
      <details><summary>Source identifiers</summary><dl className="system-list"><div><dt>Owned UUID</dt><dd>{item.id}</dd></div>
        <div><dt>Snapshot</dt><dd>{item.reference.snapshot_id}</dd></div><div><dt>Catalog ID</dt><dd>{item.reference.catalog_id}</dd></div></dl></details>
    </div>}
  </>;
}

function OwnedEditor({item, path, onChanged, onRemoved}: {
  item: Servant | Essence; path: string; onChanged: () => Promise<void>; onRemoved: () => void;
}) {
  const action = useAction();
  const fieldPrefix = useId();
  const [remove, setRemove] = useState(false);
  const [saved, setSaved] = useState(false);
  const baseFields = [{key: "level", label: "Level", evidence: item.level}, {key: "level_cap", label: "Level cap", evidence: item.level_cap},
    {key: "atk", label: "ATK", evidence: item.atk}, {key: "hp", label: "HP", evidence: item.hp}];
  const fields = "np_level" in item ? [...baseFields, {key: "np_level", label: "NP level", evidence: item.np_level},
    {key: "ascension", label: "Ascension", evidence: item.ascension}] :
    [...baseFields, {key: "limit_break", label: "Limit break", evidence: item.limit_break}];
  return <>
    {action.failure && <p role="alert" className="notice error">{action.failure}</p>}
    {saved && <p role="status" className="notice success">Saved confirmed attributes.</p>}
    <form key={item.updated_at} onSubmit={event => {
      event.preventDefault();
      const values = new FormData(event.currentTarget);
      const stats = Object.fromEntries(fields.flatMap(field => {
        const value = String(values.get(field.key) ?? "").trim();
        return value && Number(value) !== field.evidence.value ? [[field.key, Number(value)]] : [];
      }));
      void action.run(async () => {
        if (!Object.keys(stats).length) throw new Error("Change at least one attribute.");
        await api(path, {method: "PATCH", body: {stats, expected_updated_at: item.updated_at}});
        setSaved(true);
        await onChanged();
      });
    }}>
      <div className="field-grid">{fields.map(field => {
        const id = fieldPrefix + field.key;
        return <div className="evidence-field" key={field.key}>
          <label htmlFor={id}>{field.label}</label>
          <input id={id} aria-describedby={id + "-status"} name={field.key} type="number" min={0} step={1}
            defaultValue={field.evidence.value ?? ""} placeholder="Unknown"/>
          <small id={id + "-status"}>{field.evidence.status}</small>
        </div>;
      })}</div>
      <button className="primary" disabled={action.busy}>Save attributes</button>
    </form>
    <div className="remove-row">
      {remove ? <><span>Remove this owned copy?</span><button className="danger" disabled={action.busy} onClick={() => void action.run(async () => {
        await api(path, {method: "DELETE"}); onRemoved(); await onChanged();
      })}>Confirm removal</button><button onClick={() => setRemove(false)}>Cancel</button></> :
        <button className="quiet" onClick={() => setRemove(true)}>Remove copy</button>}
    </div>
  </>;
}

function Skills({item, path, kind, onChanged}: {item: Servant; path: string; kind: "active" | "append"; onChanged: () => Promise<void>}) {
  const action = useAction();
  const [locked, setLocked] = useState(false);
  const skills = kind === "active"
    ? item.active_skills.map(skill => ({id: skill.skill_id, text: skill.level.value ?? "Unknown"}))
    : item.append_skills.map(skill => ({id: skill.skill_id, text: skill.progress.value?.level ?? skill.progress.value?.state ?? "Unknown"}));
  return <>
    {skills.length ? <ul className="source-list">{skills.map(skill => <li key={skill.id}>
      <span className="skill-value"><Heraldry kind="skill"/>{skill.id}</span><strong>{skill.text}</strong>
    </li>)}</ul> : <p className="empty">No confirmed {kind === "active" ? "active" : "Append"} skill levels.</p>}
    <details><summary>Edit {kind === "active" ? "active skill" : "Append Skill"}</summary>
    {action.failure && <p className="notice error" role="alert">{action.failure}</p>}
    <form onSubmit={event => {
      event.preventDefault();
      const values = new FormData(event.currentTarget);
      void action.run(async () => {
        await api(`${path}/skill`, {method: "PUT", body: {
          kind, skill_id: values.get("skill"), level: kind === "append" && locked ? null : Number(values.get("level")),
          expected_updated_at: item.updated_at,
        }});
        await onChanged();
      });
    }}>
      <div className="field-grid">
        <label>Skill ID<input name="skill" maxLength={96} required/></label>
        <label>Skill level<input name="level" type="number" min={1} step={1} required={kind === "active" || !locked} disabled={kind === "append" && locked}/></label>
      </div>
      {kind === "append" && <label className="checkbox"><input type="checkbox" checked={locked} onChange={event => setLocked(event.target.checked)}/> Confirm locked Append Skill</label>}
      <button disabled={action.busy}>Save skill</button>
    </form>
    </details>
  </>;
}

function ClassScore({detail, base, onChanged}: {detail: Detail; base: string; onChanged: () => Promise<void>}) {
  const action = useAction();
  const scores = detail.account.class_scores;
  return <section className="panel">
    <h2>Class Score effects</h2>
    {scores.length === 0 && <p className="empty">No Class Score evidence has been entered.</p>}
    {scores.map(score => <div key={score.class_id}><h3>{score.class_id}</h3><ul className="source-list">
      {score.effects.map(effect => <li key={effect.effect_id}><span>{effect.effect_id}</span><span>{effect.magnitude.value ?? "Unknown"} {effect.unit}</span></li>)}
    </ul></div>)}
    {action.failure && <p role="alert" className="notice error">{action.failure}</p>}
    <form onSubmit={event => {
      event.preventDefault();
      const values = Object.fromEntries(new FormData(event.currentTarget));
      void action.run(async () => {
        await api(`${base}/class-score`, {method: "PUT", body: {...values, value: String(values.value).trim() || null}});
        await onChanged();
      });
    }}>
      <div className="field-grid"><label>Class ID<input name="class_id" required/></label><label>Effect ID<input name="effect_id" required/></label>
        <label>Unit<input name="unit" required placeholder="percent"/></label><label>Confirmed value<input name="value" inputMode="decimal" placeholder="Unknown"/></label>
      </div><button className="primary" disabled={action.busy}>Save effect</button>
    </form>
  </section>;
}

export function Preferences({profile, base, onProfile}: {profile: Profile; base: string; onProfile: (profile: Profile) => Promise<void>}) {
  const action = useAction();
  return <form key={JSON.stringify(profile)} onSubmit={event => {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const cost = String(values.get("cost")).trim();
    void action.run(async () => {
      const updated = await api<Profile>(base, {method: "PATCH", body: {
        name: values.get("name"), team_cost: cost ? Number(cost) : null, spoilers: values.get("spoilers"),
      }});
      await onProfile(updated);
    });
  }}>
    {action.failure && <p className="notice error" role="alert">{action.failure}</p>}
    <div className="field-grid">
      <label>Display name<input name="name" defaultValue={profile.display_name} required/></label>
      <label>Team cost limit<input aria-label="Team cost limit" name="cost" type="number" min={1} defaultValue={profile.team_cost_limit.value ?? ""} placeholder="Unknown"/></label>
      <label>JP spoilers<select name="spoilers" defaultValue={profile.spoiler_preference}><option value="hide">Hidden</option><option value="show">Allowed</option></select></label>
    </div>
    <button className="primary" disabled={action.busy}>Save preferences</button>
  </form>;
}
