import {useEffect, useState} from "react";
import {api} from "../client";
import {servantEnvironment} from "../environments";
import {atlasArtworkPage, atlasRecord, atlasSaintGraph, catalogPersona, favoriteServant, featuredRevision, featuredServants,
  personaFromId, saveFavoriteServant,
  type GalleryIdentity, type GalleryRecord, type Persona} from "../showcase";
import {approvedMedia, localPreview, standingFigures, type ShowcaseAsset} from "../showcaseMedia";
import type {Detail, Region, Servant} from "../types";
import {Icon, Modal, ServantClassIcon} from "../ui";
import {CinematicHero} from "./CinematicHero";
import {GalleryBrowser} from "./GalleryBrowser";
import {ownedLink} from "./Roster";
import {ServantFacts} from "./ServantFacts";

const standardAscensions = ["ascension-1", "ascension-2", "ascension-3", "ascension-4"];

function appearanceLabel(appearance: string, costumes: readonly string[]) {
  if (appearance === "ascension-4") return "Final ascension";
  if (appearance.startsWith("costume-")) return "Spiritron Dress " + (costumes.indexOf(appearance) + 1);
  return "Ascension " + appearance.split("-")[1];
}

function useArtworkRecord(region: Region, catalogId?: string, accountId?: string) {
  const [view, setView] = useState<{path: string; record?: GalleryRecord; error?: string} | null>(null);
  const params = accountId ? "?" + new URLSearchParams({account_id: accountId}) : "";
  const path = catalogId ? `/gallery/${region}/servants/${catalogId}${params}` : undefined;
  useEffect(() => {
    if (!path) return;
    const request = new AbortController();
    api<GalleryRecord>(path, undefined, request.signal)
      .then(record => setView({path, record}))
      .catch(error => {if (!request.signal.aborted) setView({path, error: error instanceof Error ? error.message : "Artwork record unavailable."});});
    return () => request.abort();
  }, [path]);
  return view?.path === path ? view : null;
}

function localSaintGraph(record: GalleryRecord | undefined, appearance: string, accountId?: string) {
  if (record?.local_previews && record.assets.some(asset => asset.family === "charaGraph" && asset.variant === appearance)) {
    return localPreview(String(record.servant.catalog_id), appearance, "card", accountId);
  }
}

function localPortrait(record: GalleryRecord | undefined, appearance: string, accountId?: string) {
  if (record?.local_previews && record.assets.some(asset => asset.family === "faces" && asset.variant === appearance)) {
    return localPreview(String(record.servant.catalog_id), appearance, "portrait", accountId);
  }
}

export function CommandScene({media, detail}: {media: readonly ShowcaseAsset[]; detail: Detail | null}) {
  const profile = detail?.account.profile;
  const favorite = favoriteServant(profile?.id);
  const allowed = favorite && (favorite.region === "NA" || profile?.region === "JP" || profile?.spoiler_preference === "show");
  const identity = allowed ? favorite : {region: "NA" as const, catalogId: "800100"};
  const view = useArtworkRecord(identity.region, identity.catalogId, profile?.id);
  const record = view?.record;
  const persona = record ? catalogPersona(record.servant) : featuredServants[0];
  const region = record?.servant.region ?? "NA";
  const variants = record ? [...new Set(record.assets.map(asset => asset.variant))]
    .filter(variant => variant.startsWith("ascension-")).sort((a, b) => b.localeCompare(a, "en-US", {numeric: true})) : ["ascension-1"];
  const candidates = variants.flatMap(variant => [
    standingFigures(media, region, persona.catalogId, variant)[0],
    approvedMedia(media, persona.catalogId, variant, ["card"], region), localSaintGraph(record, variant, profile?.id),
  ]).concat([approvedMedia(media, persona.catalogId, "ascension-1", ["portrait"], region), localPortrait(record, "ascension-1")]);
  const href = record ? `#servants/${region}/${persona.catalogId}` : "#servants/morgan";
  return <CinematicHero key={identity.region + identity.catalogId} className="command-scene" heading="command-heading"
    world={identity.catalogId === "800100" && identity.region === "NA" ? "command" :
      servantEnvironment(identity.catalogId, persona.name, record?.servant.facts)}
    candidates={candidates} classHint={persona.className} attribute={record?.servant.facts?.attribute ?? undefined}
    label={art => persona.name + " · " + appearanceLabel(art.variant, [])}>
      <div className="scene-content">
        <p className="scene-kicker">Fate/Grand Order companion</p>
        <h1 id="command-heading">Chaldea Security<br/>Organization</h1>
        <p className="scene-intro">Discover Spirit Origins, plan upgrades and prepare your operations.</p>
        <div className="command-feature"><span>Featured Servant</span><strong>{persona.name}</strong><span>{persona.className} · {region}</span></div>
        <div className="actions">
          <a className="button primary scene-action" href="#servants">Explore Servants <Icon name="arrow"/></a>
          <a className="button scene-action scene-secondary" href={href}>Open {persona.name}’s record</a>
        </div>
        <nav className="command-links" aria-label="Chaldea destinations"><a href="#essences">Craft Essence archive</a>
          {profile && <a href="#roster">My Chaldea</a>}<a href="#operations">Quest planning</a></nav>
      </div>
  </CinematicHero>;
}

export function ServantDossier({identity, detail, media, featuredId, context, fallbackTitle, ownedCopy}: {
  identity: GalleryIdentity; detail: Detail | null; media: readonly ShowcaseAsset[]; featuredId?: string;
  context?: React.ReactNode; fallbackTitle?: string; ownedCopy?: Servant;
}) {
  const view = useArtworkRecord(identity.region, identity.catalogId, detail?.account.profile.id);
  if (view?.record || featuredId) return <Showcase id={featuredId} record={view?.record} detail={detail} media={media} context={context} ownedCopy={ownedCopy}/>;
  return <div className="content-lane"><h1>{fallbackTitle ?? "Servant record"}</h1>
    {view?.error ? <p role="alert">{view.error}</p> : <p role="status">Reading the local artwork record…</p>}
    {view?.error && context}
    <a className="text-link" href="#servants">Browse Servants</a>
  </div>;
}

export function Showcase({id, detail, media, record, context, ownedCopy}: {
  id?: string; detail: Detail | null; media: readonly ShowcaseAsset[]; record?: GalleryRecord; context?: React.ReactNode; ownedCopy?: Servant;
}) {
  const [selected, setSelected] = useState(0);
  const [variant, setVariant] = useState("");
  const [part, setPart] = useState("");
  const persona = record ? catalogPersona(record.servant) : personaFromId(id) ?? featuredServants[selected];
  const dedicated = Boolean(id || record);
  const region = record?.servant.region ?? "NA";
  const profile = detail?.account.profile;
  const [favorite, setFavorite] = useState(() => favoriteServant(profile?.id));
  const spoilers = profile?.spoiler_preference === "show";
  const featuredView = useArtworkRecord(region, dedicated ? undefined : persona.catalogId, profile?.id);
  const previewRecord = record ?? featuredView?.record;
  const supplied = previewRecord ? previewRecord.assets.map(item => item.variant) :
    [...standardAscensions, ...persona.costumes.map(id => "costume-" + id)];
  const options = [...new Set(["ascension-1", ...supplied])]
    .filter(appearance => spoilers || appearance === "ascension-1" ||
      (region === "NA" && appearance.startsWith("ascension-")))
    .sort((a, b) => a.localeCompare(b, "en-US", {numeric: true}));
  const ascensions = options.filter(appearance => appearance.startsWith("ascension-"));
  const costumes = options.filter(appearance => appearance.startsWith("costume-"));
  const availableFigures = (appearance: string) => standingFigures(media, region, persona.catalogId, appearance);
  const chosen = options.includes(variant) ? variant : ascensions.at(-1) ?? "ascension-1";
  const localCard = (appearance: string) => localSaintGraph(previewRecord, appearance, profile?.id);
  const galleryCards = new Map(options.map(appearance => [appearance,
    approvedMedia(media, persona.catalogId, appearance, ["card"], region) ?? localCard(appearance)]));
  const chosenCard = galleryCards.get(chosen);
  const currentFigures = availableFigures(chosen);
  const fallbackFigures = chosenCard || currentFigures.length ? [] :
    [...ascensions].reverse().filter(appearance => chosen.startsWith("costume-") ||
      Number(appearance.split("-")[1]) < Number(chosen.split("-")[1]))
      .map(availableFigures).find(group => group.length > 0) ?? [];
  const figures = currentFigures.length ? currentFigures : fallbackFigures;
  const figure = figures.find(item => (item.part ?? "") === part) ?? figures[0];
  const portrait = approvedMedia(media, persona.catalogId, chosen, ["portrait"], region) ?? localPortrait(previewRecord, chosen, profile?.id);
  const basePortrait = approvedMedia(media, persona.catalogId, "ascension-1", ["portrait"], region) ?? localPortrait(previewRecord, "ascension-1", profile?.id);
  const candidates = [figure, chosenCard, localCard(chosen), portrait, galleryCards.get("ascension-1"), basePortrait];
  const isFavorite = favorite?.catalogId === persona.catalogId && favorite.region === region;
  const ownedCopies = detail?.account.servants.filter(copy => copy.reference.region === region && copy.reference.catalog_id === persona.catalogId) ?? [];

  function selectAppearance(appearance: string) {
    setVariant(appearance);
    setPart("");
  }

  function shift(index: number) {
    setVariant("");
    setPart("");
    setSelected((index + featuredServants.length) % featuredServants.length);
  }

  function scrollToRecord() {
    const record = document.getElementById("spirit-origin");
    record?.focus({preventScroll: true});
    record?.scrollIntoView({behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth"});
  }

  return <div className="showcase" data-persona={persona.id} data-servant-class={persona.className.toLowerCase()}
    data-catalog-id={persona.catalogId} data-region={region}>
    {!dedicated && <GalleryBrowser key={[profile?.id ?? "guest", profile?.spoiler_preference].join("/")} profile={profile} media={media}>
      <h1>Throne of Heroes</h1>
    </GalleryBrowser>}
    <CinematicHero key={region + persona.catalogId + chosen + part} className="servant-scene" heading="showcase-heading" classScenery
      world={servantEnvironment(persona.catalogId, persona.name, previewRecord?.servant.facts)}
      candidates={candidates} classHint={persona.className} attribute={record?.servant.facts?.attribute ?? undefined}
      label={art => (art.kind === "card" ? persona.name + " · Saint Graph · " : art.kind === "figure" ? "Standing figure · " : "Portrait · ") + appearanceLabel(art.variant, costumes)}>
        <div className="scene-content" key={persona.id}>
          <p className="scene-kicker">{context ? "My Chaldea" : "Throne of Heroes"}</p>
          {dedicated ? <h1 id="showcase-heading">{persona.name}</h1> :
            <><h1 id="showcase-heading" className="sr-only">Servant archive</h1><h2 className="showcase-name">{persona.name}</h2></>}
          <div className="servant-class"><ClassSeal persona={persona} media={media} region={region}/><span>{persona.className}</span>
            <span className="servant-stars" aria-label={persona.rarity + " stars"}>{"★".repeat(persona.rarity)}</span>
            {ownedCopies.length > 0 && <span className="tag mana">Owned</span>}</div>
          {ownedCopy && <p className="owned-hero-state">
            {ownedCopy.level.value === null ? "Level unknown" : `Lv. ${ownedCopy.level.value}${ownedCopy.level_cap.value === null ? "" : "/" + ownedCopy.level_cap.value}`}
            {" · "}{ownedCopy.np_level.value === null ? "NP level unknown" : `NP ${ownedCopy.np_level.value}`}
          </p>}
          {persona.introduction && <p className="scene-intro">{persona.introduction}</p>}
          {dedicated ? <>
            <div className="hero-appearances" role="group" aria-label="Quick ascension selection">
              {ascensions.map(item => <button key={item} type="button" aria-label={`Show ${appearanceLabel(item, costumes).toLowerCase()}`}
                aria-pressed={chosen === item} onClick={() => selectAppearance(item)}>{item.split("-")[1]}</button>)}
            </div>
            <label className="appearance-control">Appearance<select value={chosen} onChange={event => selectAppearance(event.target.value)}>
              <optgroup label="Ascensions">{ascensions.map(item => <option value={item} key={item}>{appearanceLabel(item, costumes)}</option>)}</optgroup>
              {costumes.length > 0 && <optgroup label="Costumes">{costumes.map(item => <option value={item} key={item}>{appearanceLabel(item, costumes)}</option>)}</optgroup>}
            </select></label>
            {!spoilers && region === "JP" && <small className="appearance-hint">Later appearances follow the Master profile’s spoiler setting.</small>}
            {figures.length > 1 && <label className="appearance-control">Standing figure variant<select value={figure?.part ?? ""} onChange={event => setPart(event.target.value)}>
              {figures.map((item, index) => <option key={item.part ?? ""} value={item.part ?? ""}>Figure {index + 1}</option>)}
            </select></label>}
            <div className="actions scene-dossier-actions">
              {ownedCopy && <button className="scene-text-button" onClick={() => document.getElementById("owned-copy-details")?.scrollIntoView()}>
                My Spirit Origin <span aria-hidden="true">↓</span></button>}
              {!ownedCopy && profile && ownedCopies[0] && <a className="button scene-secondary scene-action"
                href={ownedLink(ownedCopies[0], profile.id)}>Open my {ownedCopies.length > 1 ? "copies" : "copy"}</a>}
              <a className="button scene-secondary scene-action" href={atlasArtworkPage(persona, region)}
                target="_blank" rel="noreferrer" title="Atlas may show later ascensions and costumes">
                View artwork on Atlas <span aria-hidden="true">↗</span><span className="sr-only"> (opens in new tab)</span>
              </a>
              <button className="scene-text-button" onClick={scrollToRecord}>Spirit Origin details <span aria-hidden="true">↓</span></button>
              {profile && record && <button className="scene-text-button" aria-pressed={isFavorite} onClick={() => {
                const next = isFavorite ? undefined : {region, catalogId: persona.catalogId};
                saveFavoriteServant(profile.id, next);
                setFavorite(next);
              }}>{isFavorite ? "Featured on Home" : "Feature on Home"}</button>}
            </div>
          </> : <a className="button primary scene-action" href={"#servants/" + persona.id}>Open Servant record <Icon name="arrow"/></a>}
        </div>
      {!dedicated && <div className="scene-switcher" role="group" aria-label="Featured Servants">
        <button className="icon-button scene-previous" onClick={() => shift(selected - 1)} aria-label="Previous Servant"><Icon name="arrow"/></button>
        <ul>{featuredServants.map((item, index) => <li key={item.id}>
          <button className="scene-choice" data-persona={item.id} aria-pressed={selected === index} onClick={() => shift(index)}>
            <span>{item.name}<small>{item.className}</small></span>
          </button>
        </li>)}</ul>
        <button className="icon-button" onClick={() => shift(selected + 1)} aria-label="Next Servant"><Icon name="arrow"/></button>
      </div>}
    </CinematicHero>
    {dedicated ? <>
      {context}
      <Record persona={persona} detail={detail} media={media} region={region} record={record} revision={record?.release.revision ?? featuredRevision}/>
      <SaintGraphGallery persona={persona} cards={galleryCards} selected={chosen} costumes={costumes}
        local={localCard(chosen)} source={atlasSaintGraph(record, chosen)} onSelect={selectAppearance}/>
      <nav className="scene-index" aria-label="Other Servant records">
        <a className="text-link" href="#servants">Back to Servants <Icon name="arrow"/></a>
        {featuredServants.filter(item => item.id !== persona.id).map(item =>
          <a href={"#servants/" + item.id} data-persona={item.id} key={item.id}><strong>{item.name}</strong><small>{item.className}</small></a>)}
      </nav>
    </> : null}
  </div>;
}

function DetailIcon({asset, icon}: {asset?: ShowcaseAsset; icon: "charge" | "shield" | "servant" | "ai"}) {
  const [failed, setFailed] = useState(false);
  return <span className="scene-seal">
    {asset && !failed ? <img src={asset.url} alt="" loading="lazy" onError={() => setFailed(true)}/> :
      <Icon name={icon}/>}
  </span>;
}

function ClassSeal({persona, media, region}: {persona: Persona; media: readonly ShowcaseAsset[]; region: Region}) {
  const asset = approvedMedia(media, persona.className.toLowerCase().replaceAll(" ", ""), "default", ["class"], region);
  return asset ? <DetailIcon key={asset.url} asset={asset} icon="shield"/> :
    <span className="scene-seal"><ServantClassIcon className={persona.className}/></span>;
}

function Record({persona, detail, media, region, record, revision}: {
  persona: Persona; detail: Detail | null; media: readonly ShowcaseAsset[]; region: Region; record?: GalleryRecord; revision: string;
}) {
  const copies = detail?.account.servants.filter(item =>
    item.reference.region === region && item.reference.catalog_id === persona.catalogId) ?? [];
  return <section id="spirit-origin" className="spirit-record" tabIndex={-1} aria-labelledby="spirit-heading">
    <header><p className="scene-kicker">{region === "NA" ? "North America" : "Japan"} · Servant No. {persona.collectionNumber}</p>
      <h2 id="spirit-heading">Spirit Origin</h2></header>
    <div className="record-grid">
      <div className="np-record">
        <Icon name="ai"/>
        <div><span>Noble Phantasm</span><h3>{persona.noblePhantasm ?? "Unavailable"}</h3></div>
      </div>
      <div className="skill-record"><h3>Active Skills</h3>
        <ol>{persona.skills.map((name, index) => {
          const slot = String(index + 1);
          const asset = approvedMedia(media, persona.catalogId, "slot-" + slot, ["skill"], region) ??
            (record?.local_previews && record.assets.some(item => item.family === "skillIcon" && item.part === slot) ?
              localPreview(persona.catalogId, "slot-" + slot, "skill") : undefined);
          return <li key={name}><DetailIcon key={asset?.url ?? name} asset={asset} icon="charge"/>
            <span><small>Skill {index + 1}</small><strong>{name}</strong></span></li>;
        })}</ol>
      </div>
    </div>
    {record && <ServantFacts key={region + persona.catalogId} record={record} media={media}/>}
    {copies.length > 0 && <div className="record-copies"><h3>Your copies</h3><ul>{copies.map(item =>
      <li key={item.id}><a href={"#roster?copy=" + item.id}>Copy {item.id.slice(0, 8)}{item.level.value !== null && ` · Lv. ${item.level.value}`} <Icon name="arrow"/></a>
        <a className="text-link" href={"#progress?copy=" + item.id}>Plan development</a></li>)}</ul>
      <div className="actions">
        <a className="text-link" href="#operations">Open operations</a><a className="text-link" href="#ai">Account guidance</a></div>
    </div>}
    <details className="record-evidence"><summary>Catalog source</summary>
      <p>Atlas Academy · {region} · Revision <code>{revision}</code> · Catalog ID {persona.catalogId}</p>
      <p><a href={atlasRecord(persona, region)} target="_blank" rel="noreferrer">View Atlas record</a></p>
    </details>
  </section>;
}

function SaintGraphGallery({persona, cards, selected, costumes, local, source, onSelect}: {
  persona: Persona; cards: ReadonlyMap<string, ShowcaseAsset | undefined>;
  selected: string; costumes: string[]; local?: ShowcaseAsset; source?: string; onSelect: (appearance: string) => void;
}) {
  const [failed, setFailed] = useState("");
  const [full, setFull] = useState(false);
  const preferred = cards.get(selected);
  const art = preferred && preferred.url !== failed ? preferred : local;
  const label = appearanceLabel(selected, costumes);
  return <section className="saint-graph-gallery" aria-labelledby="saint-graph-title">
    <h2 id="saint-graph-title">Saint Graph gallery</h2>
    <div className="saint-graph-options" role="group" aria-label="Illustration appearance">
      {[...cards].map(([appearance, card]) => <button key={appearance} aria-pressed={selected === appearance}
        onClick={() => onSelect(appearance)}>
        {card && <img key={card.url} src={card.thumbnailUrl ?? card.url} alt="" loading="lazy" decoding="async"
          onError={event => {event.currentTarget.hidden = true;}}/>}
        <span>{appearanceLabel(appearance, costumes)}</span>
      </button>)}
    </div>
    {art && failed !== art.url ? <figure>
      <img src={art.url} loading="lazy" decoding="async" alt={persona.name + " · " + label + " Saint Graph"} onError={() => setFailed(art.url)}/>
      <figcaption className="saint-graph-caption">{label} · {art.credit}
        <button type="button" onClick={() => setFull(true)}>View full artwork</button></figcaption>
      {full && <Modal title={`${persona.name} · ${label}`} onDismiss={() => setFull(false)}>
        <img className="full-artwork" alt={`${persona.name} · ${label} Saint Graph`} src={art.url}/>
      </Modal>}
    </figure> : source ? <a className="text-link" href={source} target="_blank" rel="noreferrer">
      Open {label.toLowerCase()} Saint Graph on Atlas <span aria-hidden="true">↗</span><span className="sr-only"> (opens in a new tab)</span>
    </a> : <p>{label} · {art ? "Illustration could not load." : "Saint Graph unavailable."}</p>}
  </section>;
}
