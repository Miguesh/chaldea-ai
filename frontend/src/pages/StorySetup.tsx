import {useEffect, useState} from "react";
import {api, apiPath, useAction} from "../client";
import type {Profile} from "../types";
import {PageTitle} from "../ui";
import "../scanner.css";

type ChapterState = "completed" | "in_progress" | "not_started" | "unknown";
type Chapter = {id: number; arc: string; title: string; name: string; priority: number; optional: boolean; artwork: boolean};
type Story = {region: string; revision: string; chapters: Chapter[]};
const states: Record<ChapterState, string> = {unknown: "Unspecified", not_started: "Not started", in_progress: "In progress", completed: "Completed"};

export function StorySetup({profile, onChanged}: {profile: Profile; onChanged: () => Promise<void>}) {
  const base = `/accounts/${profile.id}/story`;
  const [story, setStory] = useState<Story | null>(null);
  const [arc, setArc] = useState("");
  const [changes, setChanges] = useState<Record<number, ChapterState>>({});
  const [level, setLevel] = useState("");
  const [cost, setCost] = useState("");
  const [saved, setSaved] = useState(false);
  const request = useAction();

  useEffect(() => {void request.run(async () => {
    const release = await api<Story>(base);
    setStory(release); setArc(release.chapters[0]?.arc ?? "");
  });}, [base]);

  const chapters = story?.chapters ?? [];
  const arcs = [...new Set(chapters.map(chapter => chapter.arc))];
  const current = Object.fromEntries((profile.story_chapters ?? []).map(item => [item.chapter_id, item.state.value]));
  const changed = Object.keys(changes).length > 0 || level || cost;

  return <>
    <PageTitle title="Story progression" description="Mark the chapters you have reached on your regional story map.">
      <a className="secondary" href="#roster">My Chaldea</a><a className="secondary" href="#roster/scanner">Spirit Origin Scanner</a>
    </PageTitle>
    {request.failure && <p className="notice error" role="alert">{request.failure}</p>}
    {!story && !request.failure && <p role="status">Reading the local Atlas story map…</p>}
    {story && <form className="story-setup" onSubmit={event => {event.preventDefault(); void request.run(async () => {
      await api<Profile>(base, {method: "PATCH", body: {revision: story.revision, chapters: changes,
        master_level: level ? Number(level) : null, team_cost: cost ? Number(cost) : null}});
      await onChanged(); setChanges({}); setLevel(""); setCost(""); setSaved(true);
    });}}>
      {chapters.length ? <section className="panel story-map">
        <div className="panel-heading"><h2>Chapter map</h2><span>{story.region} · Atlas {story.revision}</span></div>
        <div className="tabbar story-arcs" aria-label="Story arcs">{arcs.map(name => <button type="button" key={name} aria-pressed={arc === name} onClick={() => setArc(name)}>{name}</button>)}</div>
        <label className="story-shortcut">Mark last completed main chapter<select value="" onChange={event => {
          if (event.target.value) {
            const id = Number(event.target.value);
            setChanges(previous => ({...previous, [id]: "completed"}));
          }
        }}><option value="">Choose a chapter</option>{chapters.filter(chapter => !chapter.optional).map(chapter =>
          <option key={chapter.id} value={chapter.id}>{chapter.title.replaceAll("\n", " ")}</option>)}</select></label>
        <div className="story-chapters">{chapters.filter(chapter => chapter.arc === arc).map(chapter => <article className="story-chapter" key={chapter.id}>
          {chapter.artwork && <img loading="lazy" src={`${apiPath}${base}/${chapter.id}/art`} alt="" onError={event => {event.currentTarget.hidden = true;}}/>}
          <div><small>{chapter.name !== "-" ? chapter.name : chapter.arc}{chapter.optional ? " · Optional" : ""}</small>
            <h3>{chapter.title.replaceAll("\n", " ")}</h3>
            <label>Progress<select aria-label={`Progress for ${chapter.title.replaceAll("\n", " ")}`} value={changes[chapter.id] ?? current[chapter.id] ?? "unknown"}
              onChange={event => setChanges(previous => ({...previous, [chapter.id]: event.target.value as ChapterState}))}>
              {Object.entries(states).map(([state, label]) => <option key={state} value={state}>{label}</option>)}
            </select></label></div>
        </article>)}</div>
      </section> : <section className="panel"><h2>Chapter map</h2><p>No story export is installed for this region.</p></section>}
      <section className="panel">
        <h2>Master profile</h2><div className="filters">
          <label>Master level<input type="number" min={1} max={500} value={level} placeholder={String(profile.master_level?.value ?? "Optional")} onChange={event => setLevel(event.target.value)}/></label>
          <label>Party cost limit<input type="number" min={1} max={1000} value={cost} placeholder={String(profile.team_cost_limit.value ?? "Optional")} onChange={event => setCost(event.target.value)}/></label>
        </div>
        <button className="primary" disabled={request.busy || !changed}>Save account setup</button>
        {saved && <p role="status">Account setup saved.</p>}
      </section>
    </form>}
  </>;
}
