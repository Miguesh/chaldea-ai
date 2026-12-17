import {useEffect, useState, type ReactNode} from "react";
import {api, apiPath, catalogEntry} from "../client";
import {sampleImage, type ArtworkSample} from "../cinematicTheme";
import {essenceExhibition} from "../environments";
import type {Detail, Essence} from "../types";
import {Icon, Modal} from "../ui";
import {EnvironmentScenery} from "./EnvironmentScenery";
import {GeneratedLandscape, useExhibitionArt} from "./ExhibitionArt";
import {OwnedDossierContext, ownedLink} from "./Roster";

type Category = "standard" | "event" | "bond" | "gift" | "experience" | "other";
const categories: Record<Category, string> = {
  standard: "Standard", event: "Event and campaign", bond: "Bond", gift: "Valentine gift",
  experience: "Enhancement material", other: "Other",
};
type Card = {id: number; number: number; name: string; rarity: number; cost: number; category: Category};
type Release = {revision: string; source: string; verified_at: string};
type Page = {release: Release; total: number; items: Card[]};
type Dossier = {release: Release; record: {
  card: Card; max_level: number; growth: {category: Category; caps: (number | null)[]; atk: number[]; hp: number[]};
  effects: {id: number; name: string; description: string; limit_break: number}[];
  illustrator: string | null; lore: string[];
}};
const archivePageSize = 24;

function EssenceThumbnail({card, revision}: {card: Card; revision: string}) {
  const [failed, setFailed] = useState(false);
  const source = `${apiPath}/gallery/NA/essences/${card.id}/art?purpose=thumbnail&revision=${revision}`;
  return <span className="essence-art essence-art-thumbnail">
    {failed ? <span className="art-fallback"><Icon name="essence"/><small>Illustration unavailable</small></span> :
      <img src={source} alt="" loading="lazy" decoding="async" onError={() => setFailed(true)}/>}
  </span>;
}

function ArchiveLayout({children}: {children: ReactNode}) {
  return <div className="essence-archive">{children}</div>;
}

export function EssenceArchive({detail}: {detail: Detail | null}) {
  const storageKey = "chaldea-essence-archive";
  const [initial] = useState(() => {
    try {return JSON.parse(sessionStorage.getItem(storageKey) ?? "{}") as Partial<{name: string; category: string; rarity: string; offset: number; scroll: number}>;}
    catch {return {};}
  });
  const [name, setName] = useState(initial.name ?? "");
  const [category, setCategory] = useState(initial.category ?? "");
  const [rarity, setRarity] = useState(initial.rarity ?? "");
  const [offset, setOffset] = useState(initial.offset ?? 0);
  const [result, setResult] = useState<Page | null>(null);
  const [error, setError] = useState("");
  const [restored, setRestored] = useState(false);
  useEffect(() => {
    let current = true;
    const search = new URLSearchParams({name, offset: String(offset), limit: String(archivePageSize)});
    if (category) search.set("category", category);
    if (rarity) search.set("rarity", rarity);
    setError("");
    const ready = setTimeout(() => void api<Page>("/gallery/NA/essences?" + search).then(page => {
      if (current) setResult(page);
    }).catch((failure: Error) => {if (current) {setResult(null); setError(failure.message);}}), 120);
    return () => {current = false; clearTimeout(ready);};
  }, [name, category, rarity, offset]);
  useEffect(() => {
    if (result && !restored) {
      if (initial.scroll) window.scrollTo(0, initial.scroll);
      setRestored(true);
    }
  }, [result, restored, initial]);
  const owned = new Set(detail?.account.craft_essences.filter(copy => copy.reference.region === "NA").map(copy => copy.reference.catalog_id));
  return <ArchiveLayout>
    <header className="archive-heading">
      <div><p className="scene-kicker">North America · Atlas Academy</p><h1>Craft Essences</h1></div>
      {detail && <a className="secondary" href="#roster?tab=craft_essence">My Craft Essences</a>}
    </header>
    <div className="filters archive-filters">
      <label className="wide-control">Search Craft Essences<input type="search" value={name} onChange={event => {setOffset(0); setName(event.target.value);}}/></label>
      <label>Category<select value={category} onChange={event => {setOffset(0); setCategory(event.target.value);}}>
        <option value="">All categories</option>{Object.entries(categories).map(([key, label]) => <option value={key} key={key}>{label}</option>)}
      </select></label>
      <label>Rarity<select value={rarity} onChange={event => {setOffset(0); setRarity(event.target.value);}}>
        <option value="">All rarities</option>{[0, 1, 2, 3, 4, 5].map(value => <option value={value} key={value}>{value} ★</option>)}
      </select></label>
    </div>
    {error && <p role="alert" className="notice">{error} <a href="#settings">Open Atlas Library</a></p>}
    {!result && !error && <p role="status">Reading the installed catalog…</p>}
    {result && <>
      <p className="collection-count" role="status">{result.total.toLocaleString()} Craft Essences · Atlas {result.release.revision}</p>
      <ul className="essence-grid">{result.items.map(card => <li key={card.id}>
        <a href={`#essences/NA/${card.id}`} className="essence-tile" onClick={() =>
          sessionStorage.setItem(storageKey, JSON.stringify({name, category, rarity, offset, scroll: window.scrollY}))}>
          <EssenceThumbnail key={result.release.revision} card={card} revision={result.release.revision}/>
          <span className="essence-tile-copy"><span className="rarity" aria-label={`${card.rarity} stars`}>{"★".repeat(card.rarity)}</span>
            <strong>{card.name}</strong><small>{categories[card.category]}{owned.has(String(card.id)) && " · Owned"}</small></span>
        </a>
      </li>)}</ul>
      {!result.total && <p>No Craft Essences match these filters.</p>}
      {result.total > archivePageSize && <nav className="archive-pagination" aria-label="Craft Essence pages">
        <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - archivePageSize))}>Previous page</button>
        <span>Page {Math.floor(offset / archivePageSize) + 1} of {Math.ceil(result.total / archivePageSize)}</span>
        <button disabled={offset + archivePageSize >= result.total} onClick={() => setOffset(offset + archivePageSize)}>Next page</button>
      </nav>}
    </>}
  </ArchiveLayout>;
}

function ArtworkViewer({source, name, onClose}: {source: string; name: string; onClose: () => void}) {
  const [native, setNative] = useState(false);
  return <Modal title={name} onDismiss={onClose}>
    <div className="artwork-viewer">
      <div className="actions">
        <button type="button" aria-pressed={native} onClick={() => setNative(!native)}>{native ? "Fit to window" : "Actual size"}</button>
        <a className="text-link" href={source} target="_blank" rel="noreferrer">Open original file ↗</a>
      </div>
      <div className="artwork-viewport" data-native={native} role="region" aria-label="Full-resolution illustration" tabIndex={0}>
        <img src={source} alt={name}/>
      </div>
    </div>
  </Modal>;
}

function EssenceExhibition({record, release, owned, hasCopies}: {
  record: Dossier["record"]; release: Release; owned?: Essence; hasCopies: boolean;
}) {
  const [sample, setSample] = useState<ArtworkSample>();
  const [failed, setFailed] = useState(false);
  const [showOriginal, setShowOriginal] = useState(false);
  const {card} = record;
  const {family, world} = essenceExhibition(card, sample);
  const scene = useExhibitionArt(card.id, release.revision, card.category !== "experience");
  const source = `${apiPath}/gallery/NA/essences/${card.id}/art?purpose=full&revision=${release.revision}`;
  return <header className="essence-dossier-hero artwork-exhibition" data-family={family} data-world={world}
    data-wide-art={sample?.wide || undefined} data-art-available={!failed}>
    <EnvironmentScenery world={world}/>
    {scene && <GeneratedLandscape key={scene.revision_id} scene={scene}/>}
    <div className="essence-dossier-intro">
      <p className="scene-kicker">{owned ? "My Chaldea" : "Craft Essence archive"} · No. {card.number || "—"}</p>
      <h1>{card.name}</h1>
      <p className="essence-metadata"><span className="rarity" aria-label={`${card.rarity} stars`}>{"★".repeat(card.rarity)}</span>
        <span>{categories[card.category]}</span><span>{card.cost} cost</span>{!owned && hasCopies && <span>Owned</span>}</p>
      {owned && <p className="owned-hero-state">
        {owned.level.value === null ? "Level unknown" : `Lv. ${owned.level.value}${owned.level_cap.value === null ? "" : "/" + owned.level_cap.value}`}
        {" · "}{owned.limit_break.value === null ? "Limit Break unknown" : owned.limit_break.value === 4 ? "Max Limit Break" : `Limit Break ${owned.limit_break.value}/4`}
      </p>}
      <div className="exhibition-actions">
        <button type="button" className="exhibition-action" onClick={() => document.getElementById("essence-record")?.scrollIntoView()}>
          View record <span aria-hidden="true">↓</span>
        </button>
        {!failed && <button type="button" className="exhibition-action" onClick={() => setShowOriginal(true)}>
          View full artwork <span aria-hidden="true">↗</span>
        </button>}
      </div>
    </div>
    <figure className="exhibition-piece">
      {failed ? <span className="art-fallback"><Icon name="essence"/><small>Illustration unavailable</small></span> :
        <button type="button" className="exhibition-artwork" aria-label={`View full artwork for ${card.name}`} onClick={() => setShowOriginal(true)}>
          <img src={source} alt={card.name + " original illustration"} decoding="async" fetchPriority="high"
            onLoad={event => setSample(sampleImage(event.currentTarget))} onError={() => setFailed(true)}/>
        </button>}
      {!failed && <figcaption>{record.illustrator && record.illustrator !== "---" ? `Illustration by ${record.illustrator} · ` : ""}Atlas Academy</figcaption>}
    </figure>
    {showOriginal && <ArtworkViewer source={source} name={card.name} onClose={() => setShowOriginal(false)}/>}
  </header>;
}

export function EssenceDossier({catalogId, detail, owned, onChanged}: {
  catalogId: string; detail: Detail | null; owned?: Essence; onChanged: () => Promise<void>;
}) {
  const [result, setResult] = useState<Dossier | null>(null);
  const [error, setError] = useState("");
  const snapshot = owned?.reference.snapshot_id.match(/^atlas-nice-v1-([a-f0-9]{6,64})$/)?.[1];
  const isNA = !owned || owned.reference.region === "NA";
  useEffect(() => {
    let current = true;
    if (isNA) {
      void api<Dossier>(`/gallery/NA/essences/${catalogId}${snapshot ? "?revision=" + snapshot : ""}`)
        .then(value => {if (current) setResult(value);})
        .catch((failure: Error) => {if (current) setError(failure.message);});
    }
    return () => {current = false;};
  }, [catalogId, snapshot, isNA]);
  const entry = owned && detail ? catalogEntry(detail, owned.reference) : undefined;
  const context = owned && detail ? <OwnedDossierContext item={owned} detail={detail} onChanged={onChanged}/> : null;
  if (!result) return <ArchiveLayout><a className="text-link" href={owned ? "#roster?tab=craft_essence" : "#essences"}>Back to Craft Essences</a>
    <h1>{entry?.name ?? "Craft Essence record"}</h1>
    {error || !isNA ? <><p className="notice">{isNA ? error : "A local JP artwork release is unavailable."}</p>{context}</> :
      <p role="status">Reading the local record…</p>}</ArchiveLayout>;

  const {release, record} = result;
  const {card, growth, effects} = record;
  const copies = detail?.account.craft_essences.filter(item => item.reference.region === "NA" && item.reference.catalog_id === catalogId) ?? [];
  const base = growth.category === "standard" || growth.category === "event" || growth.category === "bond";
  return <article className="essence-dossier">
    <nav className="dossier-links" aria-label="Craft Essence navigation">
      <a className="text-link" href={owned ? "#roster?tab=craft_essence" : "#essences"}>{owned ? "Back to my Craft Essences" : "Back to Craft Essences"}</a>
      {detail && !owned && copies.map((copy, index) => <a key={copy.id} className="secondary" href={ownedLink(copy, detail.account.profile.id)}>
        {copies.length === 1 ? "Open my copy" : `Open my copy ${index + 1}`}</a>)}
    </nav>
    <EssenceExhibition key={card.id + release.revision} record={record} release={release} owned={owned} hasCopies={copies.length > 0}/>
    <div className="essence-dossier-sections" id="essence-record">
      {context}
      <section id="essence-effects" className="essence-record-block"><h2>Effects</h2>
        {effects.length ? <ul className="effect-list">{effects.map(effect => <li key={`${effect.id}/${effect.limit_break}/${effect.description}`}>
          <h3>{effect.name}</h3><p className="class-line">{effect.limit_break === 4 ? "Max Limit Break" : effect.limit_break ? `Limit Break ${effect.limit_break}` : "Base effect"}</p>
          <p>{effect.description}</p>
        </li>)}</ul> : <p>No effects are recorded in this release.</p>}
      </section>
      <section className="essence-record-block"><h2>Catalog development</h2>
        {base ? <dl className="stat-grid">
          <div><dt>ATK at level 1</dt><dd>{growth.atk[0] ?? "Unknown"}</dd></div>
          <div><dt>HP at level 1</dt><dd>{growth.hp[0] ?? "Unknown"}</dd></div>
          <div><dt>ATK at level {record.max_level}</dt><dd>{growth.atk[record.max_level - 1] ?? "Unknown"}</dd></div>
          <div><dt>HP at level {record.max_level}</dt><dd>{growth.hp[record.max_level - 1] ?? "Unknown"}</dd></div>
        </dl> : <p>Combat growth is unavailable for this category.</p>}
        {growth.caps.some(cap => cap !== null) && <p>Level caps by Limit Break · {growth.caps.map(cap => cap ?? "—").join(" / ")}</p>}
      </section>
      {!!record.lore.length && <section className="essence-record-block essence-lore"><h2>Profile</h2>{record.lore.map((text, index) => <p key={index}>{text}</p>)}</section>}
      <details className="essence-record-block essence-lore"><summary>Catalog source</summary><p>NA · Atlas Academy {release.revision} · Verified {new Date(release.verified_at).toLocaleDateString()}</p>
        <a href={release.source} target="_blank" rel="noreferrer">Atlas Academy export</a></details>
    </div>
  </article>;
}
