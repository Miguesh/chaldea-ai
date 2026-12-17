import {useEffect, useId, useRef, useState, type ReactNode} from "react";
import {apiPath} from "./client";
import type {Entry} from "./types";

const paths = {
  home: "M12 2v20M2 12h20M12 4l5 8-5 8-5-8zM4 4l3 3m10 10 3 3M20 4l-3 3M7 17l-3 3",
  roster: "M5 5h11v16H5zM8 2h11v16m-8-9 2 3-2 3-2-3z",
  operations: "M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18zM12 1v6m0 10v6M1 12h6m10 0h6m-10-3 3 3-3 3-3-3z",
  progress: "M12 2l5 6-5 5-5-5zM3 15l5 6m13-6-5 6m-11-2 7-3 7 3m-7-3v6",
  ai: "M12 2l2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5zM4 3v4M2 5h4",
  settings: "M9 2h6l1 3 3 1 2 4-2 2 2 2-2 4-3 1-1 3H9l-1-3-3-1-2-4 2-2-2-2 2-4 3-1zM12 9a3 3 0 1 0 0 6 3 3 0 1 0 0-6z",
  servant: "M5 20L18 7l2-5-5 2L2 17m4-3 4 4m-5 0-2 3",
  essence: "M12 2l7 5v10l-7 5-7-5V7zM12 6l4 6-4 6-4-6z",
  material: "M12 2l8 7-3 11H7L4 9zM4 9h16m-8-7-4 7 4 11 4-11z",
  shield: "M12 2l8 4v6c0 4-3 7-8 10-5-3-8-6-8-10V6zM12 6v12",
  close: "M6 6l12 12M18 6 6 18",
  arrow: "M4 12h15m-6-6 6 6-6 6",
  plus: "M12 4v16M4 12h16",
  charge: "M13 2 5 13h6l-1 9 9-12h-6z",
  record: "M6 3h12v18H6zM9 8h6m-6 4h6m-6 4h4",
  archer: "M5 4a10 10 0 0 1 14 14L5 4zm0 15 13-13m-5 0h5v5",
  lancer: "m3 21 13-13m-1-4 6-1-1 6-4 1-2-2zM5 15l4 4",
  rider: "M3 19h18M5 15h14L17 6l-5 4-5-4-2 9zm3 0 4-5 4 5",
  assassin: "m12 3 4 5-4 12L8 8l4-5zm-6 7h12",
  berserker: "m12 2 2 7 5-3-2 6 4 2-6 1-3 7-3-7-6-1 4-2-2-6 5 3z",
};

export function Icon({name, className}: {name: keyof typeof paths; className?: string}) {
  return <svg className={className ? "icon " + className : "icon"} viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="1.45" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={paths[name]}/>
  </svg>;
}

const classSymbols: Record<string, keyof typeof paths> = {
  saber: "servant", archer: "archer", lancer: "lancer", rider: "rider", caster: "ai",
  assassin: "assassin", berserker: "berserker", shielder: "shield", ruler: "operations",
  avenger: "charge", alterego: "material", mooncancer: "home", foreigner: "essence",
  pretender: "record", beast: "berserker",
};

export function ServantClassIcon({className}: {className: string}) {
  return <Icon name={classSymbols[className.toLowerCase().replaceAll(" ", "")] ?? "ai"}/>;
}

export function Emblem() {
  return <svg className="emblem" viewBox="0 0 48 48" fill="none" stroke="currentColor" aria-hidden="true">
    <circle cx="24" cy="24" r="16"/><ellipse cx="24" cy="24" rx="22" ry="8" transform="rotate(-35 24 24)"/>
    <path d="M24 3 29 19 43 24 29 29 24 45 19 29 5 24 19 19z" strokeWidth="1.35"/>
    <path d="m24 15 5 9-5 9-5-9z" fill="currentColor"/>
  </svg>;
}

export function PageTitle({title, description, children}: {title: string; description?: string; children?: ReactNode}) {
  return <header className="page-heading"><div><h1>{title}</h1>{description && <p>{description}</p>}</div>{children}</header>;
}

export function Modal({title, children, onDismiss}: {title: string; children: ReactNode; onDismiss: () => void}) {
  const ref = useRef<HTMLDialogElement>(null);
  const heading = useId();
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    const trigger = document.activeElement;
    dialog.showModal();
    return () => {
      dialog.close();
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus();
    };
  }, []);
  return <dialog ref={ref} aria-labelledby={heading} className="sheet" onCancel={event => {
    event.preventDefault();
    onDismiss();
  }}>
    <div className="sheet-heading"><h2 id={heading}>{title}</h2>
      <button type="button" className="icon-button" aria-label="Close" onClick={onDismiss}><Icon name="close"/></button>
    </div>
    <div className="sheet-body">{children}</div>
  </dialog>;
}

type AssetKind = "servant" | "essence" | "material" | "skill" | "class";
export type ApprovedArtwork = {kind: AssetKind; localPath: string; credit: string};

export function resolveArtwork(kind: AssetKind, synthetic: boolean, artwork?: ApprovedArtwork): string | undefined {
  if (!artwork || synthetic || artwork.kind !== kind || !artwork.credit.trim()) return;
  if (/^\/assets\/[a-z0-9][a-z0-9._-]*\.(webp|avif|png|jpe?g)$/i.test(artwork.localPath)) return artwork.localPath;
}

export function Heraldry({entry, kind = "servant", synthetic = false, artwork}: {
  entry?: Entry; kind?: AssetKind; synthetic?: boolean; artwork?: ApprovedArtwork;
}) {
  const [failed, setFailed] = useState("");
  const [loaded, setLoaded] = useState("");
  const ref = entry?.reference;
  const local = ref?.region === "NA" && !synthetic && /^[1-9][0-9]{0,9}$/.test(ref.catalog_id) ?
    kind === "servant" ? `${apiPath}/gallery/NA/servants/${ref.catalog_id}/art/portrait/ascension-1` :
    kind === "essence" ? `${apiPath}/gallery/NA/essences/${ref.catalog_id}/art` : undefined : undefined;
  const src = resolveArtwork(kind, synthetic, artwork) ?? local;
  const gameClass = entry?.class_name?.toLowerCase() ?? "";
  const symbol = kind === "skill" ? "charge" : kind === "class" ? "shield" :
    kind === "servant" && (synthetic || !gameClass) ? "ai" : kind;
  return <span className="heraldry" data-kind={kind} data-class={gameClass} data-synthetic={synthetic} aria-hidden="true">
    <span className="heraldic-frame"/><Icon name={symbol}/>
    {src && failed !== src && <img src={src} alt="" loading="lazy" data-loaded={loaded === src}
      onLoad={() => setLoaded(src)} onError={() => setFailed(src)}/>}
  </span>;
}
