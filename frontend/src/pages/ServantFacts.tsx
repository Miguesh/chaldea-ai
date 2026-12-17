import {useState} from "react";
import {classLabel, type GalleryRecord} from "../showcase";
import {approvedMedia, localPreview, type ShowcaseAsset} from "../showcaseMedia";

const number = new Intl.NumberFormat();
const commands: Record<string, string> = {"1": "Arts", "2": "Buster", "3": "Quick"};
const tracks = [["ascension", "Ascension"], ["skill", "Active skill"], ["append", "Append skill"]];

function value(amount: number | null | undefined) {
  return amount == null ? "Unavailable" : number.format(amount);
}

export function ServantFacts({record, media}: {record: GalleryRecord; media: readonly ShowcaseAsset[]}) {
  const facts = record.servant.facts;
  const length = facts ? Math.min(facts.atk_growth.length, facts.hp_growth.length) : 0;
  const [chosenLevel, setLevel] = useState<number>();
  const [stage, setStage] = useState("ascension");
  if (!facts) return null;
  const level = Math.min(chosenLevel ?? facts.max_level ?? length, length);
  const region = record.servant.region;
  const id = String(record.servant.catalog_id);
  const commandArt = approvedMedia(media, id, "ascension-1", ["command"], region) ??
    (record.local_previews && record.assets.some(ref => ref.family === "commands" && ref.variant === "ascension-1") ?
      localPreview(id, "ascension-1", "command") : undefined);
  const labels = [["Passive skills", facts.passives], ["Append skills", facts.append_skills],
    ["Traits", facts.traits.map(classLabel)], ["Alternate skill records", facts.strengthening],
    ["Noble Phantasm variants", facts.np_variants.length > 1 ? facts.np_variants : []]] as const;
  return <>
    <dl className="origin-facts">
      {facts.atk_base != null && <div><dt>ATK · Base / Max</dt><dd>{value(facts.atk_base)} / {value(facts.atk_max)}</dd></div>}
      {facts.hp_base != null && <div><dt>HP · Base / Max</dt><dd>{value(facts.hp_base)} / {value(facts.hp_max)}</dd></div>}
      {facts.attribute && <div><dt>Attribute</dt><dd>{classLabel(facts.attribute)}</dd></div>}
      {facts.cards.length > 0 && <div><dt>Command deck</dt><dd className="command-deck">{facts.cards.map((card, index) =>
        <span data-command={card} key={index} title={commands[card]} aria-label={commands[card]}>
          {commandArt && <img src={commandArt.url} alt="" loading="lazy" onError={event => {event.currentTarget.hidden = true;}}/>}
          <b>{commands[card]?.[0]}</b>
        </span>)}</dd></div>}
    </dl>
    {length > 0 && <details className="record-evidence"><summary>Level growth</summary>
      <div className="growth-summary"><label>Level {level}<input type="range" min={1} max={length} value={level}
        onChange={event => setLevel(Number(event.target.value))}/></label>
        <output>ATK {value(facts.atk_growth[level - 1])} · HP {value(facts.hp_growth[level - 1])}</output></div>
    </details>}
    {labels.map(([label, entries]) => entries.length ? <details className="record-evidence" key={label}>
      <summary>{label}</summary><ul>{entries.map(name => <li key={name}>{name}</li>)}</ul>
    </details> : null)}
    {facts.development.length > 0 && <details className="servant-materials">
      <summary>Development materials and QP</summary>
      <label>Track<select value={stage} onChange={event => setStage(event.target.value)}>
        {tracks.filter(([key]) => facts.development.some(item => item.track === key)).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
      </select></label>
      <table><thead><tr><th scope="col">From</th><th scope="col">Materials</th><th scope="col">QP</th></tr></thead>
        <tbody>{facts.development.filter(item => item.track === stage).map(item => <tr key={item.source_stage}>
          <td>{item.source_stage}</td><td>{item.materials.map(material => {
            const asset = approvedMedia(media, String(material.id), "default", ["material"], region) ??
              (record.local_previews && material.icon ? localPreview(id, `item-${material.id}`, "material") : undefined);
            return <span className="material-cost" key={material.id}>
              {asset && <img src={asset.url} alt="" loading="lazy" onError={event => {event.currentTarget.hidden = true;}}/>}
              {material.name} × {value(material.amount)}
            </span>;
          })}</td><td>{value(item.qp)}</td>
        </tr>)}</tbody>
      </table>
    </details>}
  </>;
}
