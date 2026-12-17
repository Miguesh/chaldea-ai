import {useEffect, useState} from "react";
import {createRoot} from "react-dom/client";
import {api, catalogEntry, useAction} from "./client";
import {Home, Settings} from "./pages/Home";
import {OwnedDossierContext, Roster} from "./pages/Roster";
import {EssenceArchive, EssenceDossier} from "./pages/Essences";
import {SpiritScanner} from "./pages/SpiritScanner";
import {StorySetup} from "./pages/StorySetup";
import {Advice, Operations, Progress} from "./pages/Planning";
import {CommandScene, ServantDossier, Showcase} from "./pages/Showcase";
import {galleryIdentity, personaFromId, type GalleryIdentity} from "./showcase";
import {useShowcaseMedia} from "./showcaseMedia";
import type {Detail, Profile, System} from "./types";
import {Emblem, Icon} from "./ui";
import "@fontsource-variable/cormorant-garamond";
import "@fontsource-variable/manrope";
import "./styles.css";
import "./cinema.css";
import "./cinematic-stage.css";
import "./spirit-origin.css";
import "./environments.css";

const navigation = [
  ["home", "Home"], ["servants", "Servants"], ["essences", "Craft Essences"], ["roster", "Roster"], ["operations", "Operations"],
  ["progress", "Progress"], ["ai", "AI"],
] as const;
type Page = typeof navigation[number][0] | "settings";

function routeFromHash(): {page: Page; servant?: string; gallery?: GalleryIdentity; roster?: string;
  copy?: string; account?: string; essence?: string; rosterTab?: string;
  scannerReview?: "servants" | "attributes" | "stats" | "missing" | "essences"} {
  const [path, query] = window.location.hash.slice(1).split("?");
  const [hash, selected, catalog] = path.split("/");
  const params = new URLSearchParams(query);
  const requestedReview = params.get("review");
  const page = hash === "settings" ? hash : navigation.find(([id]) => id === hash)?.[0] ?? "home";
  return {page, servant: page === "servants" ? personaFromId(selected)?.id : undefined,
    gallery: page === "servants" ? galleryIdentity(selected, catalog) : undefined,
    roster: page === "roster" ? selected : undefined,
    rosterTab: page === "roster" ? params.get("tab") ?? undefined : undefined,
    copy: page === "roster" && (selected === "servant" || selected === "essence") ? catalog ?? "" : undefined,
    account: params.get("account") ?? undefined,
    essence: page === "essences" && selected === "NA" && /^\d{1,10}$/.test(catalog ?? "") ? catalog : undefined,
    scannerReview: page === "roster" && selected === "scanner" &&
      (requestedReview === "servants" || requestedReview === "attributes" || requestedReview === "stats" ||
       requestedReview === "missing" || requestedReview === "essences") ? requestedReview : undefined};
}

function App() {
  const [{page, servant, gallery, roster, copy, account, essence, rosterTab, scannerReview}, setRoute] = useState(routeFromHash);
  const [system, setSystem] = useState<System | null>(null);
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [selected, setSelected] = useState(() => localStorage.getItem("chaldea-active-account") ?? "");
  const [detail, setDetail] = useState<Detail | null>(null);
  const connection = useAction();
  const accountRequest = useAction();
  const media = useShowcaseMedia();

  async function refreshSystem() {
    const next = await api<System>("/system");
    setSystem(next);
    if (next.database === "ready") {
      const items = await api<Profile[]>("/accounts");
      setProfiles(items);
      setSelected(current => items.some(item => item.id === current) ? current : items[0]?.id ?? "");
    }
  }

  async function refreshAccount(id = selected) {
    if (id) setDetail(await api<Detail>(`/accounts/${id}`));
  }

  async function activate(profile: Profile) {
    await refreshSystem();
    setSelected(profile.id);
    await refreshAccount(profile.id);
  }

  useEffect(() => {
    const update = () => {
      setRoute(routeFromHash());
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", update);
    void connection.run(refreshSystem);
    return () => window.removeEventListener("hashchange", update);
  }, []);

  useEffect(() => {
    if (!selected) return;
    localStorage.setItem("chaldea-active-account", selected);
    let current = true;
    void accountRequest.run(async () => {
      const result = await api<Detail>(`/accounts/${selected}`);
      if (current) setDetail(result);
    });
    return () => {current = false;};
  }, [selected]);

  const active = detail?.account.profile.id === selected ? detail : null;
  const profile = active?.account.profile;
  const featured = personaFromId(servant);
  const dossier = gallery ?? (featured && {region: "NA" as const, catalogId: featured.catalogId});
  const matchingAccount = account === profile?.id;
  const ownedServant = matchingAccount && roster === "servant" ? active?.account.servants.find(item => item.id === copy) : undefined;
  const ownedEssence = matchingAccount && roster === "essence" ? active?.account.craft_essences.find(item => item.id === copy) : undefined;
  const immersive = page === "home" || page === "servants" || page === "essences" || Boolean(ownedServant || ownedEssence);
  return <>
    <a className="skip-link" href="#content" onClick={event => {
      event.preventDefault();
      document.getElementById("content")?.focus();
    }}>Skip to content</a>
    <div className="workspace">
      <header className="site-header">
        <a className="brand" href="#home"><Emblem/><span>CHALDE<span>.AI</span></span></a>
        <nav aria-label="Primary navigation">{navigation.map(([id, label]) =>
          <a href={`#${id}`} key={id} aria-current={id === page ? "page" : undefined}>{label}</a>,
        )}</nav>
        <div className="account-select">
          {profile && <span className="tag account-region">{profile.region}</span>}
          {profiles.length > 0 && <select aria-label="Active account" value={selected} onChange={event => setSelected(event.target.value)}>
            {profiles.map(item => <option key={item.id} value={item.id}>{item.display_name} · {item.region}</option>)}
          </select>}
          <a className="icon-button site-settings" aria-label="Settings" aria-current={page === "settings" ? "page" : undefined} href="#settings"><Icon name="settings"/></a>
        </div>
      </header>
      <main id="content" tabIndex={-1} className={immersive ? "immersive" : undefined}>
        {page === "home" && <CommandScene media={media} detail={active}/>}
        {page === "servants" && (dossier ?
          <ServantDossier key={[dossier.region, dossier.catalogId, profile?.id, profile?.spoiler_preference].join("/")}
            identity={dossier} featuredId={featured?.id} detail={active} media={media}/> :
          <Showcase detail={active} media={media}/>)}
        {page === "essences" && (essence ?
          <EssenceDossier key={essence} catalogId={essence} detail={active} onChanged={refreshAccount}/> :
          <EssenceArchive detail={active}/>)}
        {ownedServant && active && <ServantDossier key={ownedServant.reference.region + ownedServant.reference.catalog_id}
          identity={{region: ownedServant.reference.region, catalogId: ownedServant.reference.catalog_id}}
          detail={active} media={media} ownedCopy={ownedServant} fallbackTitle={catalogEntry(active, ownedServant.reference)?.name}
          context={<OwnedDossierContext item={ownedServant} detail={active} onChanged={refreshAccount}/>}/>}
        {ownedEssence && active && <EssenceDossier key={ownedEssence.reference.snapshot_id + ownedEssence.reference.catalog_id}
          catalogId={ownedEssence.reference.catalog_id} detail={active} owned={ownedEssence} onChanged={refreshAccount}/>}
        {page !== "servants" && page !== "essences" && !ownedServant && !ownedEssence && <div className={page === "home" ? "content-lane home-content" : "content-lane"}>
        {connection.failure && <div className="notice error" role="alert">{connection.failure} <button onClick={() => void connection.run(refreshSystem)}>Retry connection</button></div>}
        {!system && !connection.failure && <p role="status" className="notice">Connecting to the local server…</p>}
        {accountRequest.failure && <p className="notice error" role="alert">{accountRequest.failure}</p>}
        {selected && !active && !accountRequest.failure && <p role="status" className="notice">Opening Master profile…</p>}
        {system && page === "settings" && <Settings system={system} detail={active} onSystem={refreshSystem} onProfile={activate}/>}
        {system && page !== "settings" && (page === "home" || !profile) && (!selected || active) && <Home
          system={system} detail={active} onSystem={refreshSystem} onProfile={activate}
        />}
        {system && profile && active && page === "roster" && (roster === "scanner" ?
          <SpiritScanner key={`${profile.id}/${scannerReview}`} detail={active} onChanged={refreshAccount} requestedReview={scannerReview}/> : roster === "story" ?
          <StorySetup key={profile.id} profile={profile} onChanged={refreshAccount}/> :
          copy !== undefined ? <section className="panel"><h1>Owned copy unavailable</h1>
            <p>Select the Master profile that owns this copy.</p><a href="#roster">Back to my collection</a></section> :
          <Roster key={profile.id + (rosterTab ?? "")} detail={active} system={system} onChanged={refreshAccount}/>)}
        {profile && active && page === "progress" && <Progress key={profile.id} detail={active}/>}
        {profile && active && page === "operations" && <Operations key={profile.id} detail={active}/>}
        {profile && active && page === "ai" && <Advice key={profile.id} detail={active}/>}
        </div>}
      </main>
    </div>
  </>;
}

createRoot(document.getElementById("root")!).render(<App/>);
