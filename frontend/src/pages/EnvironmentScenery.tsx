import {useState, type CSSProperties} from "react";
import {environments} from "../environments";

export function EnvironmentScenery({world, scene}: {
  world: keyof typeof environments; scene?: {url: string; focus: string};
}) {
  const [failed, setFailed] = useState<string>();
  const env = scene && scene.url !== failed ? scene : environments[world];
  return <div className="environment-scenery" aria-hidden="true"
    style={{"--environment-focus": env.focus} as CSSProperties}>
    {env.url && <img className="environment-landscape" src={env.url} alt="" decoding="async"
      onError={env === scene ? () => setFailed(env.url) : undefined}/>}
  </div>;
}
