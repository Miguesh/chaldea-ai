import {useEffect, useMemo, useRef, useState} from "react";
import {api, apiPath, useAction} from "../client";
import type {Detail, ItemKind, Profile} from "../types";
import {Icon, PageTitle} from "../ui";
import "../scanner.css";

type Recording = {id: string; name: string; bytes: number; hint: string};
type Job = {id: string; stage: string; revision: string; current: number; frames_done: number;
  frames_total: number; error: string; files: {recording: Recording; cached: string; error: string}[]};
type Candidate = {catalog_id: string; name: string; score: number};
type Token = {field: string; raw: string; value: number | null; quality?: number | null; reviewed?: boolean};
type Sighting = {recording: string; frame_ms: number; crop: string; screen: string; candidates: Candidate[]; fields: Token[]};
type Proposal = {id: string; kind: ItemKind; catalog_id: string; name: string; duplicate: boolean;
  values: Record<string, number>; conflicts: Record<string, number[]>; observations: Sighting[]};
type Source = {media: {digest: string; duration_ms: number}; sampled: number; cells: number; matched: number;
  screens: Record<string, number>; reviews: {crop: string; frame_ms: number; raw: string; screen: string}[]};
type Review = {job: Job; roster_revision: string; proposals: Proposal[]; sources: Source[]};
type Choice = {proposal_id: string; catalog_id: string; target: string | null; add_separate_copy: boolean;
  overwrite: boolean; fields: Record<string, number>};
type Change = {proposal_id: string; copy_id: string; name: string; action: string; fields: Record<string, number>};
type Preview = {approval: string; changes: Change[]};
type AttributeDisagreement = {proposal_id: string; field: string; saved: number; detected: number; crop: string};
type AttributeDraft = {roster_revision: string; choices: Choice[];
  coverage?: Record<string, {saved: number; proposed: number; shown_dash: number}>;
  disagreements?: AttributeDisagreement[]};

const labels: Record<string, string> = {calibration: "Calibration", servant_level: "Servant levels", servant_hp: "Servant HP",
  servant_atk: "Servant ATK", servant_skills: "Active Skills", servant_np_append: "NP and Append Skills",
  craft_essence: "Craft Essences", class_score: "Class Score", mystic_code: "Mystic Codes", unknown: "Unknown view",
  level: "Level", level_cap: "Level cap", hp: "HP", atk: "ATK", np_level: "NP level", limit_break: "Limit Break",
  limit_break_markers: "Limit Break markers", levels: "Levels", skills: "Active Skills", appends: "Append Skills"};
const display = (key: string) => labels[key] ?? key.replace(/^skill_/, "Skill ").replace(/^append_/, "Append ");
const endStages = ["ready", "cancelled", "failed"];
const time = (ms: number) => `${(ms / 1000).toFixed(1)} s`;
const standardFields = ["level", "level_cap", "hp", "atk", "np_level", "skill_1", "skill_2", "skill_3",
  "append_1", "append_2", "append_3", "append_4", "append_5"];

function blankChoice(row: Proposal, catalogId = row.catalog_id): Choice {
  return {proposal_id: row.id, catalog_id: catalogId, target: null, add_separate_copy: false, overwrite: false, fields: {}};
}

function corroborated(row: Proposal) {
  return !!row.catalog_id && !row.duplicate && new Set(row.observations.map(item => item.recording)).size > 1;
}

function needsCopyReview(row: Proposal) {
  return !row.catalog_id || row.duplicate;
}

export function SpiritScanner({detail, onChanged, requestedReview}: {
  detail: Detail; onChanged: () => Promise<void>; requestedReview?: "servants" | "attributes" | "stats" | "missing" | "essences";
}) {
  const {profile} = detail.account;
  const base = `/accounts/${profile.id}/vision`;
  const [files, setFiles] = useState<Recording[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [calibration, setCalibration] = useState<string[]>([]);
  const [job, setJob] = useState<Job | null>(null);
  const [review, setReview] = useState<Review | null>(null);
  const [choices, setChoices] = useState<Record<string, Choice>>({});
  const [summary, setSummary] = useState<Preview | null>(null);
  const [applied, setApplied] = useState<Change[] | null>(null);
  const [attributeReview, setAttributeReview] = useState(false);
  const [attributeDraft, setAttributeDraft] = useState<AttributeDraft | null>(null);
  const [emptyAttributeDraft, setEmptyAttributeDraft] = useState(false);
  const essenceRecovery = requestedReview === "essences";
  const [kind, setKind] = useState<ItemKind | "class_score" | "mystic_code">(essenceRecovery ? "craft_essence" : "servant");
  const [query, setQuery] = useState("");
  const [focus, setFocus] = useState("all");
  const [limit, setLimit] = useState(36);
  const action = useAction();
  const poll = useAction();
  const importAction = useAction();
  const preparedJob = useRef("");
  const confirmationHeading = useRef<HTMLHeadingElement>(null);
  const owned = [...detail.account.servants, ...detail.account.craft_essences];
  const membership = new Set(owned.map(row => `${row.reference.kind}/${row.reference.catalog_id}`));
  const eligible = (row: Proposal) => !essenceRecovery && !!row.catalog_id && !row.duplicate &&
    !row.id.startsWith("essence-recovery/") && !membership.has(`${row.kind}/${row.catalog_id}`);
  const running = job && !endStages.includes(job.stage);
  const jobPath = job ? base + "/jobs/" + job.id : "";
  const statsOnly = requestedReview === "stats";
  const missingOnly = requestedReview === "missing";
  const draftPath = essenceRecovery ? "/essence-recovery" : missingOnly ? "/missing-copies" :
    statsOnly ? "/attributes?stats_only=true" : "/attributes";

  async function showJob(next: Job) {
    setJob(next);
    if (next.stage === "ready" || next.stage === "cancelled") {
      const nextReview = await api<Review>(`${base}/jobs/${next.id}/review`);
      setReview(nextReview);
      if (requestedReview && preparedJob.current !== next.id) {
        preparedJob.current = next.id;
        if (requestedReview === "attributes" || statsOnly || missingOnly || essenceRecovery) {
          await importAction.run(() => prepareAttributes(nextReview));
        } else {
          const suggestions = nextReview.proposals.filter(row => row.kind === "servant" && corroborated(row) && eligible(row));
          const draft = Object.fromEntries(suggestions.map(row => [row.id, blankChoice(row)]));
          setFocus("corroborated");
          setChoices(draft);
          if (suggestions.length) await importAction.run(() => previewChanges(nextReview, Object.values(draft)));
        }
      }
    }
  }

  async function readJob(id: string) {
    await showJob(await api<Job>(`${base}/jobs/${id}`));
  }

  async function discover() {
    const inventory = await api<Recording[]>(base + "/recordings");
    setFiles(inventory);
    setSelected(inventory.map(file => file.id));
    setCalibration(inventory.filter(file => file.hint === "calibration").map(file => file.id));
  }

  useEffect(() => {void action.run(async () => {
    const [, previous] = await Promise.all([discover(), api<Job | null>(base + "/jobs/latest")]);
    if (previous) await showJob(previous);
  });}, [base]);

  useEffect(() => {
    if (!running || !job) return;
    const handle = window.setTimeout(() => void poll.run(() => readJob(job.id)), 900);
    return () => clearTimeout(handle);
  }, [job, running]);

  useEffect(() => {
    if (summary) confirmationHeading.current?.focus();
  }, [summary]);

  const filtered = useMemo(() => review?.proposals.filter(row => row.kind === kind &&
    row.id.startsWith("essence-recovery/") === essenceRecovery &&
    row.name.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()) &&
    (focus !== "issues" || needsCopyReview(row) || Object.keys(row.conflicts).length > 0) &&
    (focus !== "unresolved" || needsCopyReview(row)) &&
    (focus !== "selected" || !!choices[row.id]) &&
    (focus !== "corroborated" || corroborated(row))) ?? [],
  [review, kind, query, focus, choices, essenceRecovery]);
  const bulk = filtered.filter(eligible);
  const unselectedSuggestions = bulk.filter(row => !choices[row.id]);
  const allEligible = review?.proposals.filter(eligible) ?? [];
  const unselectedAll = allEligible.filter(row => !choices[row.id]);
  const selectedChoices = Object.values(choices);
  const storedSuggestions = review?.proposals.filter(row => !row.id.startsWith("essence-recovery/") &&
    !needsCopyReview(row) && membership.has(`${row.kind}/${row.catalog_id}`)).length ?? 0;
  const proposalsById = new Map(review?.proposals.map(row => [row.id, row] as const));
  const disputedStats = statsOnly ? review?.proposals.flatMap(row => {
    const readings = row.observations.flatMap(source => source.fields
      .filter(token => token.reviewed && row.conflicts[token.field])
      .map(token => ({token, crop: source.crop})));
    return readings.length ? [{row, readings}] : [];
  }) ?? [] : [];
  const fieldCounts = new Map<string, number>();
  for (const change of summary?.changes ?? []) {
    for (const field of Object.keys(change.fields)) {
      const label = field.startsWith("skill_") ? "Active Skills" : field.startsWith("append_") ? "Append Skills" : display(field);
      fieldCounts.set(label, (fieldCounts.get(label) ?? 0) + 1);
    }
  }
  const unresolved = review?.proposals.filter(needsCopyReview) ?? [];
  const duplicateEssences = new Set(unresolved.filter(row => row.kind === "craft_essence" && row.duplicate)
    .map(row => row.catalog_id));
  const showReviewStatus = !allEligible.length && !selectedChoices.length && !importAction.busy;
  const servantCount = review?.proposals.filter(row => row.kind === "servant" && choices[row.id]).length ?? 0;
  const essenceCount = selectedChoices.length - servantCount;
  const reviewingCopies = kind === "servant" || kind === "craft_essence";
  const observed = new Set(review?.sources.flatMap(source => Object.entries(source.screens)
    .filter(([screen, count]) => screen !== "unknown" && count > 0).map(([screen]) => screen)) ?? []);
  const missing = Object.keys(labels).slice(1, 9).filter(category => !observed.has(category));

  function update(row: Proposal, next?: Choice) {
    importAction.clear();
    setSummary(null);
    setChoices(current => {
      const updated = {...current};
      if (next) updated[row.id] = next; else delete updated[row.id];
      return updated;
    });
  }

  function stageCorrection(issue: AttributeDisagreement) {
    const row = proposalsById.get(issue.proposal_id);
    if (!row) return;
    const copies = detail.account.servants.filter(copy => copy.reference.catalog_id === row.catalog_id);
    if (copies.length !== 1) return;
    const [copy] = copies;
    const current = choices[row.id];
    const matching = current?.target === copy.id ? current : blankChoice(row);
    update(row, {...matching, target: copy.id, overwrite: true, fields: {...matching.fields, [issue.field]: issue.detected}});
  }

  async function previewChanges(current: Review, selected: Choice[]) {
    const result = await api<Preview>(`${base}/jobs/${current.job.id}/preview`, {method: "POST",
      body: {roster_revision: current.roster_revision, choices: selected}});
    setSummary(result);
  }

  async function prepareAttributes(current: Review) {
    const draft = await api<AttributeDraft>(`${base}/jobs/${current.job.id}${draftPath}`);
    const planned = {...current, roster_revision: draft.roster_revision};
    setReview(planned);
    setAttributeReview(true);
    setAttributeDraft(draft);
    setEmptyAttributeDraft(draft.choices.length === 0);
    setChoices(Object.fromEntries(draft.choices.map(choice => [choice.proposal_id, choice])));
    if (draft.choices.length) {
      setKind(essenceRecovery ? "craft_essence" : "servant");
      setQuery(""); setFocus(essenceRecovery ? "all" : "selected"); setLimit(36);
      await previewChanges(planned, draft.choices);
    }
  }

  function selectSuggestions(rows: Proposal[], preview: boolean) {
    if (!rows.length || !review) return;
    const nextChoices = {...Object.fromEntries(rows.map(row => [row.id, blankChoice(row)])), ...choices};
    setSummary(null);
    importAction.clear();
    setChoices(nextChoices);
    if (preview) void importAction.run(() => previewChanges(review, Object.values(nextChoices)));
  }

  function showPendingCopies() {
    const first = unresolved[0];
    if (!first) return;
    if (!unresolved.some(row => row.kind === kind)) setKind(first.kind);
    setQuery("");
    setFocus("unresolved");
    setLimit(36);
  }

  function requestImport(confirm: boolean) {
    if (!job || !review) return;
    void importAction.run(async () => {
      const body = {roster_revision: review.roster_revision, choices: selectedChoices};
      if (confirm) {
        if (!summary) return;
        const changes = await api<Change[]>(jobPath + "/confirm", {method: "POST", body: {...body, approval: summary.approval}});
        setApplied(changes); setSummary(null); setChoices({});
        await onChanged(); await readJob(job.id);
        if (attributeReview) setAttributeDraft(await api<AttributeDraft>(jobPath + draftPath));
      } else await previewChanges(review, selectedChoices);
    });
  }

  return <>
    <PageTitle title={essenceRecovery ? "Craft Essence recovery" : "Spirit Origin Scanner"}
      description={essenceRecovery ? "Review values transcribed from the local recording and stats derived from the matching Atlas release." :
        "Reconstruct your collection from local recordings and review each proposed import."}>
      <a className="secondary" href="#roster">My Chaldea</a><a className="secondary" href="#roster/story">Story setup</a>
      {requestedReview !== "stats" && <a className="secondary" href="#roster/scanner?review=stats">Review verified HP and ATK</a>}
      {!missingOnly && <a className="secondary" href="#roster/scanner?review=missing">Review missing Servants</a>}
      {!essenceRecovery && <a className="secondary" href="#roster/scanner?review=essences">Review Craft Essence recovery</a>}
    </PageTitle>
    {action.failure && <p role="alert" className="notice error">{action.failure}</p>}
    {profile.region !== "NA" ? <section className="panel"><h2>Regional library</h2><p>The installed portrait library supports NA recordings.</p></section> :
    <section className="panel scanner-panel" aria-labelledby="scan-files">
      <div className="panel-heading"><h2 id="scan-files">Recordings</h2><button className="secondary" disabled={!!running || action.busy} onClick={() => void action.run(discover)}>Refresh folder</button></div>
      <p>Place MOV or MP4 recordings in <code>cuenta_mia/</code>. Files stay on this computer. Analyze only recordings from this NA account.</p>
      {!files.length ? <p className="muted">No supported recordings were found.</p> : <>
        <label className="scanner-choice"><input type="checkbox" checked={selected.length === files.length} disabled={!!running}
          onChange={event => setSelected(event.target.checked ? files.map(file => file.id) : [])}/> Select all recordings</label>
        <ul className="scanner-files">{files.map(file => <li key={file.id}>
          <label className="scanner-choice"><input type="checkbox" checked={selected.includes(file.id)} disabled={!!running}
            onChange={event => setSelected(current => event.target.checked ? [...current, file.id] : current.filter(id => id !== file.id))}/>
            <span><strong>{file.name}</strong><small>{display(file.hint)} · {(file.bytes / 1024 ** 2).toFixed(1)} MiB</small></span></label>
          <label className="scanner-choice"><input type="checkbox" checked={calibration.includes(file.id)} disabled={!!running || file.hint === "calibration"}
            onChange={event => setCalibration(current => event.target.checked ? [...current, file.id] : current.filter(id => id !== file.id))}/> Reference only</label>
        </li>)}</ul>
        <button className="primary" disabled={!selected.length || !!running || action.busy} onClick={() => void action.run(async () => {
          const started = await api<Job>(base + "/jobs", {method: "POST", body: {recording_ids: selected,
            calibration_ids: calibration.filter(id => selected.includes(id))}});
          setReview(null); setChoices({}); setSummary(null); setApplied(null);
          setAttributeDraft(null); setEmptyAttributeDraft(false);
          await showJob(started);
        })}><Icon name="roster"/> Analyze recordings</button>
      </>}
    </section>}
    {job && <section className="panel scanner-panel" aria-labelledby="scan-activity">
      <div className="panel-heading"><h2 id="scan-activity">Analysis</h2>
        {!!running && <button className="secondary" disabled={action.busy} onClick={() => void action.run(async () => {
          await api<Job>(jobPath + "/cancel", {method: "POST"});
        })}>Cancel analysis</button>}
      </div>
      <p role="status">{job.stage} · {Math.min(job.current + (running ? 1 : 0), job.files.length)} of {job.files.length} recordings
        {job.frames_total > 0 && ` · ${job.frames_done} / ${job.frames_total} frames`}</p>
      {running && job.files[job.current] && <p>{job.files[job.current].recording.name}</p>}
      {job.frames_total > 0 && <progress aria-label="Frames processed" value={job.frames_done} max={job.frames_total}/>}
      {poll.failure && <p role="alert">{poll.failure} <button onClick={() => void poll.run(() => readJob(job.id))}>Retry status</button></p>}
      {job.error && <p role="alert">{job.error}</p>}
      {job.files.filter(file => file.error).map(file => <p key={file.recording.id}>{file.recording.name} · {file.error}</p>)}
      {review && <><p>{review.sources.length} distinct recordings · Atlas {job.revision} · {review.proposals.filter(row => row.catalog_id).length} copy proposals</p>
        <p className="muted">Views seen: {[...observed].map(display).join(", ") || "none"}.</p>
        {missing.length > 0 && <p className="muted">Views with absent or unclassified evidence: {missing.map(display).join(", ")}.</p>}</>}
    </section>}
    {review && <section className="panel scanner-panel" aria-labelledby="scan-review">
      <h2 id="scan-review">Review the reconstruction</h2>
      {!essenceRecovery && <div className="tabbar" aria-label="Proposal categories">
        {([["servant", "Servants"], ["craft_essence", "Craft Essences"], ["class_score", "Class Score"], ["mystic_code", "Mystic Codes"]] as const)
          .map(([id, name]) => <button key={id} aria-pressed={kind === id} onClick={() => {setKind(id); setLimit(36);}}>{name}</button>)}
      </div>}
      {reviewingCopies && <div className="filters">
          <label>Search proposals<input type="search" value={query} onChange={event => {setQuery(event.target.value); setLimit(36);}}/></label>
          <label>Review filter<select value={focus} onChange={event => {setFocus(event.target.value); setLimit(36);}}>
            <option value="all">All proposals</option><option value="corroborated">Seen in multiple recordings</option>
            <option value="selected">Selected proposals</option><option value="unresolved">Unclear identities and duplicate copies</option><option value="issues">Conflicts and uncertain copies</option>
          </select></label>
        </div>}
      {attributeDraft?.coverage && !missingOnly && <section className="scanner-import" aria-labelledby="attribute-coverage">
        <h3 id="attribute-coverage">{essenceRecovery ? "Craft Essence coverage" : statsOnly ? "Verified HP and ATK" : "Servant attribute coverage"}</h3>
        <p>{essenceRecovery ? `${detail.account.craft_essences.length} saved Craft Essence copies · ${duplicateEssences.size} identified groups with separate copies to reconcile` :
          `${detail.account.servants.length} saved Servants`}</p>
        {essenceRecovery && duplicateEssences.size > 0 && <details><summary>Separate copies on the same frame ({duplicateEssences.size} identities)</summary>
          <ul>{unresolved.filter(row => row.kind === "craft_essence" && row.duplicate).map(row => {
            const source = row.observations[0];
            return <li key={row.id}>{row.name} · {time(source.frame_ms)} · <a
              href={apiPath + jobPath + "/crop/" + source.crop} target="_blank" rel="noreferrer">Source crop</a></li>;
          })}</ul>
        </details>}
        {statsOnly && <p>Compare the transcribed video readings with your saved values before importing the selected changes.</p>}
        <details open><summary>Saved and detected by field</summary>
          <ul>{(essenceRecovery ? ["level", "level_cap", "limit_break", "atk", "hp"] : standardFields).map(field => {
            const line = attributeDraft.coverage?.[field];
            if (!line) return null;
            return <li key={field}>{display(field)} · {line.saved} saved · {line.proposed} ready to review
              {line.shown_dash > 0 && ` · ${line.shown_dash} shown as —`}
              {` · ${Math.max(0, (essenceRecovery ? detail.account.craft_essences : detail.account.servants).length - line.saved - line.proposed - line.shown_dash)} unresolved`}</li>;
          })}</ul>
        </details>
        {!!attributeDraft.disagreements?.length && <details><summary>Differences with saved values ({attributeDraft.disagreements.length})</summary>
          <p>Inspect the recording before editing a saved value.</p>
          <ul>{attributeDraft.disagreements.map(issue => <li key={`${issue.proposal_id}/${issue.field}`}>
            {proposalsById.get(issue.proposal_id)?.name} · {display(issue.field)} · Saved {issue.saved === 0 ? "Locked" : issue.saved} · Detected {issue.detected}{" "}
            <a href={apiPath + jobPath + "/crop/" + issue.crop} target="_blank" rel="noreferrer">Source crop</a>{" "}
            {!essenceRecovery && <button className="secondary" disabled={importAction.busy ||
              (choices[issue.proposal_id]?.overwrite && choices[issue.proposal_id].fields[issue.field] === issue.detected)}
              onClick={() => stageCorrection(issue)}>
              {choices[issue.proposal_id]?.overwrite && choices[issue.proposal_id].fields[issue.field] === issue.detected ?
                "Correction selected" : "Select this correction"}
            </button>}
          </li>)}</ul>
        </details>}
        {disputedStats.length > 0 && <details><summary>Separate copies need review ({disputedStats.length})</summary>
          <ul>{disputedStats.map(({row, readings}) => <li key={row.id}>
            {row.name}<ul>{readings.map(({token, crop}) => <li key={crop + token.field}>
              {display(token.field)} {token.raw}{" "}
              <a href={apiPath + jobPath + "/crop/" + crop} target="_blank" rel="noreferrer">Source crop</a>
            </li>)}</ul>
          </li>)}</ul>
        </details>}
      </section>}
      {(reviewingCopies || selectedChoices.length > 0 || applied) &&
        <section className="scanner-import" aria-labelledby="scan-import">
          {showReviewStatus ? <>
            <h3 id="scan-import">{storedSuggestions ? "Saved collection" : "Scan review"}</h3>
            <p>{storedSuggestions ? `${storedSuggestions} suggested ${storedSuggestions === 1 ? "identity is" : "identities are"} already in your collection.` : "Available proposals are ready for individual review."}</p>
            {emptyAttributeDraft && !importAction.failure && <p>{missingOnly ? "No separately reviewed copies are waiting to be imported." :
              essenceRecovery ? "No verified Craft Essence updates are ready for import." : statsOnly ? "No verified HP or ATK updates are ready for import." :
              "No consistent missing Servant attributes are ready for batch review."}</p>}
            {unresolved.length > 0 && <p>{unresolved.length} proposals need an identity or copy check.</p>}
            <div className="actions">
              <a className="primary" href="#roster">Open my collection</a>
              {!essenceRecovery && detail.account.servants.length > 0 && <button className="secondary" onClick={() => void importAction.run(() => prepareAttributes(review))}>Review detected Servant attributes</button>}
              {!essenceRecovery && unresolved.length > 0 && <button className="secondary" onClick={showPendingCopies}>Review pending copies ({unresolved.length})</button>}
              {essenceRecovery && !!attributeDraft?.choices.length && <button className="primary" onClick={() => void importAction.run(() => prepareAttributes(review))}>Select verified updates</button>}
            </div>
            {importAction.failure && <p role="alert" className="notice error">{importAction.failure}</p>}
          </> : <><div className="panel-heading">
            <h3 id="scan-import">Import reviewed copies</h3>
            <div><p role="status">{selectedChoices.length} selected</p>
              {selectedChoices.length > 0 && <small>{servantCount} {servantCount === 1 ? "Servant" : "Servants"} · {essenceCount} {essenceCount === 1 ? "Craft Essence" : "Craft Essences"}</small>}</div>
          </div>
          <div className="actions">
            {!essenceRecovery && !selectedChoices.length && detail.account.servants.length > 0 && !importAction.busy &&
              <button className="secondary" onClick={() => void importAction.run(() => prepareAttributes(review))}>Review detected Servant attributes</button>}
            {!essenceRecovery && reviewingCopies && <>
              <button className="primary" disabled={importAction.busy || !unselectedAll.length} onClick={() => selectSuggestions(unselectedAll, true)}>
                {unselectedAll.length ? `Select all (${allEligible.length})` :
                  allEligible.length ? `All suggestions selected (${allEligible.length})` : "Select all (0)"}
              </button>
              <button className="secondary" disabled={importAction.busy || !unselectedSuggestions.length}
                onClick={() => selectSuggestions(unselectedSuggestions, false)}>{unselectedSuggestions.length ?
                `Select suggested identities (${unselectedSuggestions.length})` :
                bulk.length ? `Suggested identities selected (${bulk.length})` : "No eligible identities in this view"}</button>
            </>}
            <button className="secondary" disabled={importAction.busy || !selectedChoices.length} onClick={() => requestImport(false)}>Preview account changes</button>
            <button className="secondary" disabled={importAction.busy || !selectedChoices.length} onClick={() => {setChoices({}); setSummary(null); importAction.clear();}}>Clear selection</button>
          </div>
          {importAction.failure && <p role="alert" className="notice error">{importAction.failure}</p>}
          {summary && <div className="scanner-import-summary"><h4 tabIndex={-1} ref={confirmationHeading}>Account changes</h4>
            <p>{summary.changes.filter(change => change.action === "add").length} new · {summary.changes.filter(change => change.action === "update").length} updates · {summary.changes.filter(change => change.action === "unchanged").length} unchanged</p>
            {fieldCounts.size > 0 && <p>{(statsOnly ? ["HP", "ATK"] : [...fieldCounts.keys()])
              .filter(label => fieldCounts.has(label)).map(label => `${label} ${fieldCounts.get(label)}`).join(" · ")}</p>}
            {attributeReview && <p>{missingOnly ? "Each reviewed copy has its own source crop. Confirm the selected copies to add them to your roster." :
              "Review the proposed readings and source crops. Conflicting or unreadable values stay out of this batch."}</p>}
            <details><summary>Review all selected changes</summary><ul>{summary.changes.map(change => <li key={change.proposal_id}>
              {change.name} · {change.action}
              {missingOnly && proposalsById.get(change.proposal_id)?.observations[0] && <> · <a
                href={apiPath + jobPath + "/crop/" + proposalsById.get(change.proposal_id)?.observations[0].crop}
                target="_blank" rel="noreferrer">Copy crop</a></>}
              {Object.keys(change.fields).length ? <ul>{Object.entries(change.fields).map(([field, value]) => {
                const source = proposalsById.get(change.proposal_id)?.observations.flatMap(row => row.fields
                  .filter(token => token.field === field && token.value === value)
                  .map(token => ({row, quality: token.reviewed ? 101 : token.quality ?? 0})))
                  .sort((a, b) => b.quality - a.quality)[0]?.row;
                return <li key={field}>{display(field)} {value} {essenceRecovery && (field === "hp" || field === "atk") && "· Derived from Atlas growth"}
                  {source && <> · <a href={apiPath + jobPath + "/crop/" + source.crop} target="_blank" rel="noreferrer">Source crop</a></>}</li>;
              })}</ul> : " · identity only"}
            </li>)}</ul></details></div>}
          {!summary && <p id="scan-confirm-help" className="muted">{importAction.busy ? "Preparing the account changes…" :
            selectedChoices.length ? "Open the preview to enable confirmation." : "Select copies and preview the changes to enable confirmation."}</p>}
          <button className="primary scanner-confirm" disabled={importAction.busy || !summary}
            aria-describedby={summary ? undefined : "scan-confirm-help"} onClick={() => requestImport(true)}>Confirm and import</button></>}
          {applied && <p role="status">Reviewed import complete. {applied.filter(change => change.action !== "unchanged").length} copies changed. <a href="#roster/story">Complete story setup</a></p>}
        </section>}
      {kind === "mystic_code" ? <MysticReview key={jobPath} jobPath={jobPath} profile={profile} onChanged={onChanged}/> :
        kind === "class_score" ? <div className="scanner-supplement">
        <p>These recordings can show cumulative effects. Node states and combat modifiers require independent evidence.</p>
        <a href="#roster?tab=score">Open Class Score in My Chaldea</a>
        {review.sources.flatMap(source => source.reviews).filter(sample => sample.screen === kind).map(sample =>
          <figure key={sample.crop}><img loading="lazy" src={apiPath + jobPath + "/crop/" + sample.crop} alt={display(sample.screen) + " evidence"}/>
            <figcaption>{sample.raw} · {time(sample.frame_ms)}</figcaption></figure>)}
      </div> : essenceRecovery ? <>
        <div className="scanner-proposals">{filtered.slice(0, limit).map(row => {
          const proposal = attributeDraft?.choices.find(choice => choice.proposal_id === row.id);
          const source = row.observations[0];
          return <article className="scanner-import" key={row.id}>
            <h3>{row.name}</h3>
            {row.duplicate && <p className="class-line">New copy · Separate card visible in this frame</p>}
            {proposal && <label className="check-label"><input type="checkbox" checked={!!choices[row.id]}
              onChange={event => update(row, event.target.checked ? proposal : undefined)}/> Include this update</label>}
            <p>{Object.entries(proposal?.fields ?? row.values).map(([name, value]) =>
              `${display(name)} ${value}${name === "atk" || name === "hp" ? " (derived)" : ""}`).join(" · ")}</p>
            <a href={apiPath + jobPath + "/crop/" + source.crop} target="_blank" rel="noreferrer">Source crop · {time(source.frame_ms)}</a>
            {proposal?.target && <details><summary>Owned copy ID</summary><code>{proposal.target}</code></details>}
          </article>;
        })}</div>
        {filtered.length > limit && <button className="secondary" onClick={() => setLimit(limit + 36)}>Show more readings ({filtered.length - limit})</button>}
        {!filtered.length && <p>No reviewed Craft Essences match this view.</p>}
      </> : <>
        <p className="muted">Select all includes eligible Servant and Craft Essence identities across both tabs. Review unclear identities, duplicate copies and numerical changes in the evidence panel.</p>
        <div className="scanner-proposals">{filtered.slice(0, limit).map(row => <ProposalCard key={row.id}
          row={row} choice={choices[row.id]} owned={owned} jobPath={jobPath} revision={review.job.revision}
          onChoice={next => update(row, next)}/>)}</div>
        {filtered.length > limit && <button className="secondary" onClick={() => setLimit(limit + 36)}>Show more proposals ({filtered.length - limit})</button>}
        {!filtered.length && <p>No proposals match this view.</p>}
      </>}
    </section>}
  </>;
}

type OutfitDefinition = {id: number; name: string; max_level: number};
type OutfitSample = {crop: string; raw: string; candidates: Candidate[]; level: number | null; raw_level: string};
type Outfits = {options: OutfitDefinition[]; samples: OutfitSample[]};

function MysticReview({jobPath, profile, onChanged}: {jobPath: string; profile: Profile; onChanged: () => Promise<void>}) {
  const [result, setResult] = useState<Outfits | null>(null);
  const [source, setSource] = useState("");
  const [outfitId, setOutfitId] = useState("");
  const [available, setAvailable] = useState("yes");
  const [level, setLevel] = useState("");
  const [overwrite, setOverwrite] = useState(false);
  const [saved, setSaved] = useState("");
  const request = useAction();
  useEffect(() => {void request.run(async () => setResult(await api<Outfits>(jobPath + "/outfits")));}, [jobPath]);
  const sample = result?.samples.find(row => row.crop === source);
  const outfit = result?.options.find(row => String(row.id) === outfitId);
  const previous = profile.mystic_codes?.find(row => String(row.catalog_id) === outfitId);
  return <div className="scanner-supplement">
    <p>Review the recorded outfit before confirming availability. Confirmed outfits are account capabilities.</p>
    {request.failure && <p role="alert">{request.failure}</p>}
    {!result && !request.failure && <p role="status">Matching local outfit references…</p>}
    {result && <form onSubmit={event => {event.preventDefault(); void request.run(async () => {
      if (!outfit) return;
      await api<Profile>(jobPath + "/outfits", {method: "POST", body: {catalog_id: outfit.id, crop: source || null,
        available: available === "yes", level: available === "yes" && level ? Number(level) : null, overwrite}});
      await onChanged(); setSaved(outfit.name); setOverwrite(false);
    });}}>
      <label>Outfit evidence<select value={source} onChange={event => {
        const next = result.samples.find(row => row.crop === event.target.value);
        setSource(event.target.value); setOutfitId(""); setLevel(""); setSaved(""); setOverwrite(false);
        if (next?.candidates.length) setOutfitId(next.candidates[0].catalog_id);
      }}><option value="">Manual entry</option>{result.samples.map((row, index) =>
        <option value={row.crop} key={row.crop}>{row.raw || `Outfit sample ${index + 1}`}</option>)}</select></label>
      {sample && <figure><img src={apiPath + jobPath + "/crop/" + sample.crop} alt="Private Mystic Code recording crop"/>
        <figcaption>{sample.raw || "Unreadable label"} · Level read {sample.raw_level || "unreadable"} · Candidates {sample.candidates.map(candidate =>
          `${candidate.name} (${candidate.score.toFixed(3)})`).join(", ")}</figcaption></figure>}
      <div className="filters"><label>Mystic Code<select value={outfitId} onChange={event => {setOutfitId(event.target.value); setOverwrite(false);}}>
        <option value="">Choose an outfit</option>{result.options.map(row => <option value={row.id} key={row.id}>{row.name}</option>)}</select></label>
        <label>Availability<select value={available} onChange={event => setAvailable(event.target.value)}>
          <option value="yes">Available</option><option value="no">Unavailable</option>
        </select></label><label>Outfit level<input type="number" min={1} max={outfit?.max_level ?? 10} disabled={available !== "yes"}
          value={level} placeholder={String(sample?.level ?? previous?.level.value ?? "Optional")} onChange={event => setLevel(event.target.value)}/></label></div>
      {previous && <label className="scanner-choice"><input type="checkbox" checked={overwrite} onChange={event => setOverwrite(event.target.checked)}/> Confirm a change to this saved outfit</label>}
      <button className="primary" disabled={!outfit || request.busy}>Confirm Mystic Code</button>
      {saved && <p role="status">Saved {saved}.</p>}
    </form>}
  </div>;
}

type Owned = Detail["account"]["servants"][number] | Detail["account"]["craft_essences"][number];

function ProposalCard({row, choice, owned, jobPath, revision, onChoice}: {row: Proposal; choice?: Choice; owned: Owned[];
  jobPath: string; revision: string; onChoice: (choice?: Choice) => void}) {
  const [candidateId, setCandidateId] = useState(row.catalog_id);
  const [query, setQuery] = useState("");
  const [matches, setMatches] = useState<Candidate[]>([]);
  const [observation, setObservation] = useState(0);
  const search = useAction();
  const current = choice ?? blankChoice(row, candidateId);
  const source = row.observations[observation];
  const alternatives = [...new Map([...row.observations[0].candidates, ...matches].map(item => [item.catalog_id, item])).values()];
  const sameIdentity = owned.filter(copy => copy.reference.kind === row.kind && copy.reference.catalog_id === current.catalog_id);
  const image = row.kind === "servant" ? `/gallery/NA/servants/${current.catalog_id}/art/portrait/ascension-1` :
    `/gallery/NA/essences/${current.catalog_id}/art`;
  const fields = row.kind === "servant" ? standardFields : ["level", "level_cap", "limit_break"];
  const suggestions = Object.fromEntries(Object.entries(row.values).filter(([name, value]) =>
    (name !== "hp" && name !== "atk") || row.observations.some(sample =>
      sample.fields.some(token => token.reviewed && token.field === name && token.value === value))));
  const visibleDashes = new Map<string, number>();
  for (const sample of row.observations) {
    if (sample.screen !== "servant_skills" && sample.screen !== "servant_np_append") continue;
    for (const token of sample.fields) {
      if (token.raw === "-" && (token.quality ?? 0) >= 43) {
        visibleDashes.set(token.field, (visibleDashes.get(token.field) ?? 0) + 1);
      }
    }
  }
  return <article className="scanner-record">
    <div className="scanner-record-title">
      {!!current.catalog_id && <img key={image} loading="lazy" src={apiPath + image} alt="" onError={event => {event.currentTarget.hidden = true;}}/>}
      <div><h3>{alternatives.find(item => item.catalog_id === current.catalog_id)?.name ?? row.name}</h3>
        <small>{row.duplicate ? "Separate copy needs review" : !row.catalog_id ? "Identity needs review" : `${row.observations.length} evidence crops · ${revision}`}</small>
        {Object.keys(row.conflicts).length > 0 && <small>Conflicting readings: {Object.keys(row.conflicts).map(display).join(", ")}</small>}</div>
      <label className="scanner-choice"><input type="checkbox" checked={!!choice} disabled={!current.catalog_id}
        onChange={event => onChoice(event.target.checked ? current : undefined)}/> Import</label>
    </div>
    <details className="scanner-evidence"><summary>Evidence and corrections</summary>
      <label>Identity<select value={current.catalog_id} onChange={event => {
        setCandidateId(event.target.value);
        if (choice) onChoice(event.target.value ? blankChoice(row, event.target.value) : undefined);
      }}><option value="">Choose an identity</option>{alternatives.map(item => <option key={item.catalog_id} value={item.catalog_id}>{item.name} · {item.catalog_id}</option>)}</select></label>
      <form className="actions" onSubmit={event => {event.preventDefault(); void search.run(async () => {
        setMatches(await api<Candidate[]>(jobPath + `/identities?kind=${row.kind}&name=${encodeURIComponent(query.trim())}`));
      });}}><label>Find another identity<input type="search" value={query} maxLength={120} onChange={event => setQuery(event.target.value)}/></label>
        <button disabled={search.busy || !query.trim()}>Search Atlas</button></form>
      {search.failure && <p role="alert">{search.failure}</p>}
      <label>Source crop<select value={observation} onChange={event => setObservation(Number(event.target.value))}>
        {row.observations.map((source, index) => <option key={source.crop} value={index}>{display(source.screen)} · {time(source.frame_ms)}</option>)}
      </select></label>
      <div className="scanner-source"><img loading="lazy" src={apiPath + jobPath + "/crop/" + source.crop} alt="Private recording crop"/>
        <div><strong>Raw readings</strong><ul>{source.fields.map((token, index) =>
          <li key={index}>{display(token.field)} · {token.raw || "Unreadable"}{token.reviewed && " · Verified from video"}</li>)}</ul>
        <small>Portrait scores: {source.candidates.map(item => `${item.name} ${item.score.toFixed(3)}`).join(" · ")}</small></div></div>
      {sameIdentity.length > 0 && <label>Existing copy<select disabled={!choice} value={current.target ?? ""}
        onChange={event => onChoice({...current, target: event.target.value || null, add_separate_copy: false})}>
        <option value="">Select a target</option>{sameIdentity.map(copy => <option key={copy.id} value={copy.id}>
          {copy.id.slice(0, 8)} · Level {copy.level.value ?? "unknown"}</option>)}
      </select></label>}
      {(sameIdentity.length > 0 || row.duplicate) && !current.target && <label className="scanner-choice"><input type="checkbox"
        disabled={!choice} checked={current.add_separate_copy} onChange={event => onChoice({...current, add_separate_copy: event.target.checked})}/> Confirm a separate copy</label>}
      {current.target && <label className="scanner-choice"><input type="checkbox" disabled={!choice} checked={current.overwrite}
        onChange={event => onChoice({...current, overwrite: event.target.checked})}/> Replace conflicting confirmed values on this copy</label>}
      <div className="scanner-fields">{fields.map(name => <label key={name}>{display(name)}
        <input type="number" min={name === "limit_break" ? 0 : 1} disabled={!choice} value={current.fields[name] ?? ""}
          placeholder={suggestions[name] !== undefined ? String(suggestions[name]) :
            (visibleDashes.get(name) ?? 0) >= 2 && !row.conflicts[name] ? "Shown as —" : "Unknown"}
          onChange={event => {const fields = {...current.fields};
            if (event.target.value === "") delete fields[name]; else fields[name] = Number(event.target.value);
            onChoice({...current, fields});}}/>
        {row.conflicts[name] && <small>Readings {row.conflicts[name].join(", ")}</small>}</label>)}</div>
      {choice && current.catalog_id === row.catalog_id && !row.duplicate &&
        Object.keys(suggestions).some(name => fields.includes(name) && !/^(skill|append)_/.test(name)) &&
        <button className="secondary" onClick={() => onChoice({...current, fields: {...Object.fromEntries(
          Object.entries(suggestions).filter(([name]) => fields.includes(name) && !/^(skill|append)_/.test(name))), ...current.fields}})}>
          Use consistent numeric suggestions</button>}
    </details>
  </article>;
}
