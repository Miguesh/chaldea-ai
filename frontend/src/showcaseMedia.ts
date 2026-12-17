import {useEffect, useState} from "react";
import {apiPath} from "./client";
import type {Region} from "./types";

export type MediaKind = "figure" | "card" | "portrait" | "command" | "status" | "craft-essence" | "class" | "skill" | "material";
export type ShowcaseAsset = {
  region: "NA" | "JP";
  catalogId: string;
  kind: MediaKind;
  variant: string;
  url: string;
  thumbnailUrl?: string;
  part?: string;
  credit: string;
};

const kinds: readonly MediaKind[] = ["figure", "card", "portrait", "command", "status", "craft-essence", "class", "skill", "material"];
const token = /^[A-Za-z0-9_-]{1,64}$/;
const assetUrl = /^\/approved-media\/[a-f0-9]{64}\.(webp|avif|png|jpg)$/;

function isAsset(value: unknown): value is ShowcaseAsset {
  if (!value || typeof value !== "object") return false;
  const row = value as Record<string, unknown>;
  return (row.region === "NA" || row.region === "JP") &&
    typeof row.catalogId === "string" && token.test(row.catalogId) &&
    typeof row.variant === "string" && token.test(row.variant) &&
    kinds.includes(row.kind as MediaKind) && typeof row.url === "string" && assetUrl.test(row.url) &&
    (row.thumbnailUrl === undefined || (typeof row.thumbnailUrl === "string" && assetUrl.test(row.thumbnailUrl))) &&
    (row.part === undefined || (typeof row.part === "string" && /^[a-zA-Z0-9/_-]{0,64}$/.test(row.part))) &&
    typeof row.credit === "string" && row.credit.trim().length > 0;
}

export function useShowcaseMedia() {
  const [entries, setEntries] = useState<ShowcaseAsset[]>([]);
  useEffect(() => {
    const controller = new AbortController();
    fetch("/approved-media/manifest.json", {signal: controller.signal, cache: "no-store"})
      .then(async response => {
        if (!response.ok) return;
        const manifest = await response.json();
        if (manifest.version === 1 && Array.isArray(manifest.assets)) {
          setEntries(manifest.assets.filter(isAsset));
        }
      })
      .catch(() => { /* The original scene remains available without approved media. */ });
    return () => controller.abort();
  }, []);
  return entries;
}

export function approvedMedia(
  entries: readonly ShowcaseAsset[], catalogId: string, variant: string, kinds: readonly MediaKind[],
  region: Region = "NA",
) {
  for (const kind of kinds) {
    const asset = entries.find(item => item.region === region && item.catalogId === catalogId &&
      item.variant === variant && item.kind === kind);
    if (asset) return asset;
  }
}

export function standingFigures(
  entries: readonly ShowcaseAsset[], region: Region, catalogId: string, variant: string,
) {
  return entries.filter(item => item.region === region && item.catalogId === catalogId &&
    item.variant === variant && item.kind === "figure").sort((a, b) => (a.part ?? "").localeCompare(b.part ?? ""));
}

export function localPreview(catalogId: string, variant: string, kind: "portrait" | "card" | "command" | "skill" | "material", accountId?: string): ShowcaseAsset {
  const path = `/gallery/NA/servants/${catalogId}/art/${kind}/${variant}`;
  const params = accountId ? "?" + new URLSearchParams({account_id: accountId}) : "";
  return {region: "NA", catalogId, kind, variant, url: apiPath + path + params, credit: "Atlas Academy"};
}
