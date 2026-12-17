import {useState, type FormEvent} from "react";
import {api, catalogEntry, gauge, useAction} from "../client";
import {Heraldry, Icon, PageTitle} from "../ui";
import type {Detail, Development, Strategy} from "../types";
import {AdvancedQuests} from "./AdvancedQuests";

const formatNumber = (value: number) => value.toLocaleString("en-US");

export function Progress({detail}: {detail: Detail}) {
  const {profile, servants} = detail.account;
  const [selected, setSelected] = useState(() => {
    const requested = new URLSearchParams(location.hash.split("?")[1]).get("copy");
    return servants.find(item => item.id === requested)?.id ?? servants[0]?.id ?? "";
  });
  const [section, setSection] = useState<"development" | "resources">("development");
  const [track, setTrack] = useState("level");
  const [result, setResult] = useState<Development | null>(null);
  const action = useAction();
  const servant = servants.find(item => item.id === selected);
  const entry = servant ? catalogEntry(detail, servant.reference) : undefined;
  const synthetic = servant?.reference.snapshot_id === "synthetic-v1";

  function calculate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    setResult(null);
    void action.run(async () => {
      const response = await api<Development[]>("/accounts/" + profile.id + "/development", {method: "POST", body: {
        servant_id: selected, track: track === "custom" ? fields.get("track") : track === "skill" || track === "append"
          ? track + ":" + fields.get("slot") : track,
        target: Number(fields.get("target")), objective: fields.get("objective"), fetch_atlas: fields.has("retrieve"),
      }});
      setResult(response[0] ?? null);
    });
  }

  return <>
    <PageTitle title="Servant Development" description="Set a target and check what the upgrade requires."/>
    <div className="tabbar" aria-label="Development views">
      <button aria-pressed={section === "development"} onClick={() => setSection("development")}>Servant development</button>
      <button aria-pressed={section === "resources"} onClick={() => setSection("resources")}>Resource planning</button>
    </div>
    {action.failure && <p role="alert" className="notice error">{action.failure}</p>}
    <div className={"planning-layout " + (section === "resources" ? "resource-view" : "")}>
      {section === "development" ? <section className="panel development-target">
        <div className="panel-heading"><h2>Upgrade target</h2>{synthetic && <span className="tag amber">Synthetic</span>}</div>
        {servant ? <>
          <div className="character-profile"><Heraldry entry={entry} synthetic={synthetic}/><div>
            <h3>{entry?.name ?? servant.reference.catalog_id}</h3>
            <p>Level {servant.level.value ?? "unknown"} · NP {servant.np_level.value ?? "unknown"}</p>
            <p>{servant.active_skills.length} active / {servant.append_skills.length} Append Skills recorded</p>
          </div></div>
          <details><summary>Current skill evidence</summary>
            {servant.active_skills.length || servant.append_skills.length ? <ul className="source-list">
              {servant.active_skills.map(skill => <li key={"active-" + skill.skill_id}>
                <span>Active {skill.skill_id}</span><strong>{skill.level.value ?? "Unknown"}</strong></li>)}
              {servant.append_skills.map(skill => <li key={"append-" + skill.skill_id}>
                <span>Append {skill.skill_id}</span><strong>{skill.progress.value?.level ?? skill.progress.value?.state ?? "Unknown"}</strong></li>)}
            </ul> : <p>No skill values recorded for this copy.</p>}
          </details>
          <form onSubmit={calculate} onChange={() => setResult(null)}>
            <label>Owned Servant<select disabled={action.busy} value={selected} onChange={event => {setSelected(event.target.value); action.clear();}}>
              {servants.map(item => <option key={item.id} value={item.id}>{catalogEntry(detail, item.reference)?.name ?? item.reference.catalog_id} · {item.id.slice(0, 8)}</option>)}
            </select></label>
            <div className="field-grid">
              <label>Development track<select disabled={action.busy} value={track} onChange={event => setTrack(event.target.value)}>
                <option value="level">Level</option><option value="ascension">Ascension</option><option value="skill">Active Skill</option>
                <option value="append">Append Skill</option><option value="custom">Custom track</option></select></label>
              <label>Target level<input name="target" required type="number" min={0} max={1000} step={1} placeholder="Enter target" disabled={action.busy}/></label>
              {(track === "skill" || track === "append") && <label>Skill ID<input name="slot" required list="development-skill-ids" disabled={action.busy}/>
                <datalist id="development-skill-ids">{(track === "skill" ? servant.active_skills : servant.append_skills).map(skill =>
                  <option key={skill.skill_id} value={skill.skill_id}/>)}</datalist></label>}
              {track === "custom" && <label>Track identifier<input name="track" required maxLength={120} disabled={action.busy} placeholder="skill:1 or append:100"/></label>}
            </div>
            <label>Objective<select name="objective" disabled={action.busy}><option value="custom">Custom</option><option value="combat-ready">Combat-ready</option><option value="optimized">Optimized</option><option value="maximum-potential">Maximum potential</option></select></label>
            {!synthetic && <label className="checkbox"><input type="checkbox" name="retrieve" disabled={action.busy}/> Retrieve missing costs from pinned Atlas revision</label>}
            <button className="primary" disabled={action.busy}>{action.busy ? "Calculating…" : "Calculate materials"}</button>
          </form>
        </> : <div className="empty-state"><Icon name="progress"/><p>Add an <a href="#roster">owned Servant</a> before planning an upgrade.</p></div>}
      </section> : <section className="panel"><h2>Drop estimates</h2>
        <p>Verified drop samples are unavailable in this console. You can review materials for your current upgrade here.</p>
        <button onClick={() => setSection("development")}>Set a development target</button>
      </section>}
      <section className="panel material-panel"><h2>Material requirements</h2>
        {!result ? <div className="empty-state" role="status"><Icon name="material"/><p>{action.busy ? "Reading the local snapshot…" : "Set an upgrade target to see its requirements."}</p></div> : <>
          <div className="target-compare"><span><small>Current</small><strong>{result.progress.current ?? "Unknown"}</strong></span>
            <Icon name="arrow"/><span><small>Target</small><strong>{result.progress.target}</strong></span></div>
          {result.progress.materials === null ? <p className="notice">
            {result.progress.current === null ? "Confirm the current value in the roster first." :
              "Missing cost transitions from " + result.progress.missing_from_levels.join(", ") + "."}
          </p> : result.progress.materials.length ? <ul className="source-list materials">{result.progress.materials.map(material =>
            <li key={material.id}><span className="skill-value"><Heraldry kind="material" synthetic={synthetic}/>{material.name ?? material.id}</span><strong>{formatNumber(material.quantity)}</strong></li>,
          )}</ul> : <p className="empty">This target is already reached.</p>}
          {result.progress.sources.length > 0 && <details><summary>Source provenance</summary><ul className="provenance">{result.progress.sources.map(source => <li key={source}>{source}</li>)}</ul></details>}
        </>}
      </section>
    </div>
  </>;
}

const statusLabels: Record<string, string> = {
  feasible: "Feasible within the model",
  "incomplete-search": "Search incomplete",
  "proven-infeasible-within-scope": "No feasible rotation within the model",
  "missing-data": "Missing evidence",
  "unsupported-mechanics": "Unsupported mechanics",
};

export function Operations({detail}: {detail: Detail}) {
  const profile = detail.account.profile;
  const view = new URLSearchParams(location.hash.split("?")[1]).get("mode") === "advanced" ? "advanced" : "replay";
  const action = useAction();
  const [mode, setMode] = useState<"demo" | "verified">("demo");
  const [result, setResult] = useState<Strategy | null>(null);
  const [assessment, setAssessment] = useState("");
  const [file, setFile] = useState<File | null>(null);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    setResult(null);
    setAssessment("");
    void action.run(async () => {
      const base = "/accounts/" + profile.id + "/operations";
      const objective = fields.get("objective");
      if (mode === "demo") {
        setResult(await api<Strategy>(base + "/demo", {method: "POST", body: {objective}}));
      } else {
        if (!file || file.size > 1_000_000) throw new Error("Choose a verified scenario JSON file under 1 MB.");
        let scenario: unknown;
        try {
          scenario = JSON.parse(await file.text());
        } catch {
          throw new Error("The scenario file must contain valid JSON.");
        }
        const response = await api<{outcome: string; detail: string | null; report: Strategy | null}>(base + "/verified", {
          method: "POST", body: {objective, scenario},
        });
        if (response.detail || !response.report) setAssessment([statusLabels[response.outcome] ?? response.outcome, response.detail].filter(Boolean).join(". "));
        setResult(response.report);
      }
    });
  }

  return <>
    <PageTitle title="Tactical Operations"/>
    <div className="tabbar" aria-label="Operation views">
      <button aria-pressed={view === "replay"} onClick={() => {location.hash = "#operations";}}>Wave replay</button>
      <button aria-pressed={view === "advanced"} onClick={() => {location.hash = "#operations?mode=advanced";}}>Advanced Quests</button>
    </div>
    {view === "advanced" ? <AdvancedQuests key={profile.id} detail={detail}/> : <>
    {action.failure && <p role="alert" className="notice error">{action.failure}</p>}
    <div className="operations-layout">
      <section className="panel operation-form">
        <div className="panel-heading"><h2>Scenario</h2>{mode === "demo" && <span className="tag amber">Synthetic</span>}</div>
        <form onSubmit={submit}>
          <label>Scenario type<select disabled={action.busy} value={mode} onChange={event => {
            setMode(event.target.value as "demo" | "verified"); setFile(null); setResult(null); setAssessment(""); action.clear();
          }}><option value="demo">Synthetic training field</option><option value="verified">Archived NA scenario file</option></select></label>
          <label>Optimization objective<select disabled={action.busy} name="objective" onChange={() => {setResult(null); setAssessment("");}}>
            <option value="minimum-actions">Minimum actions</option><option value="minimum-cost">Minimum cost</option><option value="minimum-turns">Minimum turns</option>
          </select></label>
          {mode === "verified" ? <label>Scenario JSON<input disabled={action.busy} type="file" accept=".json,application/json" required onChange={event => {
            setFile(event.target.files?.[0] ?? null); setResult(null); setAssessment("");
          }}/></label> : <p className="hint">Requires an NA synthetic Servant at level 30, NP1 and confirmed team cost of at least 10.</p>}
          <button className="primary" disabled={action.busy}>{action.busy ? "Running replay…" : "Run supported scenario"}<Icon name="arrow"/></button>
        </form>
      </section>
      {assessment && <p className="notice assessment" role="status">{assessment}</p>}
      {result ? <StrategyPanel detail={detail} result={result}/> :
        <section className="panel formation-preview"><h2>Formation</h2><div className="empty-state"><Icon name="operations"/><p role="status">{action.busy ? "Searching the supported formations…" : "Run a scenario to see eligible formations and the wave replay."}</p></div></section>}
    </div>
    </>}
  </>;
}

function StrategyPanel({detail, result}: {detail: Detail; result: Strategy}) {
  const [selected, setSelected] = useState(0);
  const [wave, setWave] = useState(1);
  const rank = result.ranks[selected];
  const steps = rank?.replay.steps ?? [];
  const members = new Map(detail.account.servants.map(item => [item.id, item]));
  const essences = new Map(detail.account.craft_essences.map(item => [item.id, item]));
  const waves = result.enemy_hp_by_wave ?? [];
  const turns = [...new Set([...waves.map((_, index) => index + 1), ...steps.map(step => step.turn)])];
  const visibleSteps = steps.filter(step => step.turn === wave);
  const synthetic = result.scope === "synthetic";

  function name(id: string) {
    const item = members.get(id);
    return item ? catalogEntry(detail, item.reference)?.name ?? item.reference.catalog_id : id.slice(0, 8);
  }

  return <>
    <section className="panel formation-panel">
      <div className="panel-heading"><h2>Formation</h2><span className={"tag " + (rank && result.search_complete ? "mana" : "amber")}>{statusLabels[result.outcome] ?? result.outcome}</span></div>
      <p className="formation-count">{result.teams_evaluated} {result.teams_evaluated === 1 ? "team" : "teams"} evaluated · {result.search_complete ? "Search complete in scope" : "Search incomplete"}</p>
      {result.unassessed_owned_copies > 0 && <p className="notice">Unassessed copies: {result.unassessed_owned_copies}. Check confirmed stats and scenario coverage.</p>}
      {rank ? <>
        {result.ranks.length > 1 && <label>Ranked rotation<select value={selected} onChange={event => {setSelected(Number(event.target.value)); setWave(1);}}>
          {result.ranks.map((team, index) => <option key={index} value={index}>Rotation {index + 1} · Cost {team.cost}</option>)}
        </select></label>}
        <p className="section-context">Team cost {rank.cost} · {rank.team.length} {rank.team.length === 1 ? "Servant" : "Servants"}</p>
        <ol className="formation-slots">{rank.team.map(member => {
          const item = members.get(member.owned_id);
          const entry = item && catalogEntry(detail, item.reference);
          const essence = member.build.essence_id ? essences.get(member.build.essence_id) : undefined;
          const essenceName = essence && (catalogEntry(detail, essence.reference)?.name ?? essence.reference.catalog_id);
          const npActor = steps.some(step => step.action.actor === member.owned_id && step.action.kind === "noble_phantasm");
          return <li key={member.owned_id}><Heraldry entry={entry} synthetic={synthetic}/>
            <div className="formation-member"><strong>{name(member.owned_id)}</strong>{npActor && <small>NP attacker in this replay</small>}
              {member.build.essence_id && <small>CE · {essenceName ?? "Assigned copy " + member.build.essence_id.slice(0, 8)}</small>}</div>
          </li>;
        })}</ol>
      </> : <p className="empty">No ranked formation returned.</p>}
      <p className="scope-warning"><Icon name="shield"/> One NP clears each modeled wave. External support and Mystic Code actions are outside this replay model.</p>
    </section>
    <section className="panel battle-panel">
      <div className="panel-heading"><h2>Battle replay</h2>{synthetic && <span className="tag amber">Synthetic bounds</span>}</div>
      {turns.length ? <div className="wave-nav" aria-label="Enemy waves">{turns.map(turn =>
        <button key={turn} aria-pressed={wave === turn} onClick={() => setWave(turn)}>
          <Icon name="operations"/><span>Wave {turn}</span>
          {waves[turn - 1] && <small>{waves[turn - 1].length} {waves[turn - 1].length === 1 ? "enemy" : "enemies"}</small>}
        </button>)}</div> : null}
      {waves[wave - 1] && <ul className="enemy-list" aria-label="Wave enemy HP">{waves[wave - 1].map((hp, index) =>
        <li key={index}><Icon name="shield"/><span>Enemy {index + 1}<strong>{formatNumber(hp)} HP</strong></span></li>)}</ul>}
      {visibleSteps.length ? <ol className="turns">{visibleSteps.map((step, index) => {
        const before = Math.min(100, step.gauge_before_bp / 100);
        const after = Math.min(100, step.gauge_after_bp / 100);
        const outcome = step.outcome;
        return <li key={index}><span className="ability-icon"><Icon name={step.action.kind === "noble_phantasm" ? "ai" : "charge"}/></span>
          <div className="action-title"><strong>{step.action.kind === "noble_phantasm" ? "Noble Phantasm" : step.action.kind === "charge" ? "NP charge" : step.action.kind}</strong>
            <small>{name(step.action.actor)}{step.clears_wave && " · Wave cleared"}</small></div>
          <div className="gauge-block"><div><span>NP gauge</span><strong>{gauge(step.gauge_before_bp)} → {gauge(step.gauge_after_bp)}</strong></div>
            <div className="gauge-meters" aria-hidden="true"><meter min={0} max={100} value={before}/><meter min={0} max={100} value={after}/></div></div>
          {outcome && <div className="outcome-band"><span>Damage {outcome.minimum_damage.map((minimum, target) =>
            outcome.maximum_damage[target] === undefined ? "≥" + formatNumber(minimum) : formatNumber(minimum) + "–" + formatNumber(outcome.maximum_damage[target])).join(" / ")}</span>
            <span>Refund {outcome.maximum_refund_bp == null ? "≥" + gauge(outcome.minimum_refund_bp ?? outcome.minimum_refund * 100) :
              gauge(outcome.minimum_refund_bp ?? outcome.minimum_refund * 100) + "–" + gauge(outcome.maximum_refund_bp)}</span></div>}
        </li>;
      })}</ol> : <p className="empty">No replay actions for this wave.</p>}
      <details><summary>Scope and assumptions</summary>
        <ul>{result.assumptions.map(note => <li key={note}>{note}</li>)}</ul>
        {rank?.team.flatMap(member => member.build.advisories.map(note => <p key={member.owned_id + note}>{name(member.owned_id)} · {note}</p>))}
        <dl className="system-list"><div><dt>Source</dt><dd>{result.source}</dd></div><div><dt>Snapshot</dt><dd>{result.snapshot_id}</dd></div></dl>
      </details>
    </section>
  </>;
}

type Guidance = {tool: string; claims: {field: string; value: number | boolean; evidence_ref: string}[]; missing: string[];
  result: {owned_essences: number; unconfirmed_servants: string[]}};
const claimLabels: Record<string, string> = {owned_servants: "Owned Servant copies", team_cost_known: "Team cost limit"};

export function Advice({detail}: {detail: Detail}) {
  const action = useAction();
  const [result, setResult] = useState<Guidance | null>(null);
  return <>
    <PageTitle title="Master Intelligence" description="Evaluate your local records and open the tools that can answer your next question."/>
    <div className="intelligence-layout">
      <section className="panel intelligence-tools"><h2>Strategic questions</h2>
        <div className="question"><Icon name="ai"/><div><h3>What information is missing?</h3><p>Check roster evidence and the confirmed team cost limit.</p>
          <button className="primary" disabled={action.busy} onClick={() => void action.run(async () => {
            setResult(await api<Guidance>("/accounts/" + detail.account.profile.id + "/guidance", {
              method: "POST", body: {objective: {version: 1, goal: "account"}},
            }));
          })}>{action.busy ? "Assessing…" : "Assess account"}</button></div></div>
        <a className="journal-entry" href="#operations"><Icon name="operations"/><span><strong>Which rotation can I replay?</strong><small>Run a supported battle scenario</small></span><Icon name="arrow"/></a>
        <a className="journal-entry" href="#progress"><Icon name="progress"/><span><strong>What does this upgrade cost?</strong><small>Calculate requirements for an owned copy</small></span><Icon name="arrow"/></a>
      </section>
      <section className="panel intelligence-result">
        <div className="panel-heading"><h2>Account assessment</h2><span className="tag">Deterministic</span></div>
        {action.failure && <p className="notice error" role="alert">{action.failure}</p>}
        {result ? <>
          <ul className="source-list">{result.claims.map(claim => <li key={claim.field}>
            <span>{claimLabels[claim.field] ?? claim.field}</span><strong>{typeof claim.value === "boolean" ? claim.value ? "Confirmed" : "Unknown" : claim.value}</strong></li>)}
            <li>Owned Craft Essence copies<strong>{result.result.owned_essences}</strong></li>
            <li>Copies with unconfirmed level or NP<strong>{result.result.unconfirmed_servants.length}</strong></li>
          </ul>
          {result.missing.length > 0 && <ul className="notice">{result.missing.map(item => <li key={item}>{item}</li>)}</ul>}
          <details><summary>Evidence references</summary><p>Tool · {result.tool}</p>
            <ul className="provenance">{result.claims.map(claim => <li key={claim.field}>{claim.evidence_ref}</li>)}</ul></details>
          <div className="actions"><a href="#roster" className="button secondary">Review roster</a><a href="#settings" className="button secondary">Account settings</a></div>
        </> : <div className="empty-state"><Icon name="ai"/><p role="status">{action.busy ? "Assessing local evidence…" : "Run an account assessment to see its evidence and gaps."}</p></div>}
      </section>
    </div>
  </>;
}
