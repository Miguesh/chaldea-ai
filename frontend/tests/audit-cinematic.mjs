/** Browser audit for a disposable local console with both regional artwork indexes. */
import assert from "node:assert/strict";
import {mkdir, readFile, writeFile} from "node:fs/promises";
import {join} from "node:path";
import {chromium} from "playwright";

const [root, inventoryPath, output] = process.argv.slice(2);
const server = new URL(root);
assert.equal(server.hostname, "127.0.0.1");
const inventory = JSON.parse(await readFile(inventoryPath, "utf8"));
const entries = Object.entries(inventory.regions).flatMap(([region, report]) => report.servants.map(row => ({...row, region})));
const profiles = await fetch(new URL("/api/v1/accounts", server)).then(result => result.json());
const jp = profiles.find(profile => profile.region === "JP" && profile.spoiler_preference === "hide");
assert.ok(jp, "The disposable audit console needs a JP profile with spoilers hidden.");
await mkdir(output, {recursive: true});

const sample = new Map();
const add = row => {if (row) sample.set(`${row.region}/${row.id}`, row);};
const na = entries.filter(row => row.region === "NA");
const japanese = entries.filter(row => row.region === "JP");
for (const name of ["Morgan", "Altria Caster", "Oberon", "Mash Kyrielight", "Altria Pendragon", "Martha", "Altria Pendragon (Lily)"]) {
  add(na.find(row => row.name === name));
}
for (const name of new Set(entries.map(row => row.class))) {
  if (![...sample.values()].some(row => row.class === name)) add(entries.find(row => row.class === name));
}
for (const rarity of new Set(na.map(row => row.rarity))) add(na.find(row => row.rarity === rarity));
add([...na].sort((a, b) => b.name.length - a.name.length)[0]);
add([...japanese].sort((a, b) => b.name.length - a.name.length)[0]);
const jpOnly = japanese.filter(row => !na.some(item => item.id === row.id));
for (const index of [0, 8, 16, 24, 32, 40, 48]) add(jpOnly[index]);
for (const index of [28, 59, 87, 121, 164, 204, 255, 362, 401]) {
  if (sample.size >= 30) break;
  add(na[index]);
}
assert.ok(sample.size >= 30);

const browser = await chromium.launch({channel: "chrome"});
const measurements = [];
const errors = [];
const captures = [];
const start = performance.now();

async function open(page, row) {
  const started = performance.now();
  await page.goto(new URL(`/#servants/${row.region}/${row.id}`, server).href, {waitUntil: "domcontentloaded"});
  const hero = page.locator(`.showcase[data-region="${row.region}"][data-catalog-id="${row.id}"] .servant-scene`);
  await hero.getByRole("heading", {name: row.name, exact: true, level: 1}).waitFor({timeout: 12_000});
  assert.equal(await hero.getAttribute("data-composition"), row.mode);
  assert.equal(await hero.locator(".appearance-control select").first().inputValue({timeout: 5_000}), row.default);
  if (row.mode !== "archive") {
    await hero.locator('img[data-ready="true"]').waitFor({timeout: 10_000});
    assert.ok(await hero.locator("img.scene-figure").evaluate(img => img.naturalWidth > 0));
  }
  const record = page.locator("#spirit-origin");
  assert.equal(await record.getByRole("heading", {name: "Spirit Origin"}).count(), 1);
  assert.equal(await record.getByText("ATK · Base / Max").count(), 1);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  return Math.round(performance.now() - started);
}

async function context(width, height) {
  const surface = await browser.newContext({viewport: {width, height}, reducedMotion: "reduce"});
  await surface.addInitScript(id => localStorage.setItem("chaldea-active-account", id), jp.id);
  return surface;
}

try {
  const views = [["desktop", 1440, 960], ["mobile", 390, 844]];
  const tasks = [...sample.values()].flatMap(row => views.map(view => ({row, view})));
  for (const view of [["wide", 1920, 1080], ["tablet", 768, 1024], ["mobile-large", 430, 932]]) {
    for (const row of [na.find(row => row.id === 401900), japanese.find(row => row.id === 800100)]) tasks.push({row, view});
  }
  await Promise.all(views.map(async ([mode, width, height]) => {
    const surface = await context(width, height);
    const page = await surface.newPage();
    for (const {row, view: [label, targetWidth, targetHeight]} of tasks.filter(task =>
      mode === "mobile" ? ["mobile", "mobile-large"].includes(task.view[0]) : !["mobile", "mobile-large"].includes(task.view[0]))) {
      await page.setViewportSize({width: targetWidth, height: targetHeight});
      await open(page, row);
      await page.evaluate(async () => {
        await document.fonts.ready;
        await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
      });
      const path = `${label}-${row.region}-${row.id}.png`;
      await page.screenshot({path: join(output, path), animations: "disabled"});
      captures.push({layout: label, ...row, path});
    }
    await surface.close();
  }));
  console.log(`Captured ${captures.length} screenshots across ${sample.size} distinct Servants.`);

  const surface = await context(1440, 960);
  let next = 0;
  await Promise.all(Array.from({length: 5}, async () => {
    const page = await surface.newPage();
    for (let index = next++; index < entries.length; index = next++) {
      const row = entries[index];
      try {
        measurements.push({region: row.region, id: row.id, mode: row.mode, ms: await open(page, row)});
      } catch (error) {
        errors.push({region: row.region, id: row.id, error: String(error).split("\n")[0]});
      }
      if ((measurements.length + errors.length) % 100 === 0) {
        console.log(`Checked ${measurements.length + errors.length}/${entries.length} live browser routes.`);
      }
    }
    await page.close();
  }));
  await surface.close();
} finally {
  await browser.close();
  await writeFile(join(output, "browser-audit.json"), JSON.stringify({measurements, errors, captures,
    duration_seconds: Math.round((performance.now() - start) / 1000)}, null, 2) + "\n");
}
assert.deepEqual(errors, []);
assert.equal(measurements.length, entries.length);
