import {expect, test} from "@playwright/test";
import {execFileSync, spawn, type ChildProcess} from "node:child_process";
import {once} from "node:events";
import {cp, mkdir, mkdtemp, rm} from "node:fs/promises";
import {createServer} from "node:net";
import {tmpdir} from "node:os";
import {basename, dirname, join, resolve} from "node:path";
import {setTimeout as wait} from "node:timers/promises";
import {fileURLToPath} from "node:url";

const root = fileURLToPath(new URL("../..", import.meta.url));
const screenshots = join(root, "frontend", ".playwright-artifacts", "astral");

function pythonForTests() {
  return process.env.CHALDEA_TEST_PYTHON ?? execFileSync("uv", ["run", "--locked", "--no-sync", "python", "-c", "import sys; print(sys.executable)"],
    {cwd: root, encoding: "utf-8", windowsHide: true}).trim();
}

async function availablePort(): Promise<number> {
  const listener = createServer();
  listener.listen(0, "127.0.0.1");
  await once(listener, "listening");
  const address = listener.address();
  if (!address || typeof address === "string") throw new Error("Could not reserve a testing port.");
  await new Promise<void>((done, reject) => listener.close(error => error ? reject(error) : done()));
  return address.port;
}

async function launch(python: string, path: string, port: number, frontend?: string) {
  let output = "";
  const args = ["-m", "chaldea_ai", "--db", path, "serve", "--port", String(port)];
  if (frontend) args.push("--frontend", frontend);
  const server = spawn(python, args, {
    cwd: root, windowsHide: true,
  });
  server.stderr.on("data", chunk => {output += String(chunk);});
  try {
    for (let attempts = 0; attempts < 140; attempts++) {
      if (server.exitCode !== null) throw new Error(output);
      try {
        const response = await fetch(`http://127.0.0.1:${port}/api/v1/system`, {signal: AbortSignal.timeout(650)});
        if (response.ok) return server;
      } catch {
        // The local socket might not be listening yet.
      }
      await wait(100);
    }
    throw new Error(`Server startup timed out. ${output}`);
  } catch (error) {
    await stop(server);
    throw error;
  }
}

async function stop(server: ChildProcess | null) {
  if (server?.exitCode === null && server.signalCode === null) {
    const exited = once(server, "exit");
    server.kill();
    await exited;
  }
}

test("create a roster, plan an upgrade, replay and restart the local app", async ({page}, testInfo) => {
  const python = pythonForTests();
  const temp = await mkdtemp(join(tmpdir(), "chaldea-playwright-"));
  const database = join(temp, "synthetic.sqlite3");
  const port = await availablePort();
  const url = "http://127.0.0.1:" + port;
  let server: ChildProcess | null = null;
  const runtimeErrors: string[] = [];
  page.on("pageerror", error => runtimeErrors.push(error.message));
  await mkdir(screenshots, {recursive: true});

  async function capture(scene: string, fullPage = true) {
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    const file = join(screenshots, testInfo.project.name + "-" + scene + ".png");
    const restoreScroll = await page.evaluate(wholePage => {
      if (!wholePage || innerWidth > 780 || document.querySelector("dialog[open]")) return null;
      const previous = scrollY;
      scrollTo(0, document.documentElement.scrollHeight);
      return previous;
    }, fullPage);
    await page.screenshot({path: file, fullPage, scale: "css", animations: "disabled"});
    if (restoreScroll !== null) await page.evaluate(value => scrollTo(0, value), restoreScroll);
  }

  try {
    server = await launch(python, database, port);
    await page.goto(url);
    await expect(page.getByRole("heading", {name: "Chaldea Security Organization"})).toBeVisible();
    if (testInfo.project.name === "desktop" || testInfo.project.name === "iphone-viewport") {
      const cinema = join(root, "frontend", ".playwright-artifacts", "cinematic");
      await mkdir(cinema, {recursive: true});
      async function recordScene(scene: string) {
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
        await page.evaluate(async () => {
          await document.fonts.ready;
          await Promise.all(document.getAnimations().map(animation => animation.finished.catch(() => {})));
        });
        await page.screenshot({path: join(cinema, testInfo.project.name + "-" + scene + ".png"), scale: "css", animations: "disabled"});
      }
      await expect(page.getByRole("link", {name: "Open Morgan’s record"})).toBeVisible();
      await recordScene("home");
      await page.getByRole("link", {name: "Servants", exact: true}).click();
      await expect(page.getByRole("heading", {name: "Morgan", exact: true})).toBeVisible();
      await page.getByRole("button", {name: "Next Servant"}).click();
      await expect(page.getByRole("heading", {name: "Altria Caster", exact: true})).toBeVisible();
      await page.getByRole("button", {name: "Previous Servant"}).click();
      await expect(page.getByRole("heading", {name: "Morgan", exact: true})).toBeVisible();
      await recordScene("selection");
      const entries = [
        {id: "morgan", number: 309, name: "Morgan", phantasm: "Roadless Camelot"},
        {id: "altria-caster", number: 284, name: "Altria Caster", phantasm: "Around Caliburn"},
        {id: "oberon", number: 316, name: "Oberon", phantasm: "Rye Rhyme Goodfellow"},
      ];
      for (const entry of entries) {
        await page.getByRole("button", {name: new RegExp("^" + entry.name)}).click();
        await page.getByRole("link", {name: "Open Servant record"}).click();
        await expect(page.getByRole("heading", {level: 1, name: entry.name})).toBeVisible();
        await expect(page.locator(".showcase")).toHaveAttribute("data-persona", entry.id);
        await expect(page.getByRole("link", {name: /View artwork on Atlas/})).toHaveAttribute(
          "href", "https://apps.atlasacademy.io/db/NA/servant/" + entry.number + "/assets",
        );
        const appearance = page.getByRole("combobox", {name: "Appearance"});
        await expect(appearance.locator("option")).toHaveCount(4);
        await expect(appearance).toHaveValue("ascension-4");
        await recordScene(entry.id);
        await page.getByRole("button", {name: "Spirit Origin details"}).click();
        await expect(page.getByRole("heading", {name: entry.phantasm})).toBeInViewport();
        await expect(page.locator(".skill-record li")).toHaveCount(3);
        await page.getByText("Catalog source").click();
        await expect(page.getByRole("link", {name: "View Atlas record"})).toBeVisible();
        await page.getByRole("link", {name: "Back to Servants"}).click();
        await expect(page.getByRole("link", {name: "Open Servant record"})).toBeVisible();
      }
      await page.getByRole("link", {name: "Home", exact: true}).click();
    }
    await expect(page.getByRole("heading", {name: "Welcome to Chaldea"})).toBeVisible();
    await page.getByRole("link", {name: "Set up your Master profile"}).click();
    await page.getByRole("button", {name: "Initialize database"}).click();
    await page.getByLabel("Master name").fill("Synthetic Demo Master");
    await page.getByRole("button", {name: "Create account", exact: true}).click();
    await expect(page.getByRole("heading", {name: "Welcome back, Master"})).toBeVisible();
    await expect(page.getByRole("heading", {name: "Your collection awaits"})).toBeVisible();
    await capture("onboarding");

    await page.getByRole("link", {name: "Settings", exact: true}).click();
    await page.getByRole("button", {name: "Load synthetic catalog"}).click();
    await expect(page.getByText("synthetic-v1", {exact: true})).toBeVisible();
    await page.getByLabel("Team cost limit", {exact: true}).fill("20");
    await page.getByRole("button", {name: "Save preferences"}).click();
    await expect(page.getByLabel("Team cost limit", {exact: true})).toHaveValue("20");
    await capture("settings");

    // Exercise switching between regions with a long account name and no shared roster.
    const secondName = "Synthetic JP Profile with a Long Master Name";
    await page.getByLabel("Master name").fill(secondName);
    await page.getByLabel("Game region").selectOption("JP");
    await page.getByRole("button", {name: "Create account", exact: true}).click();
    const selector = page.getByRole("combobox", {name: "Active account"});
    await expect(selector.locator("option:checked")).toHaveText(secondName + " · JP");
    await expect(page.getByText("No catalog snapshot is installed for this region.")).toBeVisible();
    await selector.selectOption({label: "Synthetic Demo Master · NA"});
    await expect(page.getByText("synthetic-v1", {exact: true})).toBeVisible();

    await page.getByRole("link", {name: "Roster", exact: true}).click();
    const add = page.getByRole("button", {name: "Add from catalog"});
    await add.click();
    const catalog = page.getByRole("dialog", {name: "Catalog search"});
    await expect(catalog).toBeVisible();
    await catalog.getByLabel("Find by name").fill("synthetic");
    await catalog.getByRole("button", {name: "Search catalog"}).click();
    await catalog.getByRole("button", {name: "Add copy of Synthetic Servant"}).click();
    await expect(catalog.getByText("Synthetic Servant added to your collection.")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(catalog).toHaveCount(0);
    await expect(add).toBeFocused();

    const cards = page.locator(".owned-list");
    await cards.getByRole("button", {name: /Synthetic Servant.*Level unknown/}).click();
    const servant = page.getByRole("dialog", {name: "Synthetic Servant"});
    await servant.getByRole("button", {name: "Edit attributes"}).click();
    await servant.getByLabel("Level", {exact: true}).fill("30");
    await servant.getByLabel("NP level", {exact: true}).fill("1");
    await servant.getByRole("button", {name: "Save attributes"}).click();
    await expect(servant.getByText("Saved confirmed attributes.")).toBeVisible();
    await servant.getByRole("button", {name: "Back to overview"}).click();
    await servant.getByRole("button", {name: "Skills", exact: true}).click();
    await expect(servant.getByText("No confirmed active skill levels.")).toBeVisible();
    await servant.getByText("Edit active skill").click();
    await servant.getByLabel("Skill ID").fill("1");
    await servant.getByLabel("Skill level").fill("4");
    await servant.getByRole("button", {name: "Save skill"}).click();
    await expect(servant.locator(".source-list")).toContainText("4");
    await servant.getByRole("button", {name: "Append Skills", exact: true}).click();
    await expect(servant.getByText("No confirmed Append skill levels.", {exact: false})).toBeVisible();
    await servant.getByRole("button", {name: "Evidence"}).click();
    await expect(servant.locator(".source-list")).toContainText("confirmed");
    await servant.getByRole("button", {name: "Overview"}).click();
    await capture("servant-detail");
    await servant.getByRole("button", {name: "Close"}).click();

    await add.click();
    await catalog.getByLabel("Find by name").fill("synthetic");
    await catalog.getByRole("button", {name: "Search catalog"}).click();
    await catalog.getByRole("button", {name: "Add copy of Synthetic Servant"}).click();
    await expect(catalog.getByText("Synthetic Servant added to your collection.")).toBeVisible();
    await catalog.getByRole("button", {name: "Close"}).click();
    await expect(cards.locator("li")).toHaveCount(2);
    await expect(cards.getByRole("button", {name: /Synthetic Servant.*Lv\. 30/})).toBeVisible();
    await expect(cards.getByRole("button", {name: /Synthetic Servant.*Level unknown/})).toBeVisible();
    await capture("roster-grid");
    await page.getByLabel("View").selectOption("list");
    await expect(cards).toHaveClass("owned-list list");
    await page.getByLabel("Sort by").selectOption("level");
    await expect(cards.locator("li").first()).toContainText("Lv. 30");

    await cards.getByRole("button", {name: /Synthetic Servant.*Lv\. 30/}).click();
    await servant.getByRole("button", {name: "Development", exact: true}).click();
    await servant.getByRole("link", {name: "Plan an upgrade"}).click();
    await expect(page.getByRole("heading", {name: "Servant Development"})).toBeVisible();
    await expect(page.locator(".character-profile")).toContainText("Level 30");
    await page.getByText("Current skill evidence", {exact: true}).click();
    await expect(page.getByText("Active 1", {exact: true})).toBeVisible();
    await page.getByText("Current skill evidence", {exact: true}).click();
    await page.getByLabel("Target level").fill("32");
    await page.getByRole("button", {name: "Calculate materials"}).click();
    await expect(page.getByText("demo-stone", {exact: true})).toBeVisible();
    await expect(page.getByText("synthetic:chaldea-planning-v1")).toBeAttached();
    await capture("progress");

    await page.getByRole("link", {name: "Operations", exact: true}).click();
    await page.getByLabel("Scenario type").selectOption("verified");
    await page.getByLabel("Scenario JSON").setInputFiles({name: "invalid.json", mimeType: "application/json", buffer: Buffer.from("invalid")});
    await page.getByRole("button", {name: "Run supported scenario"}).click();
    await expect(page.getByRole("alert")).toHaveText("The scenario file must contain valid JSON.");
    await page.getByLabel("Scenario type").selectOption("demo");
    await page.getByRole("button", {name: "Run supported scenario"}).click();
    await expect(page.getByRole("heading", {name: "Battle replay"})).toBeVisible();
    await expect(page.getByText("Feasible within the model", {exact: true})).toBeVisible();
    await expect(page.getByText("NP attacker in this replay")).toBeVisible();
    await expect(page.getByText("90 HP", {exact: true})).toHaveCount(2);
    await expect(page.locator(".turns li")).toHaveCount(1);
    await capture("formation");
    await page.getByRole("button", {name: /Wave 3/}).click();
    await expect(page.getByText("120 HP", {exact: true})).toBeVisible();
    await expect(page.locator(".turns li")).toHaveCount(2);
    await expect(page.getByText("70% → 100%", {exact: true})).toBeVisible();
    await page.getByText("Scope and assumptions").click();
    await expect(page.getByText(/Scenario-provided lower bounds/)).toBeVisible();
    await capture("replay");

    await page.getByRole("link", {name: "AI", exact: true}).click();
    await page.getByRole("button", {name: "Assess account"}).click();
    await expect(page.getByText("Copies with unconfirmed level or NP")).toBeVisible();
    await capture("ai");

    await stop(server);
    server = null;
    server = await launch(python, database, port);
    await page.goto(url);
    await expect(page.getByRole("heading", {name: "Welcome back, Master"})).toBeVisible();
    await expect(page.getByText("Distinct Servants", {exact: true})).toBeVisible();
    await capture("home", false);
    await page.locator(".preview-cards").getByRole("link", {name: /Synthetic Servant/}).click();
    await expect(servant).toBeVisible();
    await servant.getByRole("button", {name: "Close"}).click();
    await expect(cards.locator("li")).toHaveCount(2);
    await expect(cards.getByRole("button", {name: /Synthetic Servant.*Lv\. 30/})).toBeVisible();
    if (testInfo.project.name === "desktop") {
      const accounts = await page.request.get(url + "/api/v1/accounts");
      const profiles = await accounts.json() as {display_name: string; id: string}[];
      const target = profiles.find(profile => profile.display_name === "Synthetic Demo Master");
      if (!target) throw new Error("Synthetic NA profile was not found after restart.");
      for (let index = 0; index < 48; index++) {
        const addition = await page.request.post(url + "/api/v1/accounts/" + target.id + "/servants", {
          headers: {"X-Chaldea-Request": "1"},
          data: {catalog_id: "demo-servant-001", snapshot_id: "synthetic-v1"},
        });
        expect(addition.status()).toBe(201);
      }
      await page.reload();
      await expect(cards.locator("li")).toHaveCount(48);
      await page.getByRole("button", {name: "Show more copies"}).click();
      await expect(cards.locator("li")).toHaveCount(50);
      await page.getByLabel("Search collection").fill("no matching name");
      await expect(page.getByRole("heading", {name: "No matching copies"})).toBeVisible();
    }
    expect(runtimeErrors).toEqual([]);
  } finally {
    await stop(server);
    if (dirname(resolve(temp)) === resolve(tmpdir()) && basename(temp).startsWith("chaldea-playwright-")) {
      await rm(temp, {recursive: true, force: true, maxRetries: 2});
    }
  }
});

test("load approved figure derivatives and browse a regional dossier without changing account state", async ({page}, testInfo) => {
  test.skip(!["desktop", "iphone-viewport"].includes(testInfo.project.name), "Artwork layout is covered on desktop and mobile.");
  const python = pythonForTests();
  const temp = await mkdtemp(join(tmpdir(), "chaldea-playwright-"));
  const database = join(temp, "gallery.sqlite3");
  const frontend = join(temp, "build");
  const port = await availablePort();
  const url = "http://127.0.0.1:" + port;
  let server: ChildProcess | null = null;
  try {
    await cp(join(root, "frontend", "dist"), frontend, {recursive: true});
    execFileSync(python, ["-c", `
import json, sys
from pathlib import Path
from PIL import Image, ImageDraw
from chaldea_ai.bootstrap import create_runtime
from chaldea_ai.domain.account import SpoilerPreference
from chaldea_ai.domain.catalog import Region
from chaldea_ai.infrastructure.artwork_catalog import ArtworkCatalog, GalleryRelease, normalize_gallery_record, registry_path
from scripts.stage_showcase_art import stage
db, frontend = (Path(argument).resolve() for argument in sys.argv[1:])
runtime = create_runtime(db)
runtime.database.initialize()
runtime.accounts.create("Artwork fixture", Region.NA, spoilers=SpoilerPreference.SHOW)
catalog = ArtworkCatalog(registry_path(db))
ids = [(800100, 1, "Mash Kyrielight"), (100100, 2, "Altria Pendragon"), (704000, 309, "Morgan")]
ids.extend((9100000 + index, 500 + index, f"Navigation Servant {index:02d}") for index in range(1, 43))
records = []
for ident, number, name in ids:
    url = f"https://static.atlasacademy.io/NA/test/{ident}.png"
    records.append(normalize_gallery_record(Region.NA, {
        "id": ident, "collectionNo": number, "name": name, "className": "saber", "rarity": 5,
        "type": "normal", "extraAssets": {"charaGraph": {"ascension": {"1": url, "4": url},
        "costume": {"100130": url}}, "charaFigure": {"ascension": {"1": url, "3": url}}},
    }))
catalog.install(GalleryRelease(Region.NA, "test-render", "local fixture", 0, True), records)
source = db.parent / "artwork.json"
figure = Image.new("RGBA", (240, 400))
ImageDraw.Draw(figure).ellipse((40, 20, 199, 379), fill=(121, 199, 234, 205))
figure.save(db.parent / "geometry.png")
Image.new("RGB", (150, 210), (48, 88, 100)).save(db.parent / "swatch.png")
assets = []
for variant, kind, file in (("ascension-1", "figure", "geometry.png"), ("ascension-3", "figure", "geometry.png"),
                            ("ascension-4", "card", "swatch.png"), ("costume-100130", "card", "swatch.png")):
    assets.append(dict(region="NA", catalogId="100100", variant=variant, kind=kind, file=file,
                       credit="Original geometry generated by the browser test",
                       rights_reference="Source expression in the browser test", released_confirmed=True))
assets.append(dict(region="NA", catalogId="800100", variant="ascension-1", kind="portrait", file="swatch.png",
                   credit="Original test swatch", rights_reference="Source expression in the browser test", released_confirmed=True))
source.write_text(json.dumps(dict(version=2, rights_confirmed=True, assets=assets)))
stage(source, frontend / "approved-media")
`, database, frontend], {cwd: root, windowsHide: true});
    server = await launch(python, database, port, frontend);
    await page.emulateMedia({reducedMotion: "reduce"});
    await page.goto(url + "/#servants");
    await expect(page.getByRole("heading", {name: "Browse Servants"})).toBeVisible();
    await expect(page.getByRole("link", {name: /Mash Kyrielight/})).toBeVisible();
    await page.getByRole("link", {name: /Mash Kyrielight/}).click();
    await expect(page.locator(".servant-scene")).toHaveAttribute("data-composition", "portrait");
    await expect(page.locator(".scene-figure")).toHaveAttribute("data-ready", "true");
    await page.getByRole("button", {name: "Feature on Home"}).click();
    await page.getByRole("link", {name: "Home", exact: true}).click();
    await expect(page.getByRole("link", {name: "Open Mash Kyrielight’s record"})).toBeVisible();
    await page.getByRole("link", {name: "Servants", exact: true}).click();
    const library = page.getByRole("region", {name: "Browse Servants"});
    await library.getByRole("button", {name: "List", exact: true}).click();
    await expect(library.locator(".visual-catalog")).toHaveAttribute("data-view", "list");
    await library.getByRole("button", {name: "Grid", exact: true}).click();
    await library.getByRole("searchbox", {name: "Name", exact: true}).fill("Altria");
    await library.getByRole("button", {name: "Search Servants"}).click();
    await expect(page.getByRole("link", {name: /Mash Kyrielight/})).toHaveCount(0);
    await page.getByRole("link", {name: /Altria Pendragon/}).click();
    await expect(page.getByRole("heading", {level: 1, name: "Altria Pendragon"})).toBeVisible();
    await expect(page.getByRole("link", {name: /View artwork on Atlas/})).toHaveAttribute(
      "href", "https://apps.atlasacademy.io/db/NA/servant/2/assets",
    );
    const appearance = page.getByRole("combobox", {name: "Appearance"});
    const image = page.locator("img.scene-figure");
    await expect(appearance).toHaveValue("ascension-4");
    await expect(image).toHaveAttribute("data-kind", "card");
    await expect(page.locator(".servant-scene")).toHaveAttribute("data-composition", "illustration");
    await expect(image).toHaveAttribute("data-ready", "true");
    const finalCardUrl = await image.getAttribute("src");
    await appearance.selectOption("ascension-3");
    await expect(image).toHaveAttribute("data-kind", "figure");
    await expect(page.locator(".servant-scene")).toHaveAttribute("data-composition", "figure");
    await expect(image).toHaveAttribute("data-ready", "true");
    expect(await image.evaluate(element => (element as HTMLImageElement).naturalHeight)).toBe(360);
    await expect(image).toHaveCSS("object-fit", "contain");
    await expect(page.locator(".scene-content")).toHaveCSS("animation-name", "none");
    await appearance.selectOption("ascension-4");
    await expect(page.locator(".scene-credit")).toContainText("Saint Graph · Final ascension");
    const cards = page.getByRole("region", {name: "Saint Graph gallery"});
    await expect(cards.getByRole("img", {name: /Final ascension Saint Graph/})).toBeVisible();
    await cards.getByRole("button", {name: "Spiritron Dress 1"}).click();
    await expect(appearance).toHaveValue("costume-100130");
    await expect(cards.getByRole("img", {name: /Spiritron Dress 1 Saint Graph/})).toBeVisible();
    await cards.getByRole("button", {name: "View full artwork"}).click();
    await expect(page.getByRole("dialog", {name: /Altria Pendragon.*Spiritron Dress 1/})).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toHaveCount(0);
    const account = await page.request.get(url + "/api/v1/accounts");
    const [profile] = await account.json();
    const state = await page.request.get(url + "/api/v1/accounts/" + profile.id).then(response => response.json());
    expect(state.account.servants).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.route(url + finalCardUrl, route => route.abort());
    await page.reload();
    await expect(page.locator(".scene-credit")).toContainText("Artwork could not load");

    await page.getByRole("link", {name: "Back to Servants"}).click();
    const search = library.getByRole("searchbox", {name: "Name", exact: true});
    const sort = library.getByRole("combobox", {name: "Sort by"});
    const rarity = library.getByRole("combobox", {name: "Rarity"});
    const range = library.getByRole("status");
    const next = library.getByRole("button", {name: "Next page"});
    await search.fill("Navigation Servant");
    await library.getByRole("button", {name: "Search Servants"}).click();
    await sort.selectOption("name");
    await rarity.selectOption("5");
    await expect(range).toContainText("1–18 of 42");
    await next.click();
    await expect(range).toContainText("19–36 of 42");
    await next.click();
    await expect(range).toContainText("37–42 of 42");

    const entry = library.getByRole("link", {name: /Navigation Servant 37/});
    await entry.click();
    await expect(page.getByRole("heading", {level: 1, name: "Navigation Servant 37"})).toBeVisible();
    await page.goBack();
    await expect(range).toContainText("37–42 of 42");
    await expect(search).toHaveValue("Navigation Servant");
    await expect(sort).toHaveValue("name");
    await expect(rarity).toHaveValue("5");

    await entry.click();
    await page.getByRole("link", {name: "Back to Servants"}).click();
    await expect(range).toContainText("37–42 of 42");
    await page.reload();
    await expect(range).toContainText("37–42 of 42");
    await rarity.selectOption("");
    await expect(range).toContainText("1–18 of 42");
  } finally {
    await stop(server);
    if (dirname(resolve(temp)) === resolve(tmpdir()) && basename(temp).startsWith("chaldea-playwright-")) {
      await rm(temp, {recursive: true, force: true, maxRetries: 2});
    }
  }
});

test("review private scanner evidence and confirm story setup", async ({page}, testInfo) => {
  test.skip(!["desktop", "iphone-viewport"].includes(testInfo.project.name), "Scanner controls are covered on desktop and mobile.");
  const profile = {id: "fixture", display_name: "Scanner fixture", region: "NA", spoiler_preference: "hide",
    story_progression: {status: "unknown", value: null}, team_cost_limit: {status: "unknown", value: null},
    preferences: [], development_objectives: [], story_chapters: [] as object[]};
  const recording = {id: "fixture-recording", name: "Fixture 1.MP4", bytes: 1024, hint: "servant_level"};
  const job = {id: "fixture-job", stage: "ready", revision: "abc123", current: 1, frames_done: 0, frames_total: 0,
    error: "", files: [{recording, cached: "fixture", error: ""}]};
  const proposal = {id: "servant/42/1", kind: "servant", name: "Fixture Servant", catalog_id: "42", duplicate: false,
    values: {level: 50}, conflicts: {}, observations: ["fixture", "another-recording"].map((recording, index) => ({
      recording, frame_ms: 400, crop: index === 0 ? "fixture-crop" : "other-fixture-crop", screen: "servant_level",
      candidates: [{catalog_id: "42", name: "Fixture Servant", score: 0.97}], fields: [{field: "level", raw: "50/70", value: 50}]}))};
  const essence = {...proposal, id: "craft_essence/61/1", kind: "craft_essence", name: "Fixture Craft Essence", catalog_id: "61"};
  const duplicate = {...proposal, id: "servant/42/2", name: "Duplicate copy", duplicate: true};
  const uncertain = {...proposal, id: "unknown/1", name: "Uncertain identity", catalog_id: ""};
  let previewed = false;
  let confirmed = false;
  let confirmRequests = 0;
  let showSavedCopies = false;
  const ownedCopy = (row: typeof proposal) => ({id: `owned-${row.catalog_id}`, reference: {
    kind: row.kind, catalog_id: row.catalog_id, snapshot_id: "fixture", region: "NA",
  }, level: {value: null, status: "unknown"}});
  const oneChange = [{proposal_id: proposal.id, copy_id: "copy-1", name: proposal.name, action: "add", fields: {level: 50}}];
  const chrome = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a8ioAAAAASUVORK5CYII=", "base64");
  await page.route("**/api/v1/**", async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname.slice("/api/v1".length);
    let json: object;
    if (path === "/system") json = {database: "ready", version: "0.3.0", snapshots: [], capabilities: []};
    else if (path === "/accounts") json = [profile];
    else if (path === "/accounts/fixture") json = {account: {profile,
      servants: showSavedCopies ? [ownedCopy(proposal)] : [], craft_essences: showSavedCopies ? [ownedCopy(essence)] : [], class_scores: []},
      catalog: [], pending_scan_count: 0};
    else if (path.endsWith("/recordings")) json = [recording];
    else if (path.endsWith("/jobs")) json = {...job, stage: "queued", current: 0};
    else if (path.endsWith("/jobs/latest")) {await route.fulfill({json: confirmed ? job : null}); return;}
    else if (path.endsWith("/fixture-job")) json = job;
    else if (path.endsWith("/review")) json = {job, roster_revision: "1".repeat(64), proposals: [proposal, essence, duplicate, uncertain], sources: [
      {media: {digest: "fixture", duration_ms: 800}, sampled: 2, cells: 1, matched: 1, screens: {servant_level: 1}, reviews: []}]};
    else if (path.endsWith("/attributes")) json = {roster_revision: "1".repeat(64), choices: [{proposal_id: proposal.id,
      catalog_id: proposal.catalog_id, target: "owned-42", add_separate_copy: false, overwrite: false, fields: {level: 50}}],
      coverage: {level: {saved: 0, proposed: 1, shown_dash: 0}, append_1: {saved: 0, proposed: 0, shown_dash: 1}},
      disagreements: [{proposal_id: proposal.id, field: "atk", saved: 720, detected: 4320, crop: "fixture-crop"}]};
    else if (path.endsWith("/preview")) {
      const choices = request.postDataJSON().choices;
      if (choices[0].target === "owned-42") {
        expect(choices[0].fields).toEqual({level: 50});
        await route.fulfill({json: {approval: "attribute-preview", changes: [{...oneChange[0], action: "update", copy_id: "owned-42"}]}});
        return;
      }
      if (choices.length > 1) {
        expect(choices.map(item => item.proposal_id).sort()).toEqual([essence.id, proposal.id].sort());
        expect(choices.map(item => item.fields)).toEqual([{}, {}]);
        await route.fulfill({json: {approval: "bulk-preview", changes: [
          {...oneChange[0], fields: {}},
          {proposal_id: essence.id, copy_id: "copy-2", name: essence.name, action: "add", fields: {}},
        ]}});
        return;
      }
      expect(choices[0].fields).toEqual(confirmed ? {} : {level: 50});
      previewed = true;
      json = {approval: "fixture-token", changes: oneChange};
    } else if (path.endsWith("/confirm")) {
      confirmRequests += 1;
      expect(previewed).toBe(true);
      expect(request.postDataJSON().approval).toBe("fixture-token");
      confirmed = true; json = oneChange;
    } else if (path.endsWith("/story") && request.method() === "PATCH") {
      expect(request.postDataJSON().chapters).toEqual({100: "completed"});
      profile.story_chapters = [{chapter_id: 100, revision: "abc123", state: {value: "completed", status: "confirmed"}}];
      json = profile;
    } else if (path.endsWith("/story")) {
      json = {region: "NA", revision: "abc123", chapters: [{id: 100, arc: "Singularities", title: "Fixture chapter", name: "Fixture", priority: 1, optional: false, artwork: true}]};
    } else if (path.endsWith("/fixture-crop") || path.endsWith("/art") || path.includes("/art/portrait/")) {
      await route.fulfill({contentType: "image/png", body: chrome}); return;
    } else {await route.fulfill({status: 404, json: {}}); return;}
    await route.fulfill({json});
  });
  const python = pythonForTests();
  const temp = await mkdtemp(join(tmpdir(), "chaldea-playwright-"));
  const port = await availablePort();
  let server: ChildProcess | null = null;
  try {
    server = await launch(python, join(temp, "scanner.sqlite3"), port);
    await page.goto(`http://127.0.0.1:${port}/#roster/scanner`);
    await expect(page.getByRole("heading", {name: "Spirit Origin Scanner"})).toBeVisible();
    await expect(page.getByText(recording.name)).toBeVisible();
    await page.getByRole("button", {name: "Analyze recordings"}).click();
    await expect(page.getByRole("heading", {name: "Review the reconstruction"})).toBeVisible();
    await expect(page.getByRole("button", {name: "Confirm and import"})).toBeDisabled();
    const importPanel = page.getByRole("region", {name: "Import reviewed copies"});
    await page.getByRole("searchbox", {name: "Search proposals"}).fill(proposal.name);
    await importPanel.getByRole("button", {name: "Select all (2)", exact: true}).click();
    await expect(importPanel.getByRole("status")).toHaveText("2 selected");
    await expect(importPanel.getByText("1 Servant · 1 Craft Essence")).toBeVisible();
    await expect(importPanel.getByText("2 new · 0 updates · 0 unchanged")).toBeVisible();
    await expect(importPanel.getByRole("button", {name: "Confirm and import"})).toBeEnabled();
    expect(confirmRequests).toBe(0);
    await importPanel.getByRole("button", {name: "Clear selection"}).click();
    await importPanel.getByRole("button", {name: "Select suggested identities (1)"}).click();
    await expect(importPanel.getByRole("status")).toHaveText("1 selected");
    await expect(importPanel.getByRole("button", {name: "Suggested identities selected (1)"})).toBeDisabled();
    await expect(importPanel.getByRole("button", {name: "Preview account changes"})).toBeEnabled();
    await expect(importPanel).toBeInViewport();
    await page.getByText("Evidence and corrections", {exact: true}).click();
    await expect(page.getByRole("img", {name: "Private recording crop"})).toBeVisible();
    await page.getByRole("spinbutton", {name: "Level", exact: true}).fill("50");
    await page.getByRole("button", {name: "Preview account changes"}).click();
    await expect(page.getByText("1 new · 0 updates · 0 unchanged")).toBeVisible();
    await expect(importPanel.getByRole("button", {name: "Suggested identities selected (1)"})).toBeDisabled();
    expect(confirmed).toBe(false);
    await page.getByRole("button", {name: "Confirm and import"}).click();
    await expect(page.getByText(/Reviewed import complete/)).toBeVisible();
    expect(confirmed).toBe(true);
    await page.getByRole("link", {name: "Complete story setup"}).click();
    await expect(page.getByRole("heading", {name: "Fixture chapter"})).toBeVisible();
    await page.getByRole("combobox", {name: "Mark last completed main chapter"}).selectOption("100");
    await page.getByRole("button", {name: "Save account setup"}).click();
    await expect(page.getByText("Account setup saved.")).toBeVisible();
    await expect(page.getByRole("combobox", {name: "Progress for Fixture chapter"})).toHaveValue("completed");
    await page.getByRole("link", {name: "Spirit Origin Scanner"}).click();
    await expect(page.getByRole("heading", {name: "Review the reconstruction"})).toBeVisible();
    await page.goto(`http://127.0.0.1:${port}/#roster/scanner?review=servants`);
    await expect(page.getByRole("heading", {name: "Account changes"})).toBeVisible();
    await expect(page.getByRole("button", {name: "Confirm and import"})).toBeEnabled();
    await page.reload();
    await expect(page.getByRole("button", {name: "Confirm and import"})).toBeEnabled();
    showSavedCopies = true;
    await page.reload();
    const savedPanel = page.getByRole("region", {name: "Saved collection"});
    await expect(savedPanel.getByText("2 suggested identities are already in your collection.")).toBeVisible();
    await expect(savedPanel.getByRole("link", {name: "Open my collection"})).toHaveAttribute("href", "#roster");
    await expect(page.getByRole("button", {name: "Confirm and import"})).toHaveCount(0);
    await savedPanel.getByRole("button", {name: "Review pending copies (2)"}).click();
    await expect(page.getByRole("combobox", {name: "Review filter"})).toHaveValue("unresolved");
    const remaining = page.getByRole("region", {name: "Review the reconstruction"}).getByRole("article");
    await expect(remaining).toHaveCount(2);
    await expect(remaining.filter({hasText: "Separate copy needs review"})).toBeVisible();
    await expect(remaining.filter({hasText: "Identity needs review"})).toBeVisible();
    await page.goto(`http://127.0.0.1:${port}/#roster/scanner?review=attributes`);
    await expect(page.getByText("0 new · 1 updates · 0 unchanged")).toBeVisible();
    await expect(page.getByText("Level 1", {exact: true})).toBeVisible();
    await expect(page.getByRole("heading", {name: "Servant attribute coverage"})).toBeVisible();
    await expect(page.getByText(/Append 1.*1 shown as —/)).toBeVisible();
    await page.getByText("Review all selected changes", {exact: true}).click();
    await expect(page.getByRole("link", {name: "Source crop"})).toBeVisible();
    await expect(page.getByRole("button", {name: "Confirm and import"})).toBeEnabled();
    await page.getByText("Differences with saved values (1)").click();
    await expect(page.getByText(/Saved 720.*Detected 4320/)).toBeVisible();
    await page.getByRole("button", {name: "Select this correction"}).click();
    await expect(page.getByRole("button", {name: "Correction selected"})).toBeDisabled();
    await expect(page.getByRole("button", {name: "Confirm and import"})).toBeDisabled();
    expect(confirmRequests).toBe(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  } finally {
    await stop(server);
    if (dirname(resolve(temp)) === resolve(tmpdir()) && basename(temp).startsWith("chaldea-playwright-")) {
      await rm(temp, {recursive: true, force: true, maxRetries: 2});
    }
  }
});
