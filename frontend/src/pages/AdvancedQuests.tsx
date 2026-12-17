import {useEffect, useState} from "react";
import {api} from "../client";
import type {Detail} from "../types";
import {ProjectedRosterAssumptions, QuestSimulation} from "./QuestSimulation";
import "./advanced-quests.css";

type Quest = {id: number; name: string; phases: number[]; ap: number; recommended_level: string;
  no_support: boolean; no_continue: boolean};
type Coverage = {quest: number; phase: number; status: "combat" | "structure" | "awaiting-data"; waves: number};
type Index = {revision: string; quests: Quest[]; coverage: Coverage[]; reference_revision: string | null; dataset: "atlas" | "synthetic"};
type Reading = {value: number | null; status: "confirmed" | "unknown" | "observed" | "derived" | "conflicting"};
type Buff = {effect: "attack" | "critical-rate" | "critical-damage" | "defense" | "stun" | "ignore-defense";
  permille: number; turns: number};
type Enemy = {slot: number; name: string; class_name: string; hp: number; on_defeat: Buff | null; changes_to?: string};
type PhaseWave = {number: number; field_ai: number[]; calls: number[];
  enemies: {id: number; slot: number; name: string; label: string; class_name: string; hp: number;
    atk: number; charges: number; ai: number; breaks: number[]; initial: boolean | null; passives: number[]}[]};
type PhaseData = {record: {wave_data: PhaseWave[]; restriction_codes: string[]};
  source: {url: string; revision: string}};
type NPSample = {servant: string; np: string; minimum_damage: number; maximum_damage: number};
type Benchmark = {copies_screened: number; damaging_copies: number; targets: {
  target: {wave: number; slot: number; name: string; class_name: string; hp: number};
  single: NPSample | null; area: NPSample | null}[]};
type Step = {defeated: number; recipients: number[]; buff: Buff; targets_frontline?: boolean};
type Matchup = {enemy: number; outgoing_permille: number | null; incoming_permille: number | null;
  alternate_outgoing_permille?: number | null; alternate_incoming_permille?: number | null};
type Candidate = {copy_id: string; catalog_id: string; name: string; class_name: string | null; level: Reading;
  np: Reading; atk: Reading; skills: Reading[]; matchups: Matchup[]};
type Assessment = {quest: Quest; phase: number; enemies: Enemy[]; defeat_orders: Step[][];
  evidence: {family: string; url: string; sha256: string; revision: string}[];
  unlock_label: string | null; team_cost_limit: Reading; candidates: Candidate[]};

const effectName: Record<Buff["effect"], string> = {
  attack: "ATK", "critical-rate": "critical rate", "critical-damage": "critical damage",
  defense: "DEF", stun: "Stun", "ignore-defense": "Ignore DEF",
};
const className = (name: string | null) => name ? name[0].toUpperCase() + name.slice(1).replace(/([A-Z])/g, " $1") : "Unknown class";
const buffText = (buff: Buff) => `${buff.permille ? `+${buff.permille / 10}% ` : ""}${effectName[buff.effect]} · ${buff.turns} turns`;
const multiplier = (value: number | null) => value === null ? "Unknown" : `${value / 1000}×`;
const batchSize = 24;

function DamageComparison({path}: {path: string}) {
  const [result, setResult] = useState<Benchmark>();
  const [failure, setFailure] = useState("");
  useEffect(() => {
    const abort = new AbortController();
    void api<Benchmark>(path, undefined, abort.signal).then(setResult).catch((error: Error) => {
      if (!abort.signal.aborted) setFailure(error.message);
    });
    return () => abort.abort();
  }, [path]);
  const waves = [...new Set(result?.targets.map(row => row.target.wave))];
  return <section className="panel quest-damage-comparison">
    <h3>Projected NP damage</h3>
    <ProjectedRosterAssumptions/>
    <p className="hint">Each estimate uses one precharged NP and the copy’s own supported buffs.
      Enemy scripts, team support, Craft Essences and later turns are outside this comparison.</p>
    {failure && <p role="alert" className="notice error">{failure}</p>}
    {!result && !failure && <p role="status">Comparing the owned roster…</p>}
    {result && <p role="status">{result.copies_screened} owned copies screened · {result.damaging_copies} with modeled damage NPs</p>}
    {waves.map(wave => <details key={wave} open={wave === waves[0] || undefined}>
      <summary>Wave {wave} · recorded targets</summary>
      <ul className="quest-events quest-wave-enemies">{result?.targets.filter(row => row.target.wave === wave).map((row, i) =>
        <li key={i}>
          <strong>{row.target.name}</strong>
          <span>{className(row.target.class_name)} · {row.target.hp.toLocaleString()} HP</span>
          {([["Single target", row.single], ["Area", row.area]] as const).map(([label, sample]) =>
            <small key={label}>{label} · {sample ?
              `${sample.servant} · ${sample.minimum_damage.toLocaleString()}–${sample.maximum_damage.toLocaleString()} damage` :
              "Unavailable"}</small>)}
        </li>)}</ul>
    </details>)}
  </section>;
}

function PhaseStructure({path, reviewed}: {path: string; reviewed: boolean}) {
  const [data, setData] = useState<PhaseData>();
  const [failure, setFailure] = useState("");
  useEffect(() => {
    const abort = new AbortController();
    void api<PhaseData>(path, undefined, abort.signal).then(setData).catch((error: Error) => {
      if (!abort.signal.aborted) setFailure(error.message);
    });
    return () => abort.abort();
  }, [path]);
  return <section className="panel quest-phase-structure">
    <h3>Enemy waves</h3>
    {!reviewed && <p className="hint">The archived layout is ready. Scripted combat is awaiting review.</p>}
    {failure && <p role="alert" className="notice error">{failure}</p>}
    {!data && !failure && <p role="status">Loading archived enemy waves…</p>}
    {data && <>
      {data.record.wave_data.map(wave => <details key={wave.number} open={!reviewed && wave.number === 1 || undefined}>
        <summary>Wave {wave.number} · {wave.enemies.length} enemy records
          {wave.field_ai.length > 0 && ` · ${wave.field_ai.length} field ${wave.field_ai.length === 1 ? "rule" : "rules"}`}
          {wave.enemies.some(enemy => enemy.breaks.length) && " · break transitions"}</summary>
        <ul className="quest-events quest-wave-enemies">
          {wave.enemies.map((enemy, i) => <li key={`${enemy.id}/${i}`}>
            <strong>{enemy.label.startsWith("TYPE_") ? enemy.name : enemy.label || enemy.name}</strong>
            <span>{className(enemy.class_name)} · {enemy.hp.toLocaleString()} HP · {enemy.atk.toLocaleString()} ATK</span>
            <small>{enemy.charges} charge bars
              {enemy.initial === true && " · marked to appear"}
              {enemy.breaks.length > 0 && ` · ${enemy.breaks.length} linked break stages`}
              {enemy.passives.length > 0 && ` · ${enemy.passives.length} added passives`}</small>
          </li>)}
        </ul>
        {(!!wave.field_ai.length || !!wave.calls.length) && <p className="hint">
          {wave.field_ai.length > 0 && `Field AI ${wave.field_ai.join(", ")}`}
          {!!wave.field_ai.length && !!wave.calls.length && " · "}
          {wave.calls.length > 0 && `Call records ${wave.calls.join(", ")}`}
        </p>}
      </details>)}
      <p><a href={data.source.url} target="_blank" rel="noreferrer">Atlas NA {data.source.revision} phase source</a></p>
    </>}
  </section>;
}

function ReadingCell({label, reading}: {label: string; reading: Reading}) {
  const value = reading.value === null ? (reading.status === "conflicting" ? "Conflict" : "Unknown") :
    reading.status === "confirmed" ? String(reading.value) : `${reading.value} (${reading.status})`;
  return <div><dt>{label}</dt><dd data-reading={reading.status}>{value}</dd></div>;
}

function DefeatOrders({assessment}: {assessment: Assessment}) {
  const [selected, setSelected] = useState("");
  const names = new Map(assessment.enemies.map(enemy => [enemy.slot, enemy.name]));
  const order = selected ? assessment.defeat_orders[Number(selected) - 1] : undefined;
  return <section className="panel quest-order">
    <h3>Defeat order</h3>
    <label>Compare sequential defeats<select value={selected} onChange={event => setSelected(event.target.value)}>
      <option value="">Choose an order</option>
      {assessment.defeat_orders.map((steps, index) => <option key={index} value={index + 1}>
        {steps.map(step => names.get(step.defeated)).join(" → ")}</option>)}
    </select></label>
    {order && <ol className="source-list" aria-label="Effects applied after each defeat">
      {order.map(step => <li key={step.defeated}><div><strong>{names.get(step.defeated)} defeated</strong>
        <small>{step.targets_frontline ? "Your frontline" : step.recipients.length ?
          step.recipients.map(id => names.get(id)).join(", ") : "No surviving enemies"}</small>
      </div>{(step.targets_frontline || !!step.recipients.length) && <span>{buffText(step.buff)}</span>}</li>)}
    </ol>}
  </section>;
}

const hasGaps = (candidate: Candidate) => [candidate.level, candidate.np, candidate.atk, ...candidate.skills]
  .some(reading => reading.status !== "confirmed");

function RosterReadiness({assessment, accountId}: {assessment: Assessment; accountId: string}) {
  const [target, setTarget] = useState(assessment.enemies[0]?.slot ?? 0);
  const [filter, setFilter] = useState("");
  const [gaps, setGaps] = useState(false);
  const [limit, setLimit] = useState(batchSize);
  const {candidates, enemies} = assessment;
  const rows = candidates.filter(candidate => (!gaps || hasGaps(candidate)) &&
    `${candidate.name} ${className(candidate.class_name)}`.toLowerCase().includes(filter.trim().toLowerCase()));
  const columns: [string, (candidate: Candidate) => Reading][] = [
    ["Level", row => row.level], ["NP", row => row.np], ["ATK", row => row.atk],
    ...["Skill 1", "Skill 2", "Skill 3"].map((name, index): [string, (candidate: Candidate) => Reading] =>
      [name, candidate => candidate.skills[index]]),
  ];
  return <section className="panel quest-roster">
    <h3>Owned Servant evidence</h3>
    <dl className="quest-coverage">{columns.map(([name, field]) => <div key={name}><dt>{name}</dt>
      <dd>{candidates.filter(candidate => field(candidate).status === "confirmed").length}/{candidates.length}</dd>
    </div>)}</dl>
    <div className="quest-controls">
      <label>Search owned Servants<input type="search" value={filter} onChange={event => {setFilter(event.target.value); setLimit(batchSize);}}/></label>
      {!!enemies.length && <label>Compare class affinity against<select value={target} onChange={event => setTarget(Number(event.target.value))}>
        {enemies.map(enemy => <option key={enemy.slot} value={enemy.slot}>{enemy.name}</option>)}
      </select></label>}
      <label className="checkbox"><input type="checkbox" checked={gaps} onChange={event => {setGaps(event.target.checked); setLimit(batchSize);}}/> Show data gaps</label>
    </div>
    <p className="hint" role="status">{rows.length.toLocaleString()} of {candidates.length.toLocaleString()} copies</p>
    <ul className="quest-copy-list">
      {rows.slice(0, limit).map(row => {
        const affinity = row.matchups.find(match => match.enemy === target);
        return <li key={row.copy_id}>
          <div className="quest-copy-name"><a href={`#roster/servant/${row.copy_id}?account=${accountId}`}>{row.name}</a><small>{className(row.class_name)}</small></div>
          <dl className="quest-copy-stats">{columns.map(([name, field]) => <ReadingCell key={name} label={name} reading={field(row)}/>)}</dl>
          {affinity && <dl className="quest-copy-matchup">
            <div><dt>Deals</dt><dd>{multiplier(affinity.outgoing_permille)}</dd></div>
            <div><dt>Takes</dt><dd>{multiplier(affinity.incoming_permille)}</dd></div>
            {affinity.alternate_outgoing_permille != null && <div><dt>After transformation</dt><dd>
              {multiplier(affinity.alternate_outgoing_permille)} dealt · {multiplier(affinity.alternate_incoming_permille ?? null)} taken
            </dd></div>}
          </dl>}
        </li>;
      })}
    </ul>
    {limit < rows.length && <button type="button" onClick={() => setLimit(limit + batchSize)}>Show more copies</button>}
    <a href="#roster/scanner?review=attributes">Review scan evidence</a>
  </section>;
}

export function AdvancedQuests({detail}: {detail: Detail}) {
  const accountId = detail.account.profile.id;
  const base = `/accounts/${accountId}/operations/advanced-quests`;
  const [index, setIndex] = useState<Index>();
  const [selection, setSelection] = useState("");
  const [assessment, setAssessment] = useState<Assessment>();
  const [failure, setFailure] = useState("");
  const synthetic = index?.dataset === "synthetic";
  const selectedCoverage = index?.coverage.find(row => `${row.quest}/${row.phase}` === selection);
  useEffect(() => {
    const abort = new AbortController();
    setIndex(undefined); setSelection(""); setAssessment(undefined); setFailure("");
    void api<Index>(base, undefined, abort.signal).then(result => {
      if (abort.signal.aborted) return;
      setIndex(result);
      const first = result.quests[0];
      if (first) setSelection(`${first.id}/${first.phases[0]}`);
    }).catch((error: Error) => {if (!abort.signal.aborted) setFailure(error.message);});
    return () => abort.abort();
  }, [base]);
  useEffect(() => {
    if (!selection) return;
    const abort = new AbortController();
    setAssessment(undefined); setFailure("");
    void api<Assessment>(`${base}/${selection}`, undefined, abort.signal).then(result => {
      if (!abort.signal.aborted) setAssessment(result);
    }).catch((error: Error) => {if (!abort.signal.aborted) setFailure(error.message);});
    return () => abort.abort();
  }, [base, selection]);

  return <div className="quest-planner">
    <section className="panel quest-setup">
      <h2>{assessment?.quest.name ?? "Advanced Quests"}</h2>
      {index && !!index.quests.length && <label>{synthetic ? "Demo quest" : "NA quest"}<select value={selection} onChange={event => {
        setAssessment(undefined);
        setSelection(event.target.value);
      }}>
        {index.quests.flatMap(quest => quest.phases.map(phase => <option key={`${quest.id}/${phase}`} value={`${quest.id}/${phase}`}>
          {quest.name}{quest.phases.length > 1 ? ` · Phase ${phase}` : ""}</option>))}
      </select></label>}
      {synthetic ? <p className="hint">Synthetic demo · playable offline</p> :
        index && <p className="hint">{index.quests.length} quests in Atlas NA {index.revision} ·
          {" "}{index.coverage.filter(row => row.status !== "awaiting-data").length} archived phases ·
          {" "}{index.coverage.filter(row => row.status === "combat").length} with turn simulation</p>}
      {failure && <p className="notice error" role="alert">{failure}</p>}
      {!assessment && !failure && (!index || !!selection) && <p role="status">Loading the local quest record…</p>}
      {assessment && <dl className="quest-constraints"><div><dt>Cost</dt><dd>{assessment.quest.ap} AP</dd></div>
        <div><dt>Recommended level</dt><dd>{assessment.quest.recommended_level}</dd></div>
        {assessment.quest.no_support && <div><dt>Friend support</dt><dd>Disabled</dd></div>}
        {assessment.quest.no_continue && <div><dt>Continue after defeat</dt><dd>Disabled</dd></div>}
        <ReadingCell label="Saved team cost" reading={assessment.team_cost_limit}/>
      </dl>}
      {assessment?.unlock_label && <p>{assessment.unlock_label}</p>}
    </section>
    {assessment && <>
      {assessment.enemies.length ? <section className="panel quest-enemies">
        <h3>Reviewed enemies</h3>
        <ul>{assessment.enemies.map(enemy => <li key={enemy.slot}><strong>{enemy.name}</strong>
          <span>{className(enemy.class_name)} · {enemy.hp.toLocaleString()} HP</span>
          {enemy.changes_to && <span>Can transform into {className(enemy.changes_to)}</span>}
          {enemy.on_defeat && <span>On defeat · {buffText(enemy.on_defeat)}</span>}</li>)}</ul>
        {!!assessment.evidence.length && <details><summary>Quest sources</summary><ul className="source-list">
          {assessment.evidence.map(source => <li key={source.family}>
            <a href={source.url} target="_blank" rel="noreferrer">{source.family.split("-").join(" ")}</a>
            <small>Atlas NA {source.revision}</small>
          </li>)}
        </ul></details>}
      </section> : null}
      {selectedCoverage?.status === "combat" && <QuestSimulation key={`${base}/${selection}`} path={`${base}/${selection}/simulation`}
        enemies={assessment.enemies} synthetic={synthetic} cost={assessment.team_cost_limit.status === "confirmed" ? assessment.team_cost_limit.value : null}/>}
      {selectedCoverage?.status === "structure" && <DamageComparison key={`damage/${selection}`} path={`${base}/${selection}/benchmark`}/>}
      {!synthetic && selectedCoverage && selectedCoverage.status !== "awaiting-data" && <PhaseStructure key={`structure/${selection}`}
        path={`${base}/${selection}/evidence`} reviewed={selectedCoverage.status === "combat"}/>}
      {selectedCoverage?.status === "awaiting-data" && <p className="notice">Install local phase data with chaldea catalog atlas-quests --fetch.</p>}
      {!!assessment.defeat_orders.length && <DefeatOrders key={`orders/${selection}`} assessment={assessment}/>}
      <RosterReadiness key={`roster/${selection}`} assessment={assessment} accountId={accountId}/>
    </>}
  </div>;
}
