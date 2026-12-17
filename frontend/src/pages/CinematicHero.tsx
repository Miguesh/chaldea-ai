import {useState, type CSSProperties, type ReactNode} from "react";
import {composition, sampleImage, sceneTheme, type ArtworkSample} from "../cinematicTheme";
import {classEnvironment} from "../classEnvironments";
import {environments} from "../environments";
import type {ShowcaseAsset} from "../showcaseMedia";
import {EnvironmentScenery} from "./EnvironmentScenery";

export function CinematicHero({candidates, className, classHint, attribute, heading, label, children, world, classScenery}: {
  candidates: readonly (ShowcaseAsset | undefined)[];
  className: string; classHint?: string; attribute?: string; heading: string;
  world: keyof typeof environments;
  classScenery?: boolean;
  label: (art: ShowcaseAsset) => string; children: ReactNode;
}) {
  const [failed, setFailed] = useState<readonly string[]>([]);
  const [loaded, setLoaded] = useState<{url: string; sample?: ArtworkSample}>();
  const [draw] = useState(() => Math.random());
  const art = candidates.find(item => item && !failed.includes(item.url));
  const ready = art !== undefined && loaded?.url === art.url;
  const mode = composition(art?.kind);
  const sample = ready ? loaded?.sample : undefined;
  const theme = sceneTheme(classHint, attribute, sample);
  const brightness = art?.kind === "card" ? sample?.edgeBrightness ?? sample?.brightness : sample?.brightness;
  const scene = classScenery && classHint ? classEnvironment(classHint, brightness, draw) : undefined;
  const environment = scene ?? environments[world];
  const style = {
    "--art-accent": theme.accent, "--art-glow": theme.glow, "--art-anchor": theme.anchor,
    "--environment-surface": environment.surface,
  } as CSSProperties;
  return <section className={`cinema cinematic-stage environmental-stage ${className}`} data-composition={mode}
    data-world={world} data-arrangement={environment.arrangement}
    data-class-tone={scene?.tone}
    data-wide-art={theme.wide || undefined} style={style} aria-labelledby={heading}>
    {(!scene || !art || ready) && <EnvironmentScenery world={world} scene={scene}/>}
    {art && <img key={art.url} className="scene-figure" data-kind={art.kind} data-ready={ready}
      src={art.url} alt={label(art)} decoding="async" fetchPriority="high"
      onLoad={event => setLoaded({url: art.url, sample: sampleImage(event.currentTarget, classScenery)})}
      onError={() => setFailed(previous => [...previous, art.url])}/>}
    <div className="cinematic-foreground" aria-hidden="true"/>
    {children}
    <p className="scene-credit">{ready && art ? label(art) + " · " + art.credit : art ?
      "Loading character artwork" : failed.length ? "Artwork could not load · Spirit Origin available" :
      "Artwork unavailable · Spirit Origin available"}</p>
  </section>;
}
