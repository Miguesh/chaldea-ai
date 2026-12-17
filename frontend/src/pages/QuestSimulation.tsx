import {useEffect, useState} from "react";
import {api, gauge, useAction} from "../client";

type StatusEffect = {kind: string; value: number; turns: number | null; uses: number | null};
type Skill = {slot: number; name: string; effects: (StatusEffect & {target: string})[]};
type Color = "arts" | "buster" | "quick";
type Combat = {seed: number; targeting: "spread" | "focus"};
type Fighter = {id: string; name: string; catalog_id: string; skills: Skill[]; phantasm: {name: string} | null;
  combat: {hp: number; deck: Color[]} | null; support_np: {name: string} | null};
type RosterProfile = "saved" | "projected";
type ProjectedStats = {level: number | null; atk: number | null; hp: number | null; np: number;
  skills: number[]; fou_atk: number; fou_hp: number; assumed: string[];
  fou_atk_source: string; fou_hp_source: string};
type Projection = {candidate: {copy_id: string; name: string; class_name: string | null}; fighter: Fighter | null; notes: string[];
  projected: ProjectedStats | null};
type Essence = {id: string; name: string; atk: number; effects: StatusEffect[]};
type Choice = {servant: string; essence: string | null};
type UsedSkill = {actor: number; slot: number; recipient?: number | null};
type Command = {actor: number; card: Color | "np"; critical?: boolean};
type Turn = {target: number; skills: UsedSkill[]; spells: number[]; healing_spells?: number[];
  nps: number[]; commands: Command[]};
type Event = {kind: string; actor: string; target: string; name: string; value: number | null; remaining: number | null};
type Frame = {actions: Turn; events: Event[]; hp: number[]; gauge: number[]; cooldowns: Record<string, number>[];
  allies: StatusEffect[][]; enemies: StatusEffect[][]; ally_hp: (number | null)[]; enemy_charge: number[];
  hand: {actor: number; color: Color}[]; fractures: number[]; enemy_names?: string[];
  reserve_count?: number | null; enemy_resistance?: number[]; target_name?: string;
  chains_completed?: Color[]; locked_cards?: number[]; wave?: number; reserve_positions?: number[]};
type Run = {turns: Frame[]; remaining_hp: number[]; cleared: boolean; enemy_rounds: number;
  defeated: boolean; combat: Combat | null; reserve_hp?: number; timed_out?: boolean};
type Strategy = {team: Choice[]; cost: number; spells: number; target_order: number[];
  early_evade: Run; skip_evade: Run; max_roll: Run};
type CombatTrial = {team: Choice[]; spells: number; target_order: number[]; result: Run; cost: number; sampled: number; roll?: Roll};
type ModelStatus = {provider: string; model: string; external: boolean; ready: boolean};
type ModelAnalysis = {provider: string; model: string; summary: string; priorities: string[]; trial: CombatTrial | null};
type Options = {revision: string; sources: {family: string; url: string}[]; roster: Projection[]; equipment: Essence[];
  combat_trials: CombatTrial[];
  recorded_clear?: CombatTrial | null;
  profile: RosterProfile;
  required_chains?: Color[];
  search: {tested_copies: number; damaging_copies: number; support_only_copies: number; tested_formations: number;
    no_spells: Strategy | null; command_spells: Strategy | null}};
type Enemy = {slot: number; name: string};
type Policy = "early" | "skip";
type Roll = "low" | "high" | "seeded";

const emptyTurn = (): Turn => ({target: 1, skills: [], spells: [], nps: [], commands: []});
const emptyChoice = (): Choice => ({servant: "", essence: null});
const percent = (value: number) => `${value / 10}%`;
const n = (value: number) => value.toLocaleString();
const label = (value: string) => value.replaceAll("-", " ");
const duration = (turns: number) => `${turns} turn${turns === 1 ? "" : "s"}`;
const commandSpellsUsed = (run: Run) => run.turns.reduce((sum, {actions}) =>
  sum + actions.spells.length + (actions.healing_spells?.length ?? 0), 0);

function CopyStats({stats}: {stats: ProjectedStats}) {
  const assumed = (key: string) => stats.assumed.includes(key) ? "*" : "";
  const fou = (value: number, source: string) => `${value.toLocaleString()} (${label(source)})`;
  return <small>
    Lv {stats.level ?? "?"}{assumed("level")} · NP {stats.np}{assumed("np")} · Skills{" "}
    {stats.skills.map((value, i) => `${value}${assumed(`skill-${i + 1}`)}`).join(" / ")} · ATK{" "}
    {stats.atk?.toLocaleString() ?? "?"} · HP {stats.hp?.toLocaleString() ?? "?"} · Fous{" "}
    {fou(stats.fou_atk, stats.fou_atk_source)} ATK / {fou(stats.fou_hp, stats.fou_hp_source)} HP
  </small>;
}

function outcome(run: Run) {
  const hp = run.remaining_hp.reduce((sum, value) => sum + value, 0) + (run.reserve_hp ?? 0);
  if (run.timed_out && !run.defeated) return "Turn limit reached";
  if (run.defeated) return `Party defeated · ${n(hp)} enemy HP left`;
  if (!run.cleared) return `${n(hp)} enemy HP left`;
  if (run.combat) return `Scenario cleared in ${duration(run.turns.length)}`;
  return run.enemy_rounds === 0 ? "Objective completed in the opening chain" :
    `Offensive clear in ${duration(run.turns.length)} · survival unresolved`;
}

function eventText(event: Event) {
  const {kind, actor, target, name, value, remaining} = event;
  switch (kind) {
    case "damage": return `${actor} → ${target} · ${n(value ?? 0)} damage · ${n(remaining ?? 0)} HP left`;
    case "card":
    case "enemy-hit":
    case "enemy-np": return `${actor} → ${target} · ${name} · ${n(value ?? 0)} damage · ${n(remaining ?? 0)} HP left`;
    case "overkill": return `${actor} · ${name} overkill · +${gauge(value ?? 0)} NP`;
    case "heal": return `${actor} → ${target} · healed ${n(value ?? 0)} HP`;
    case "cleanse": return `${actor} → ${target} · removed ${value} debuffs`;
    case "blocked": return `${target} blocked ${actor}'s attack · ${label(name)}`;
    case "ally-defeat": return `${target} fell`;
    case "instant-death": return `${actor} → ${target} · Instant Death branch`;
    case "poison": return `${actor} · ${value} poison damage · ${n(remaining ?? 0)} HP left`;
    case "enemy-sabotage": return `${actor} · Sabotage A · Poison and ATK Down`;
    case "enemy-seal": return `${actor} · Seal buffs surviving enemies`;
    case "rewrite": return `${actor} · Rewrite Program · charge filled and debuffs removed`;
    case "transform": return `${actor} → ${target} · ${n(value ?? 0)} HP after transformation`;
    case "defeat-stun": return `${actor} → ${target} · Stun · ${duration(remaining ?? 0)}`;
    case "guts": return `${actor} · Guts restored ${n(value ?? 0)} HP`;
    case "enemy-support-np": return `${actor} · ${name}`;
    case "enemy-buff": return `${actor} → ${target} · ${label(name)}${value ? ` +${percent(value)}` : ""}`;
    case "enemy-debuff": return `${actor} → ${target} · ${label(name)} · ${duration(remaining ?? 0)}`;
    case "reinforcement": return `${actor} entered slot ${remaining} · ${n(value ?? 0)} HP`;
    case "remove-stacks": return `${actor} → ${target} · removed ${value} protection stacks · ${remaining} left`;
    case "card-lock": return `${actor} · Command Cards sealed this turn`;
    case "chain-objective": return `${name} chain completed · ${remaining} colors remaining`;
    case "withdraw": return `${actor} withdrew after all three chains`;
    case "turn-limit": return `Turn limit reached at turn ${value}`;
    case "wave": return `Wave ${value} entered`;
    case "field-effect": return `${actor} · DEF Up and HP recovery for both sides`;
    case "summon-ready": return `${actor} triggered CRUSH!! · ${percent(value ?? 0)} chance on that attack`;
    case "burn":
    case "poison": return `${actor} · ${n(value ?? 0)} ${kind} damage · ${n(remaining ?? 0)} HP left`;
    case "antibodies": return `${actor} → ${target} · removed ${n(value ?? 0)} poison damage per turn`;
    case "enemy-sacrifice": return `${actor} sacrificed ${target} · ${label(name)}`;
    case "enemy-charge": return `${actor} → ${target} · ${value && value > 0 ? "+" : ""}${value} charge · now ${remaining}`;
    case "cooldown": return `${actor} → ${target} · reduced skill cooldowns by ${value}`;
    case "np-drain": return `${actor} → ${target} · −${gauge(value ?? 0)} NP · gauge ${gauge(remaining ?? 0)}`;
    case "siege": return `${actor} · ${remaining} Siege stacks`;
    case "breakthrough": return `${actor} · Siege reset · charge reduced to ${remaining}`;
    case "fortification": return `${actor} · Damage Cut · ${remaining} uses left`;
    case "disruption": return `${actor} → ${target} · ${n(value ?? 0)} HP lost · ${n(remaining ?? 0)} HP left`;
    case "aura-hp": return `${actor} · max HP ${value && value > 0 ? "+" : ""}${n(value ?? 0)} · ${n(remaining ?? 0)} HP left`;
    case "enemy-cycle": return `${actor} · ${name}`;
    case "enemy-withdraw": return `${actor} withdrew after activating Guts`;
    case "enemy-target-focus": return `${actor} drew the attack with Target Focus`;
    case "weather": return `Field · ${actor}`;
    case "magecraft-tears": return `${actor} · ${remaining} Magecraft Tears`;
    case "mystic-eyes-dry": return `${actor} lost its special resistance and is stunned this round`;
    case "mystic-eyes-rage": return `${actor} entered Berserk after the other eye fell`;
    case "training-menu": return `${actor} · ${name === "exam" ? "Qualification Exam" : `Training Menu (${label(name)})`}`;
    case "additional-training": return `${actor} assigned additional training after the missed exam`;
    case "training-hp-loss": return `${target} · ${n(value ?? 0)} HP lost during training`;
    case "chicken-hp-loss": return `${actor} → ${target} · ${n(value ?? 0)} HP lost · ${n(remaining ?? 0)} HP left`;
    case "chicken-sacrifice": return `${actor} fell to the Hero's curiosity`;
    case "bird-counterattack": return `${actor} · removed ${value} lives · ${remaining} left`;
    case "buff-blocked": return `${target} · ${label(name)} blocked`;
    case "town-siren": return `Field · ${actor}`;
    case "town-dispel": return `${actor} removed ${value} buffs from ${target}`;
    case "town-penalty": return `${target} · Stun for 1 turn · ATK −50% for 2 turns`;
    case "town-demerit": return `${actor} · ATK −50% · loses 5,000 HP per turn`;
    case "device-adaptation": return `${actor} transferred ${percent(value ?? 0)} ${label(name)} resistance to the integrated units`;
    case "tome-interrupt": return `${actor} stunned ${target} as the wave opened`;
    case "tome-charm": return `${actor} was charmed after a Humanoid attack`;
    case "keystone-hp": return `${actor} · ${target} ${value && value > 0 ? "+" : ""}${n(value ?? 0)} HP · ${n(remaining ?? 0)} HP left`;
    case "soul-release": return `${actor} withdrew after ${name}`;
    case "debuff-blocked": return `${target} ignored ${label(name)}`;
    case "curse-spread": return `Curse spread from ${actor} to ${target}`;
    case "break-bar": return `${actor} · HP bar broken · ${n(remaining ?? 0)} HP in the next bar`;
    case "infection": return `${target} · Infection stack ${remaining}`;
    case "infection-blocked": return `${target} resisted Infection`;
    case "infection-treatment": return `${actor} removed ${value} Infection stacks from ${target}`;
    case "infection-damage": return `${actor} lost ${n(value ?? 0)} HP to Infection`;
    case "infection-retreat": return `${actor} withdrew at seven Infection stacks`;
    case "ally-reinforcement": return `${actor} entered the frontline in position ${value}`;
    case "fracture": return `${actor} · ${name} fracture · ${remaining} stacks`;
    case "reborn": return `${actor} · Reborn · ${remaining} stacks left`;
    case "charge": return `${actor} → ${target} · +${gauge(value ?? 0)} NP · gauge ${gauge(remaining ?? 0)}`;
    case "np": return `${actor} · ${name} · OC${value}`;
    case "skill": return `${actor} · Skill ${value} · ${name}`;
    case "evade": return `${target} evaded ${actor}'s ${name || "attack"}${remaining === null ? "" : ` · ${remaining} blocks left`}`;
    case "pierce": return `${actor} bypassed ${target}'s Evade`;
    case "defeat": return `${target} defeated`;
    case "dispel": return `${actor} removed ${label(name)} from ${target}`;
    case "buff":
    case "player-debuff":
    case "defeat-buff": return `${actor} → ${target} · ${label(name)}${value ? ` ${["flat", "hp-loss", "max-hp", "guts", "enemy-charge"].includes(name) ? n(value) : percent(value)}` : ""}${remaining ? ` · ${remaining} turns` : ""}`;
    case "enemy-response": return `${actor} · ${label(name)}${remaining ? ` · ${remaining} turns` :
      value ? ` · ${value} uses` : ""}`;
    default: return actor;
  }
}

function effectsText(effects: StatusEffect[]) {
  return effects.filter(effect => effect.turns !== null || effect.uses !== null).map(effect =>
    `${label(effect.kind)} ${effect.turns === null ? "" : `${effect.turns}T`}${effect.uses === null ? "" : ` ×${effect.uses}`}`
  ).join(", ");
}

function Trace({run, enemies, names}: {run: Run; enemies: Enemy[]; names: string[]}) {
  return <div className="quest-trace">
    <p role="status"><strong>{outcome(run)}</strong> · {run.combat ?
      `Hand seed ${run.combat.seed} · ${run.enemy_rounds} enemy rounds` : `${run.enemy_rounds} unresolved enemy rounds`}</p>
    {run.turns.map((frame, i) => {
      const actions = frame.events.some(event => event.kind !== "enemy-round");
      return <details key={i} open={i === 0 || undefined}>
        <summary>Turn {i + 1}{frame.wave && frame.wave > 1 ? ` · Wave ${frame.wave}` : ""} · {frame.target_name || enemies.find(enemy => enemy.slot === frame.actions.target)?.name}
          {!actions && " · no NP or skill action"}</summary>
        {!!frame.hand?.length && <p><strong>Hand</strong> · {frame.hand.map(card =>
          `${names[card.actor]} ${card.color}`).join(" · ")}</p>}
        <ul className="quest-events">{frame.events.map((event, j) => <li key={j}>{eventText(event)}</li>)}</ul>
        <div className="quest-trace-state">
          <ul aria-label="Enemy state">{frame.hp.map((hp, j) => <li key={j}>
            <strong>{frame.enemy_names?.[j] ?? enemies[j]?.name}</strong> · {n(hp)} HP
            {run.combat && hp > 0 && <small>Charge {frame.enemy_charge[j]}</small>}
            {hp > 0 && frame.fractures?.[j] > 0 && <small>{frame.fractures[j]} fractures</small>}
            {hp > 0 && (frame.enemy_resistance?.[j] ?? 0) > 0 &&
              <small>{frame.enemy_resistance?.[j]} protection stacks</small>}
            {hp > 0 && effectsText(frame.enemies[j]) && <small>{effectsText(frame.enemies[j])}</small>}
          </li>)}</ul>
          <ul aria-label="Allied state">{frame.gauge.map((charge, j) => <li key={j}>
            <strong>{names[j]}</strong> · {gauge(charge)} NP
            {run.combat && <small>{frame.reserve_positions?.includes(j) ? "In reserve" : `${n(frame.ally_hp[j] ?? 0)} HP`}</small>}
            {effectsText(frame.allies[j]) && <small>{effectsText(frame.allies[j])}</small>}
            {!!Object.keys(frame.cooldowns[j]).length && <small>{Object.entries(frame.cooldowns[j]).map(
              ([slot, turns]) => `S${slot} ready in ${turns}T`).join(" · ")}</small>}
          </li>)}</ul>
        </div>
        {typeof frame.reserve_count === "number" && frame.reserve_count > 0 &&
          <p>{frame.reserve_count} reinforcements remaining</p>}
        {!!frame.chains_completed?.length && <p>Completed chains · {frame.chains_completed.join(", ")}</p>}
      </details>;
    })}
  </div>;
}

function ManualTurn({turn, index, team, enemies, combat, onChange, onRemove}: {
  turn: Turn; index: number; team: (Fighter | undefined)[]; enemies: Enemy[];
  combat: boolean;
  onChange: (next: Turn) => void; onRemove: () => void;
}) {
  const [skillKey, setSkillKey] = useState("");
  const [recipient, setRecipient] = useState(0);
  const [np, setNp] = useState("");
  const [command, setCommand] = useState("");
  const [critical, setCritical] = useState(false);
  const [spellTarget, setSpellTarget] = useState("");
  const heals = turn.healing_spells ?? [];
  const spellAvailable = spellTarget !== "" && team[Number(spellTarget)] && turn.spells.length + heals.length < 3;
  const [actor, slot] = skillKey.split("/").map(Number);
  const chosenSkill = team[actor]?.skills.find(skill => skill.slot === slot);
  const needsRecipient = chosenSkill?.effects.some(effect => effect.target === "ally");
  return <fieldset className="quest-manual-turn">
    <legend>Turn {index + 1}</legend>
    <label>Starting target<select value={turn.target} onChange={event => onChange({...turn, target: Number(event.target.value)})}>
      {enemies.map(enemy => <option key={enemy.slot} value={enemy.slot}>{enemy.name}</option>)}
    </select></label>
    <div className="quest-form-row">
      <label>Skill<select value={skillKey} onChange={event => setSkillKey(event.target.value)}>
        <option value="">Choose a skill</option>
        {team.flatMap((fighter, position) => (fighter?.skills ?? []).map(skill => <option key={`${position}/${skill.slot}`} value={`${position}/${skill.slot}`}>
          {fighter?.name} · S{skill.slot} {skill.name}
        </option>))}
      </select></label>
      {needsRecipient && <label>Skill target<select value={recipient} onChange={event => setRecipient(Number(event.target.value))}>
        {team.map((fighter, position) => fighter && <option key={position} value={position}>{fighter.name}</option>)}
      </select></label>}
      <button type="button" disabled={!chosenSkill || turn.skills.length === 9} onClick={() =>
        onChange({...turn, skills: [...turn.skills, {actor, slot, recipient: needsRecipient ? recipient : null}]})}>Add skill</button>
    </div>
    <div className="quest-form-row">
      {combat ? <>
        <label>Command<select value={command} onChange={event => setCommand(event.target.value)}>
          <option value="">Choose a card</option>
          {team.flatMap((fighter, position) => fighter ? [
            ...new Set(fighter.combat?.deck ?? []), ...(fighter.phantasm || fighter.support_np ? ["np"] : []),
          ].map(card => <option key={`${position}/${card}`} value={`${position}/${card}`}>
            {fighter.name} · {card === "np" ? "NP" : card}
          </option>) : [])}
        </select></label>
        <label className="checkbox"><input type="checkbox" checked={critical}
          disabled={!command || command.endsWith("/np")}
          onChange={event => setCritical(event.target.checked)}/>Assume critical</label>
        <button type="button" disabled={!command || turn.commands.length >= 3} onClick={() => {
          const [position, card] = command.split("/");
          onChange({...turn, commands: [...turn.commands, {
            actor: Number(position), card: card as Command["card"], critical: card !== "np" && critical,
          }]});
        }}>Queue command</button>
      </> : <>
      <label>NP<select value={np} onChange={event => setNp(event.target.value)}>
        <option value="">Choose an NP</option>
        {team.map((fighter, position) => (fighter?.phantasm || fighter?.support_np) &&
          <option key={position} value={position}>{fighter.name} · {(fighter.phantasm || fighter.support_np)?.name}</option>)}
      </select></label>
      <button type="button" disabled={np === "" || !(team[Number(np)]?.phantasm || team[Number(np)]?.support_np) || turn.nps.includes(Number(np))}
        onClick={() => onChange({...turn, nps: [...turn.nps, Number(np)]})}>Queue NP</button>
      </>}
      <label>Command Spell<select value={spellTarget} onChange={event => setSpellTarget(event.target.value)}>
        <option value="">Choose a recipient</option>
        {team.map((fighter, position) => fighter && <option key={position} value={position}>{fighter.name}</option>)}
      </select></label>
      <button type="button" disabled={!spellAvailable}
        onClick={() => onChange({...turn, spells: [...turn.spells, Number(spellTarget)]})}>Charge NP</button>
      {combat && <button type="button" disabled={!spellAvailable}
        onClick={() => onChange({...turn, healing_spells: [...heals, Number(spellTarget)]})}>Restore HP</button>}
    </div>
    {(!!turn.skills.length || !!turn.spells.length || !!heals.length || !!turn.nps.length || !!turn.commands.length) && <ol className="quest-events">
      {turn.skills.map((item, i) => <li key={`skill-${i}`}>{team[item.actor]?.name} · S{item.slot}
        {item.recipient !== null && item.recipient !== undefined && ` → ${team[item.recipient]?.name}`}
        <button type="button" onClick={() => onChange({...turn, skills: turn.skills.filter((_, j) => j !== i)})}>Remove skill {i + 1}</button></li>)}
      {turn.spells.map((position, i) => <li key={`spell-${i}`}>{team[position]?.name} · Command Spell
        <button type="button" onClick={() => onChange({...turn, spells: turn.spells.filter((_, j) => j !== i)})}>Remove spell {i + 1}</button></li>)}
      {heals.map((position, i) => <li key={`heal-${i}`}>{team[position]?.name} · Repair Spirit Origin
        <button type="button" onClick={() => onChange({...turn, healing_spells: heals.filter((_, j) => j !== i)})}>Remove HP spell {i + 1}</button></li>)}
      {turn.nps.map((position, i) => <li key={`np-${i}`}>{team[position]?.name} · NP #{i + 1}
        <button type="button" onClick={() => onChange({...turn, nps: turn.nps.filter((_, j) => j !== i)})}>Remove NP {i + 1}</button></li>)}
      {turn.commands.map((item, i) => <li key={`command-${i}`}>{team[item.actor]?.name} · {item.card === "np" ? "NP" : item.card}
        {item.critical && " · critical"}
        <button type="button" onClick={() => onChange({...turn, commands: turn.commands.filter((_, j) => j !== i)})}>Remove command {i + 1}</button></li>)}
    </ol>}
    <button type="button" onClick={onRemove}>Remove turn {index + 1}</button>
  </fieldset>;
}

function QuestModelPanel({path, openTrial}: {path: string; openTrial: (trial: CombatTrial) => void}) {
  const [status, setStatus] = useState<ModelStatus>();
  const [name, setName] = useState("");
  const [language, setLanguage] = useState<"Spanish" | "English">("Spanish");
  const [consent, setConsent] = useState(false);
  const [checked, setChecked] = useState("");
  const [result, setResult] = useState<ModelAnalysis>();
  const suggestedTrial = result?.trial;
  const action = useAction();
  useEffect(() => {
    const abort = new AbortController();
    void api<ModelStatus>("/quest-model", undefined, abort.signal).then(value => {
      if (!abort.signal.aborted) {
        setStatus(value);
        setName(value.model);
      }
    }).catch(() => {
      if (!abort.signal.aborted) setStatus({provider: "unavailable", model: "", external: false, ready: false});
    });
    return () => abort.abort();
  }, []);
  return <details className="quest-editor">
    <summary>Model analysis</summary>
    {!status ? <p role="status">Checking model configuration…</p> : !status.ready ?
      <p>Model analysis is unavailable. Configure CHALDEA_MODEL_PROVIDER, CHALDEA_MODEL_URL and
        CHALDEA_MODEL_NAME in the server environment. The turn simulator is ready.</p> :
      <form onSubmit={event => {
        event.preventDefault();
        void action.run(async () => {
          setResult(undefined);
          setResult(await api<ModelAnalysis>(path.replace("/simulation?", "/analysis?"), {
            method: "POST", body: {model: name.trim(), language, allow_external: consent},
          }));
        });
      }}>
        <div className="quest-form-row">
          <label>Model ({status.provider})<input required maxLength={160} value={name}
            onChange={event => {setName(event.target.value); setChecked(""); setResult(undefined);}}/></label>
          <label>Analysis language<select value={language}
            onChange={event => setLanguage(event.target.value as typeof language)}>
            <option value="Spanish">Español</option><option value="English">English</option>
          </select></label>
        </div>
        {status.external && <label><input type="checkbox" checked={consent}
          onChange={event => setConsent(event.target.checked)}/> Send quest and formation facts to the configured API</label>}
        <div className="quest-form-row">
          <button type="button" disabled={action.busy || !name.trim()} onClick={() => void action.run(async () => {
            setChecked("");
            const response = await api<ModelStatus>("/quest-model/probe", {method: "POST", body: {model: name.trim()}});
            setChecked(response.model);
          })}>Test model</button>
          <button type="submit" disabled={action.busy || !name.trim() || (status.external && !consent)}>
            {action.busy ? "Waiting for model…" : "Analyze this quest"}
          </button>
        </div>
        {checked && <p role="status">{checked} responded to the test.</p>}
        {action.failure && <p className="notice error" role="alert">{action.failure}</p>}
        {result && <section aria-label="Model explanation">
          <p>{result.summary}</p>
          <ul>{result.priorities.map((point, index) => <li key={index}>{point}</li>)}</ul>
          {suggestedTrial && <button type="button" onClick={() => openTrial(suggestedTrial)}>
            {suggestedTrial.result.cleared ? "Open verified victory" : "Open tested attempt"}
          </button>}
        </section>}
      </form>}
  </details>;
}

function SimulationResults({options, path, enemies, cost, synthetic}: {
  options: Options; path: string; enemies: Enemy[]; cost: number | null; synthetic: boolean;
}) {
  const {search, recorded_clear: archived} = options;
  const fighters = options.roster.flatMap(row => row.fighter ? [row.fighter] : [])
    .sort((a, b) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id));
  const essences = [...options.equipment].sort((a, b) => a.name.localeCompare(b.name));
  const fighterFor = (id: string) => fighters.find(row => row.id === id);
  const projectionFor = (id: string) => options.roster.find(row => row.candidate.copy_id === id)?.projected;
  const [strategyKind, setStrategyKind] = useState<"no_spells" | "command_spells">(
    search.no_spells || options.combat_trials.some(item => item.spells === 0) ? "no_spells" : "command_spells");
  const strategy = search[strategyKind];
  const [branch, setBranch] = useState<"early_evade" | "skip_evade" | "max_roll">("early_evade");
  const [view, setView] = useState<"combat" | "np">(archived || options.combat_trials.length ? "combat" : "np");
  const [targeting, setTargeting] = useState<Combat["targeting"]>("spread");
  const [team, setTeam] = useState<Choice[]>([emptyChoice()]);
  const [turns, setTurns] = useState<Turn[]>([emptyTurn()]);
  const [spells, setSpells] = useState(0);
  const [policy, setPolicy] = useState<Policy>("early");
  const [roll, setRoll] = useState<Roll>("low");
  const [combat, setCombat] = useState<Combat | null>(null);
  const [manual, setManual] = useState<{run: Run; names: string[]}>();
  const [reference, setReference] = useState<Run>();
  const [editor, setEditor] = useState(false);
  const [filter, setFilter] = useState("");
  const {run, busy, failure, clear} = useAction();
  const [refined, setRefined] = useState<CombatTrial | null>();
  const verified = archived ?? refined;
  const refining = useAction();
  const manualTeam = team.map(row => fighterFor(row.servant));
  const classByCopy = new Map(options.roster.map(row => [row.candidate.copy_id, row.candidate.class_name]));
  function servantLabel(id: string) {
    const fighter = fighterFor(id);
    if (!fighter) return "";
    const variant = classByCopy.get(id);
    return variant && fighters.some(row => row.name === fighter.name && row.catalog_id !== fighter.catalog_id)
      ? `${fighter.name} (${variant[0].toUpperCase()}${variant.slice(1)})`
      : fighter.name;
  }
  const trial = options.combat_trials.find(item => item.spells === (strategyKind === "no_spells" ? 0 : 3)
    && item.result.combat?.targeting === targeting);
  const shown = view === "combat" ? trial?.result : strategy?.[branch];
  const shownTeam = view === "combat" ? trial?.team : strategy?.team;
  const shownCost = view === "combat" ? trial?.cost : strategy?.cost;
  const shownSpells = view === "combat" ? trial?.spells : strategy?.spells;
  const objective = !!options.required_chains?.length;
  function loadStrategy(choices: Choice[], budget: number, replay: Run, refinementRoll?: Roll) {
    setTeam(choices);
    setTurns(replay.turns.map(frame => frame.actions));
    setReference(replay);
    setSpells(budget);
    setCombat(replay.combat);
    setRoll(refinementRoll ?? (view === "np" && branch === "max_roll" ? "high" : "low"));
    setPolicy(!refinementRoll && view === "np" && branch === "skip_evade" ? "skip" : "early");
    setEditor(true);
    setManual(undefined);
    clear();
  }
  return <>
    <div className="quest-coverage quest-simulation-stats">
      <span><strong>{search.tested_copies}</strong> owned copies screened</span>
      <span><strong>{search.damaging_copies}</strong> with modeled damage NPs</span>
      <span><strong>{fighters.filter(row => row.combat).length}</strong> with normal cards and usable HP</span>
      {!!search.tested_formations && <span><strong>{search.tested_formations}</strong> formations sampled across both spell budgets</span>}
    </div>
    <p className="hint">The roster search uses target damage, area damage and team support.
      Combat trials test shuffled hands and enemy targeting on the shortlisted teams. The results describe those scenarios.
      {cost === null && " Your team cost cap is unknown."}</p>
    <QuestModelPanel path={path} openTrial={trial => loadStrategy(trial.team, trial.spells, trial.result, trial.roll ?? "low")}/>
    {objective && <p>Complete Quick, Arts and Buster chains within seven turns.</p>}
    {(verified || (!objective && !!options.combat_trials.length)) &&
      <div className="quest-refinement">
        {!archived && <button type="button" disabled={refining.busy} onClick={() => void refining.run(async () => {
          setRefined(undefined);
          setRefined(await api<CombatTrial | null>(path.replace("/simulation?", "/refinement?")));
        })}>{refining.busy ? "Testing more turns and formations…" : "Search for a clear"}</button>}
        {refining.failure && <p role="alert" className="notice error">{refining.failure}</p>}
        {refined === null && <p role="status">This search found no clear.</p>}
        {verified && <div>
          <p><strong>Verified clear</strong> · {verified.cost} team cost · {commandSpellsUsed(verified.result)} Command Spells used
            {" · "}{verified.team.map(row => servantLabel(row.servant)).join(" · ")}</p>
          <Trace run={verified.result} enemies={enemies} names={verified.team.map(row => servantLabel(row.servant))}/>
          <button type="button" onClick={() => loadStrategy(verified.team, verified.spells, verified.result, verified.roll ?? "low")}>
            Edit this clear
          </button>
        </div>}
      </div>}
    {!archived && <><div className="quest-form-row">
      <label>Replay mode<select aria-label="Replay mode" value={view} onChange={event => setView(event.target.value as typeof view)}>
        <option value="combat" disabled={!options.combat_trials.length}>Cards and survival</option>
        <option value="np" disabled={objective}>NP and skills only</option>
      </select></label>
      <label>Strategy<select aria-label="Strategy" value={strategyKind} onChange={event => setStrategyKind(event.target.value as typeof strategyKind)}>
        <option value="no_spells" disabled={view === "combat" ?
          !options.combat_trials.some(item => item.spells === 0) : !search.no_spells}>No Command Spells</option>
        <option value="command_spells" disabled={view === "combat" ?
          !options.combat_trials.some(item => item.spells === 3) : !search.command_spells}>Up to 3 Command Spells</option>
      </select></label>
      {view === "combat" ?
        <label>Enemy targeting<select aria-label="Enemy targeting" value={targeting}
          onChange={event => setTargeting(event.target.value as Combat["targeting"])}>
          <option value="spread">Spread attacks</option><option value="focus">Focus and hostile effects</option>
        </select></label> :
        <label>Replay branch<select aria-label="Replay branch" value={branch} onChange={event => setBranch(event.target.value as typeof branch)}>
          <option value="early_evade">Low roll · early scripted reactions</option>
          <option value="skip_evade">Low roll · skip scripted reactions</option>
          <option value="max_roll">High roll · early scripted reactions</option>
        </select></label>}
    </div>
    {shown && shownTeam && shownSpells !== undefined ? <div>
      <p><strong>Frontline</strong> · {shownCost} cost · {commandSpellsUsed(shown)} Command Spells used
        {view === "combat" && trial && ` · ${trial.sampled} combat trials`}</p>
      <ul className="quest-events">{shownTeam.map(choice => {
        const stats = projectionFor(choice.servant);
        return <li key={choice.servant}>
        <strong>{fighterFor(choice.servant)?.name}</strong>
        {choice.essence && ` · ${essences.find(row => row.id === choice.essence)?.name}`}
        {stats && <CopyStats stats={stats}/>}
      </li>;})}</ul>
      <Trace key={`${view}/${strategyKind}/${branch}/${targeting}`} run={shown} enemies={enemies}
        names={shownTeam.map(row => fighterFor(row.servant)?.name ?? "")}/>
      <button type="button" onClick={() => loadStrategy(shownTeam, shownSpells, shown)}>Edit this replay</button>
    </div> : <p className="notice">No supported formation fits this search.</p>}</>}
    <details open={editor} onToggle={event => setEditor(event.currentTarget.open)} className="quest-editor">
      <summary>Build a turn sequence</summary>
      <form onSubmit={event => {
        event.preventDefault();
        void run(async () => {
          setManual(undefined);
          const result = await api<Run>(path, {method: "POST", body: {team, turns, spells, policy, roll, combat}});
          setManual({run: result, names: team.map(row => servantLabel(row.servant))});
          setReference(result);
        });
      }}>
        {team.map((choice, index) => <fieldset key={index} className="quest-form-row">
          <legend>{index < 3 ? `Frontline ${index + 1}` : `Reserve ${index - 2}`}</legend>
          <label>Servant copy<select required value={choice.servant} onChange={event => {
            setTeam(team.map((row, i) => i === index ? {...row, servant: event.target.value} : row));
            setTurns([emptyTurn()]);
            setReference(undefined);
          }}>
            <option value="">Choose an owned copy</option>
            {fighters.map(fighter => <option key={fighter.id} value={fighter.id}
              disabled={!!combat && !fighter.combat ||
                team.some((row, i) => i !== index && fighterFor(row.servant)?.catalog_id === fighter.catalog_id)}>
              {servantLabel(fighter.id)}{fighters.filter(row => row.catalog_id === fighter.catalog_id).length > 1 ? ` · ${fighter.id.slice(0, 8)}` : ""}
            </option>)}
          </select></label>
          <label>Craft Essence<select value={choice.essence ?? ""} onChange={event => setTeam(team.map(
            (row, i) => i === index ? {...row, essence: event.target.value || null} : row))}>
            <option value="">None</option>
            {essences.map(essence => <option key={essence.id} value={essence.id}
              disabled={team.some((row, i) => i !== index && row.essence === essence.id)}>
              {essence.name} · {n(essence.atk)} ATK · {gauge(essence.effects.filter(effect =>
                effect.kind === "charge").reduce((sum, effect) => sum + effect.value, 0))} NP
            </option>)}
          </select></label>
          {index === team.length - 1 && index > 0 && <button type="button" onClick={() => {
            setTeam(team.slice(0, -1)); setTurns([emptyTurn()]); setReference(undefined);
          }}>Remove slot</button>}
        </fieldset>)}
        {team.length < (combat ? 6 : 3) && <button type="button" onClick={() => setTeam([...team, emptyChoice()])}>
          {team.length < 3 ? "Add frontline slot" : "Add reserve slot"}
        </button>}
        <div className="quest-form-row">
          <label>Turn model<select value={combat ? "combat" : "np"} onChange={event => {
            setCombat(event.target.value === "combat" ? {seed: 0, targeting: "spread"} : null);
            if (event.target.value === "np") setTeam(team.slice(0, 3));
            setTurns([emptyTurn()]);
            setReference(undefined);
          }}>
            <option value="np" disabled={objective}>NP and skills only</option><option value="combat">Cards and survival</option>
          </select></label>
          {combat && <>
            <label>Hand seed<input type="number" min={0} max={1000000} value={combat.seed}
              onChange={event => setCombat({...combat, seed: Number(event.target.value)})}/></label>
            <label>Attack pattern<select value={combat.targeting}
              onChange={event => setCombat({...combat, targeting: event.target.value as Combat["targeting"]})}>
              <option value="spread">Spread attacks</option><option value="focus">Focus and hostile effects</option>
            </select></label>
          </>}
          <label>Scripted reactions<select value={policy} onChange={event => setPolicy(event.target.value as Policy)}>
            <option value="early">Earliest eligible</option><option value="skip">Skip</option>
          </select></label>
          <label>Damage roll<select value={roll} onChange={event => setRoll(event.target.value as Roll)}>
            <option value="low">Low</option><option value="high">High</option>
            {combat && <option value="seeded">Seeded</option>}
          </select></label>
          <label>Spell budget<select value={spells} onChange={event => setSpells(Number(event.target.value))}>
            {[0, 1, 2, 3].map(value => <option key={value}>{value}</option>)}
          </select></label>
        </div>
        {turns.map((turn, i) => {
          const slots = reference?.turns[i - 1]?.enemy_names?.map((name, index) => ({name, slot: index + 1})) ?? enemies;
          return <ManualTurn key={i} turn={turn} index={i} team={manualTeam} enemies={slots} combat={!!combat}
            onChange={next => setTurns(turns.map((row, j) => i === j ? next : row))}
            onRemove={() => setTurns(turns.length > 1 ? turns.filter((_, j) => j !== i) : [emptyTurn()])}/>;
        })}
        <div className="quest-form-row">
          <button type="button" disabled={turns.length >= 32} onClick={() => setTurns([...turns, emptyTurn()])}>Add turn</button>
          <button type="submit" disabled={busy}>{busy ? "Replaying…" : "Run turn sequence"}</button>
        </div>
      </form>
      {failure && <p role="alert" className="notice error">{failure}</p>}
      {manual && <Trace run={manual.run} names={manual.names} enemies={enemies}/>}
    </details>
    <details className="quest-editor">
      <summary>Simulation coverage and sources</summary>
      <p className="hint">{synthetic ? "This encounter uses original synthetic combat data." :
        "Servants and Craft Essences use installed Atlas NA " + options.revision + ". Alternative NP variants require account evidence."}
        {" "}Hand draws, enemy targeting and hostile effects describe the selected scenario.</p>
      <label>Find a screened copy<input type="search" value={filter} onChange={event => setFilter(event.target.value)}/></label>
      <ul className="quest-events">{options.roster.filter(row => row.candidate.name.toLowerCase().includes(filter.toLowerCase()))
        .slice(0, filter ? options.roster.length : 12).map(row => <li key={row.candidate.copy_id}>
          <strong>{row.candidate.name}</strong> · {row.fighter?.phantasm ? "Damage NP" : row.fighter ? "Partial combat coverage" : "Evidence or mechanics needed"}
          {row.projected && <CopyStats stats={row.projected}/>}
          {row.notes.length > 0 && <small>{row.notes.join(" · ")}</small>}
        </li>)}</ul>
      <ul className="quest-events">{options.sources.map(source => <li key={source.family}>
        <a href={source.url} target="_blank" rel="noreferrer">{label(source.family)}</a>
      </li>)}</ul>
    </details>
  </>;
}

export function ProjectedRosterAssumptions() {
  return <p className="hint">
    Simulation only. Each copy goes to its natural level cap or a higher recorded cap.
    Skills use at least level 6. NP keeps its recorded rank or uses NP1 when unknown.
    Fous use recorded values or a valid difference between saved stats and the Atlas growth curve.
    Unknown Fous add 0.
  </p>;
}

export function QuestSimulation({path, enemies, cost, synthetic}: {
  path: string; enemies: Enemy[]; cost: number | null; synthetic: boolean;
}) {
  const [profile, setProfile] = useState<RosterProfile>(synthetic ? "saved" : "projected");
  const [preferRecorded, setPreferRecorded] = useState(true);
  const [options, setOptions] = useState<Options>();
  const [failure, setFailure] = useState("");
  const simulationPath = `${path}?profile=${profile}`;
  useEffect(() => {
    const abort = new AbortController();
    const optionsPath = preferRecorded ? simulationPath + "&prefer_recorded=true" : simulationPath;
    void api<Options>(optionsPath, undefined, abort.signal).then(result => {
      if (!abort.signal.aborted) setOptions(result);
    }).catch((error: Error) => {
      if (!abort.signal.aborted) {
        setFailure(error.message);
        if (!preferRecorded) setPreferRecorded(true);
      }
    });
    return () => abort.abort();
  }, [simulationPath, preferRecorded]);
  return <section className="panel quest-simulation">
    <h3>Turn simulation</h3>
    {!synthetic && <label>Roster profile<select value={profile} onChange={event => {
      setOptions(undefined);
      setFailure("");
      setPreferRecorded(true);
      setProfile(event.target.value as RosterProfile);
    }}>
      <option value="projected">Projected roster</option>
      <option value="saved">Saved roster</option>
    </select></label>}
    {synthetic ? <p className="hint">Fixed demo skills and stats · use Signal Lock to counter evasion.</p> :
      profile === "projected" && <ProjectedRosterAssumptions/>}
    {options?.recorded_clear && <>
      <button type="button" disabled={!preferRecorded} onClick={() => {
        setFailure("");
        setPreferRecorded(false);
      }}>{preferRecorded ? "Evaluate other strategies" : "Evaluating other strategies…"}</button>
      {failure && <p role="alert" className="notice error">{failure}</p>}
    </>}
    {options ? <SimulationResults options={options} path={simulationPath} enemies={enemies} cost={cost} synthetic={synthetic}/> :
      failure ? <p role="alert" className="notice error">{failure}</p> :
        <p role="status">Evaluating the owned roster…</p>}
  </section>;
}
