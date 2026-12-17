export type Region = "NA" | "JP";
export type ItemKind = "servant" | "craft_essence";
export type Evidence<T> = {value: T | null; status: string; provenance?: {observation_reference: string | null} | null};
export type Profile = {
  story_chapters?: {chapter_id: number; revision: string; state: Evidence<"completed" | "in_progress" | "not_started" | "unknown">}[];
  master_level?: Evidence<number>;
  mystic_codes?: {catalog_id: number; source_revision: string; available: Evidence<boolean>; level: Evidence<number>}[];
  id: string;
  display_name: string;
  region: Region;
  team_cost_limit: Evidence<number>;
  story_progression: Evidence<string>;
  spoiler_preference: "hide" | "show";
};
export type Reference = {region: Region; snapshot_id: string; kind: ItemKind; catalog_id: string};
export type Entry = {reference: Reference; name: string; class_name: string | null; rarity: number | null; content_reference: string};
export type Snapshot = {region: Region; snapshot_id: string; source_id: string; synthetic: boolean; retrieved_at: string; upstream_version: string | null};
export type Owned = {
  id: string;
  reference: Reference;
  updated_at: string;
  level: Evidence<number>;
  level_cap: Evidence<number>;
  atk: Evidence<number>;
  hp: Evidence<number>;
};
export type Servant = Owned & {
  np_level: Evidence<number>;
  ascension: Evidence<number>;
  active_skills: {skill_id: string; level: Evidence<number>}[];
  append_skills: {skill_id: string; progress: Evidence<{state: "locked" | "unlocked"; level: number | null}>}[];
};
export type Essence = Owned & {limit_break: Evidence<number>};
export type Score = {class_id: string; effects: {effect_id: string; unit: string; magnitude: Evidence<string>}[]};
export type Detail = {
  account: {profile: Profile; servants: Servant[]; craft_essences: Essence[]; class_scores: Score[]};
  catalog: {snapshot: Snapshot; entries: Entry[]}[];
  pending_scan_count: number;
};
export type System = {
  version: string;
  database: "ready" | "uninitialized" | "upgrade-required" | "unavailable";
  snapshots: Snapshot[];
  capabilities: string[];
};
export type Development = {
  servant_id: string;
  track: string;
  objective: string;
  progress: {
    current: number | null;
    target: number;
    missing_from_levels: number[];
    materials: {id: string; name: string | null; quantity: number}[] | null;
    sources: string[];
  };
};
export type Strategy = {
  outcome: string;
  scope: string;
  source: string;
  snapshot_id: string;
  enemy_hp_by_wave?: number[][];
  search_complete: boolean;
  teams_evaluated: number;
  unassessed_owned_copies: number;
  assumptions: string[];
  ranks: {
    team: {owned_id: string; build: {catalog_id: string; essence_id: string | null; advisories: string[]}}[];
    cost: number;
    replay: {
      completed: boolean;
      steps: {
        turn: number;
        clears_wave: boolean;
        action: {kind: string; actor: string};
        gauge_before_bp: number;
        gauge_after_bp: number;
        outcome: null | {
          minimum_damage: number[];
          maximum_damage: number[];
          minimum_refund: number;
          minimum_refund_bp: number | null;
          maximum_refund_bp: number | null;
        };
      }[];
    };
  }[];
};
