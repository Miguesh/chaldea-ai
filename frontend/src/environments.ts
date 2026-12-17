import type {ArtworkSample} from "./cinematicTheme";
import type {GalleryFacts} from "./showcase";
const localScenes = import.meta.glob<string>("./assets/{*.webp,environments/*.webp}", {
  eager: true, query: "?url", import: "default",
});
const plate = (name: string): string | undefined => localScenes["./assets/" + name + ".webp"];
const command = plate("chaldea-command");
const observatory = plate("astral-observatory");
const twilightForest = plate("oberon-night");
const glassCourt = plate("morgan-court");
const dawnCoast = plate("altria-dawn");
const vault = plate("environments/imperial-vault");
const grove = plate("environments/terraced-grove");
const tide = plate("environments/tidal-arcade");
const archive = plate("environments/amber-gallery");

export const environments = {
  command: {url: command, focus: "61% 48%", surface: "#101321", arrangement: "right"},
  observatory: {url: observatory, focus: "59% 39%", surface: "#141426", arrangement: "center"},
  forest: {url: twilightForest, focus: "50% 44%", surface: "#131420", arrangement: "left"},
  court: {url: glassCourt, focus: "55% 49%", surface: "#0e151a", arrangement: "right"},
  coast: {url: dawnCoast, focus: "57% 47%", surface: "#1a201f", arrangement: "left"},
  vault: {url: vault, focus: "52% 50%", surface: "#10131b", arrangement: "right"},
  grove: {url: grove, focus: "48% 56%", surface: "#171f1e", arrangement: "left"},
  tide: {url: tide, focus: "51% 50%", surface: "#121625", arrangement: "center"},
  archive: {url: archive, focus: "58% 52%", surface: "#231a18", arrangement: "right"},
} as const;

type World = keyof typeof environments;
export type Environment = typeof environments[World];
export type Exhibition = "scene" | "illuminated" | "panorama" | "intimate" |
  "celestial" | "narrative" | "dark" | "natural";

const exhibitions: Record<Exhibition, World> = {
  scene: "court", illuminated: "vault", panorama: "tide", intimate: "command",
  celestial: "observatory", narrative: "archive", dark: "forest", natural: "grove",
};
const specificServants: Record<string, World> = {
  "800100": "command", "704000": "vault", "504500": "grove", "2800100": "forest",
};
const specificEssences: Record<number, Exhibition> = {
  9400340: "narrative",
};
const nature = /\b(forest|garden|spring|flower[s]?|bloom|grass|petal[s]?|orchard|mountain[s]?|sunflower[s]?|grove)\b/i;
const water = /\b(ocean|sea|coast|shore|tide|sail|harbor|mermaid|surf|river|beach)\b/i;
const sky = /\b(cosmos|celestial|galaxy|constellation[s]?|astral|starry|comet|eclipse|star[s]?|planet[s]?)\b/i;
const memory = /\b(chocolate|valentine|feast|cocoa|tea|coffee|gift|bakery|kitchen|dinner|letter|memory|portrait|meal)\b/i;
const shadow = /\b(black|death|shadow[s]?|nightmare|midnight|abyss|curse[s]?|phantom[s]?|underworld)\b/i;
const custody = /\b(crown|kingdom|queen|royal|throne|court|cathedral|palace|sanctuary)\b/i;
const subjects: readonly [RegExp, Exhibition][] = [
  [water, "panorama"], [sky, "celestial"], [nature, "natural"], [shadow, "dark"],
  [custody, "illuminated"], [memory, "narrative"],
];
const exhibitionByCategory: Partial<Record<string, Exhibition>> = {
  bond: "illuminated", gift: "narrative", experience: "intimate",
};

function select<T>(items: readonly [T, ...T[]], id: string): T {
  let hash = 0;
  for (const char of id) hash = (Math.imul(31, hash) + char.charCodeAt(0)) >>> 0;
  return items[hash % items.length];
}

export function servantEnvironment(id: string, title: string, facts?: Pick<GalleryFacts, "attribute" | "traits"> | null): World {
  if (specificServants[id]) return specificServants[id];
  if (water.test(title)) return "tide";
  if (nature.test(title)) return "grove";
  const traits = facts?.traits.join(" ").toLowerCase() ?? "";
  if (/fay|fairy|faerie/.test(traits)) return "forest";
  if (/mechanical|humanoidmachine/.test(traits)) return select(["command", "observatory"], id);
  if (/divine|divinity|heaven/.test(traits)) return select(["observatory", "vault", "coast"], id);
  if (/king|royal|rulerof/.test(traits) || custody.test(title)) return select(["vault", "court", "archive"], id);
  if (/demonic|demonbeast|alignmentchaoticevil/.test(traits) || shadow.test(title)) {
    return select(["forest", "tide", "court"], id);
  }
  switch (facts?.attribute?.toLowerCase()) {
    case "earth": return select(["grove", "coast", "forest", "court"], id);
    case "star": return select(["observatory", "command", "vault"], id);
    case "sky": return select(["observatory", "coast", "vault", "tide"], id);
    case "human": return select(["archive", "court", "command", "grove"], id);
    default: return select(["vault", "coast", "archive", "grove", "forest", "observatory"], id);
  }
}

type EssenceArtwork = {id: number; name: string; category: string};

function visualExhibition(id: number, sample?: ArtworkSample): Exhibition {
  if (sample) {
    const [red, green, blue] = sample.accent;
    if (sample.brightness < .27) return "dark";
    if (green > red * 1.13 && green > blue * 1.07) return "natural";
    if (blue > red * 1.2 && blue > green * 1.13) return "celestial";
    if (red > blue * 1.34) return select(["narrative", "illuminated", "intimate"], String(id));
  }
  return select(["scene", "intimate", "illuminated"], String(id));
}

export function essenceExhibition(card: EssenceArtwork, sample?: ArtworkSample): {family: Exhibition; world: World} {
  const subject = subjects.find(([pattern]) => pattern.test(card.name))?.[1];
  const family = specificEssences[card.id] ?? (sample?.wide ? "panorama" : undefined) ??
    subject ?? exhibitionByCategory[card.category] ?? visualExhibition(card.id, sample);
  return {family, world: exhibitions[family]};
}
