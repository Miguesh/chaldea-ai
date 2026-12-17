import type {Region} from "./types";

export type PersonaId = "morgan" | "altria-caster" | "oberon";

export type Persona = {
  id: PersonaId | "catalog";
  catalogId: string;
  collectionNumber: number;
  name: string;
  className: string;
  rarity: number;
  noblePhantasm: string | null;
  skills: readonly string[];
  costumes: readonly string[];
  environment: string;
  introduction: string;
};

export const featuredRevision = "3f038c";

// Display facts captured from Atlas Nice Servant NA at the checked revision.
// The environments and short descriptions are editorial, with no simulation inputs.
export const featuredServants: readonly Persona[] = [
  {
    id: "morgan", catalogId: "704000", collectionNumber: 309, name: "Morgan",
    className: "Berserker", rarity: 5, noblePhantasm: "Roadless Camelot",
    skills: ["Charisma of Yearning B", "Protection of the Lake C", "From the World's End A"],
    costumes: ["704030"], environment: "Court of black glass",
    introduction: "Cold light cuts across an unoccupied throne. Morgan opens the Spirit Origin archive from an echo of faerie Britain.",
  },
  {
    id: "altria-caster", catalogId: "504500", collectionNumber: 284, name: "Altria Caster",
    className: "Caster", rarity: 5, noblePhantasm: "Around Caliburn",
    skills: ["Charisma of Hope B", "Protection of the Lake A", "Sword of Selection EX"],
    costumes: [], environment: "The path at first light",
    introduction: "A chalk path threads the coast at dawn. The light of Altria Caster’s record gathers where the road meets the sea.",
  },
  {
    id: "oberon", catalogId: "2800100", collectionNumber: 316, name: "Oberon",
    className: "Pretender", rarity: 5, noblePhantasm: "Rye Rhyme Goodfellow",
    skills: ["Evening Shroud EX", "Morning Lark EX", "Ending of Dreams EX"],
    costumes: ["2800130", "2800140"], environment: "The forest beyond dusk",
    introduction: "Silver thorns close around a broken moon. Oberon’s record emerges where the light loses its way.",
  },
];

export function personaFromId(id: string | undefined) {
  return featuredServants.find(persona => persona.id === id);
}

export type GalleryIdentity = {region: Region; catalogId: string};
export type GalleryServant = {
  region: Region; catalog_id: number; collection_number: number; name: string; class_name: string;
  rarity: number; noble_phantasm: string | null; skills: string[];
  facts?: GalleryFacts | null;
};
export type GalleryFacts = {
  attribute?: string | null; gender?: string | null; atk_base: number | null; atk_max: number | null;
  hp_base: number | null; hp_max: number | null; max_level: number | null;
  atk_growth: number[]; hp_growth: number[]; cards: string[]; traits: string[];
  passives: string[]; append_skills: string[]; strengthening: string[]; np_variants: string[];
  development: {track: string; source_stage: string; qp: number | null;
    materials: {id: number; name: string; amount: number; icon: string | null}[]}[];
};
export type GalleryRelease = {region: Region; revision: string; source: string; complete: boolean};
export type GalleryPage = {release: GalleryRelease | null; items: GalleryServant[]; total: number; local_previews: boolean; classes: string[]};
export type GalleryRecord = {
  release: GalleryRelease; servant: GalleryServant; assets: {variant: string; family: string; part: string; url: string}[];
  local_previews: boolean;
};

export function galleryIdentity(region: string | undefined, id: string | undefined): GalleryIdentity | undefined {
  if ((region === "NA" || region === "JP") && id && /^[1-9][0-9]{0,9}$/.test(id)) {
    return {region, catalogId: id};
  }
}

export function favoriteServant(accountId: string | undefined) {
  if (!accountId) return;
  const [region, id] = (localStorage.getItem(`chaldea-favorite:${accountId}`) ?? "").split("/");
  return galleryIdentity(region, id);
}

export function saveFavoriteServant(accountId: string, favorite?: GalleryIdentity) {
  const key = `chaldea-favorite:${accountId}`;
  if (favorite) localStorage.setItem(key, `${favorite.region}/${favorite.catalogId}`);
  else localStorage.removeItem(key);
}

export function classLabel(name: string) {
  return name.charAt(0).toUpperCase() + name.slice(1).replace(/([a-z])([A-Z])/g, "$1 $2");
}

export function catalogPersona(record: GalleryServant): Persona {
  const featured = featuredServants.find(item => item.catalogId === String(record.catalog_id));
  return {
    id: featured?.id ?? "catalog",
    catalogId: String(record.catalog_id), collectionNumber: record.collection_number,
    name: record.name, className: classLabel(record.class_name), rarity: record.rarity,
    noblePhantasm: record.noble_phantasm, skills: record.skills, costumes: [],
    environment: featured?.environment ?? "",
    introduction: featured?.introduction ?? "",
  };
}

export function atlasRecord(persona: Persona, region: Region) {
  return "https://api.atlasacademy.io/nice/" + region + "/servant/" + persona.catalogId;
}

export function atlasArtworkPage(persona: Persona, region: Region) {
  return "https://apps.atlasacademy.io/db/" + region + "/servant/" + persona.collectionNumber + "/assets";
}

export function atlasSaintGraph(record: GalleryRecord | undefined, appearance: string) {
  const url = record?.assets.find(asset => asset.family === "charaGraph" && asset.variant === appearance)?.url;
  return url?.startsWith(`https://static.atlasacademy.io/${record?.servant.region}/CharaGraph/`) ? url : undefined;
}
