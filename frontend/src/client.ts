import {useState} from "react";
import type {Detail, Reference} from "./types";

export const apiPath = "/api/v1";

export async function api<T>(path: string, options?: {method: string; body?: object | string}, signal?: AbortSignal): Promise<T> {
  const response = await fetch(apiPath + path, {...(options && {
    method: options.method,
    headers: {"Content-Type": "application/json", "X-Chaldea-Request": "1"},
    body: typeof options.body === "string" ? options.body : JSON.stringify(options.body ?? {}),
  }), signal});
  if (!response.ok) {
    const failure = await response.json().catch(() => null);
    throw new Error(failure?.error?.message ?? "The local server could not complete this request.");
  }
  return (response.status === 204 ? undefined : await response.json()) as T;
}

export function useAction() {
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");
  async function run(task: () => Promise<void>) {
    setBusy(true);
    setFailure("");
    try {
      await task();
    } catch (error) {
      setFailure(error instanceof Error ? error.message : "The request failed.");
    } finally {
      setBusy(false);
    }
  }
  return {run, busy, failure, clear: () => setFailure("")};
}

export function catalogEntry(detail: Detail, reference: Reference) {
  return detail.catalog.find(group => group.snapshot.snapshot_id === reference.snapshot_id)
    ?.entries.find(entry => entry.reference.catalog_id === reference.catalog_id && entry.reference.kind === reference.kind);
}

export function gauge(value: number) {
  return (value / 100).toLocaleString("en-US", {maximumFractionDigits: 2}) + "%";
}
