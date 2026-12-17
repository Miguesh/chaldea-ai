import {useEffect, useState, type ReactNode} from "react";
import {api} from "../client";
import {classLabel, type GalleryPage} from "../showcase";
import {approvedMedia, localPreview, type ShowcaseAsset} from "../showcaseMedia";
import type {Profile, Region} from "../types";
import {Icon, ServantClassIcon} from "../ui";

const pageSize = 18;
type CatalogNavigation = {
  region: Region; query: string; className: string; rarity: string;
  ownership: "all" | "owned" | "unowned"; sort: "number" | "name" | "rarity"; offset: number;
};

function readNavigation(key: string, profile: Profile | undefined, jp: boolean): CatalogNavigation {
  const defaults: CatalogNavigation = {region: profile?.region ?? "NA", query: "", className: "",
    rarity: "", ownership: "all", sort: "number", offset: 0};
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) ?? "null") as Partial<CatalogNavigation> | null;
    if (!saved) return defaults;
    const region = saved.region === "NA" || (saved.region === "JP" && jp) ? saved.region : defaults.region;
    if (region !== saved.region) return defaults;
    return {
      region,
      query: typeof saved.query === "string" ? saved.query.slice(0, 120) : "",
      className: typeof saved.className === "string" ? saved.className.slice(0, 40) : "",
      rarity: typeof saved.rarity === "string" && /^[0-5]$/.test(saved.rarity) ? saved.rarity : "",
      ownership: profile && (saved.ownership === "owned" || saved.ownership === "unowned") ? saved.ownership : "all",
      sort: saved.sort === "name" || saved.sort === "rarity" ? saved.sort : "number",
      offset: typeof saved.offset === "number" && Number.isSafeInteger(saved.offset) && saved.offset >= 0 &&
        saved.offset % pageSize === 0 ? saved.offset : 0,
    };
  } catch {
    return defaults;
  }
}

function saveNavigation(key: string, navigation: CatalogNavigation) {
  try {sessionStorage.setItem(key, JSON.stringify(navigation));} catch { /* The catalog remains usable without storage. */ }
}

export function GalleryBrowser({profile, media, children}: {profile?: Profile; media: readonly ShowcaseAsset[]; children: ReactNode}) {
  const jp = profile?.region === "JP" || profile?.spoiler_preference === "show";
  const navigationKey = `chaldea-servants-navigation:${profile?.id ?? "guest"}`;
  const [navigation, setNavigation] = useState(() => readNavigation(navigationKey, profile, jp));
  const {region, query, className, rarity, ownership, sort, offset} = navigation;
  const [view, setView] = useState<"grid" | "list">(() => localStorage.getItem("chaldea-servant-view") === "list" ? "list" : "grid");
  const [result, setResult] = useState<GalleryPage | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({name: query, offset: String(offset), limit: String(pageSize),
      class_name: className, ownership, sort});
    if (rarity) params.set("rarity", rarity);
    if (profile) params.set("account_id", profile.id);
    setError("");
    api<GalleryPage>(`/gallery/${region}/servants?${params}`, undefined, controller.signal)
      .then(page => {
        if (controller.signal.aborted) return;
        if (offset > 0 && offset >= page.total) {
          const latest = {...navigation, offset: Math.floor(Math.max(0, page.total - 1) / pageSize) * pageSize};
          saveNavigation(navigationKey, latest);
          setNavigation(latest);
          return;
        }
        setResult(page);
      })
      .catch(error => {if (!controller.signal.aborted) setError(error instanceof Error ? error.message : "Catalog unavailable.");});
    return () => controller.abort();
  }, [profile, navigation, navigationKey]);

  function navigate(update: Partial<CatalogNavigation>) {
    const next = {...navigation, offset: 0, ...update};
    setNavigation(next);
    saveNavigation(navigationKey, next);
  }

  function switchView(next: "grid" | "list") {
    setView(next);
    localStorage.setItem("chaldea-servant-view", next);
  }

  return <section className="servant-library catalog-discovery" aria-labelledby="library-title">
    <header className="catalog-intro">
      <p className="scene-kicker">Chaldea · Spirit Origin Archive</p>{children}
      <div className="panel-heading"><h2 id="library-title">Browse Servants</h2>
        <a className="text-link" href="#settings">Atlas data library <Icon name="arrow"/></a></div>
    </header>
    <form className="library-search catalog-controls" onSubmit={event => {
      event.preventDefault();
      navigate({query: String(new FormData(event.currentTarget).get("name") ?? "")});
    }}>
      <label className="catalog-name">Name<input name="name" type="search" defaultValue={query} maxLength={120} placeholder="Find a Servant"/></label>
      <label>Region<select value={region} onChange={event => {
        setResult(null); navigate({region: event.target.value as Region, className: ""});
      }}><option value="NA">North America</option>{jp && <option value="JP">Japan</option>}</select></label>
      <label>Class<select value={className} onChange={event => navigate({className: event.target.value})}>
        <option value="">All classes</option>{result?.classes.map(value => <option value={value} key={value}>{classLabel(value)}</option>)}
      </select></label>
      <label>Rarity<select value={rarity} onChange={event => navigate({rarity: event.target.value})}>
        <option value="">All rarities</option>{[5, 4, 3, 2, 1, 0].map(value => <option value={value} key={value}>{value} ★</option>)}
      </select></label>
      {profile && <label>Ownership<select value={ownership} onChange={event => navigate({ownership: event.target.value as CatalogNavigation["ownership"]})}>
        <option value="all">All Servants</option><option value="owned">Owned</option><option value="unowned">Unowned</option>
      </select></label>}
      <label>Sort by<select value={sort} onChange={event => navigate({sort: event.target.value as CatalogNavigation["sort"]})}>
        <option value="number">Collection number</option><option value="name">Name</option><option value="rarity">Rarity</option>
      </select></label>
      <button className="primary" type="submit">Search Servants</button>
    </form>
    {error ? <p role="alert">{error}</p> : !result ? <p role="status">Reading the local artwork index…</p> :
      !result.release ? <p>The regional artwork index is not installed. Featured records are available below.</p> :
        <>
          <div className="catalog-results-heading"><p className="library-count" role="status">
            {result.total ? `${offset + 1}–${offset + result.items.length} of ${result.total}` : "No matches"}
            {` · Revision ${result.release.revision}`}{!result.release.complete && " · Partial archive"}
          </p><div className="actions" role="group" aria-label="Catalog view">
            <button aria-pressed={view === "grid"} onClick={() => switchView("grid")}>Grid</button>
            <button aria-pressed={view === "list"} onClick={() => switchView("list")}>List</button>
          </div></div>
          <ul className="library-grid visual-catalog" data-view={view}>{result.items.map(item => {
            const id = String(item.catalog_id);
            const art = approvedMedia(media, id, "ascension-1", ["portrait", "card"], region) ??
              (region === "NA" && result.local_previews ? localPreview(id, "ascension-1", "portrait") : undefined);
            return <li key={item.catalog_id}><a href={`#servants/${region}/${id}`}>
              <span className="catalog-portrait"><ServantClassIcon className={item.class_name}/>
                {art && <img key={art.url} loading="lazy" decoding="async" src={art.thumbnailUrl ?? art.url} alt=""
                  onError={event => {event.currentTarget.hidden = true;}}/>}
              </span>
              <span className="catalog-card-information"><small><ServantClassIcon className={item.class_name}/>{classLabel(item.class_name)} · No. {item.collection_number}</small>
                <strong>{item.name}</strong><span className="servant-stars" aria-label={`${item.rarity} stars`}>{"★".repeat(item.rarity)}</span>
              </span><Icon name="arrow"/>
            </a></li>;
          })}</ul>
          {result.total > pageSize && <div className="actions">
            <button onClick={() => navigate({offset: offset - pageSize})} disabled={!offset}>Previous page</button>
            <button onClick={() => navigate({offset: offset + pageSize})} disabled={offset + pageSize >= result.total}>Next page</button>
          </div>}
        </>}
  </section>;
}
