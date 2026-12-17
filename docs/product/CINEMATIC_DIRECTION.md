# Cinematic direction milestone

The full-catalog iteration uses a reusable `CinematicHero` with separate environmental, lighting, ornament, artwork, foreground and content layers. Illustration stages sample the installed image's palette and extend its own colors into the scene. Clean approved figures use the original environmental assets and keep their silhouette within the stage. Portrait-only and archive states keep the same interaction model. See the [current UI specification](UI_UX_SPECIFICATION.md).

The [artwork registry and delivery guide](../research/artwork-assets.md) records the subsequent general Servant routes, expanded discovery and permissioned image processing. Its v2 manifest instructions supersede the original single-file staging example below.

## Rendered reference

The official Honkai pages were opened in Chrome at 1440 × 900 and an emulated 390 × 844. Home passes from a star-trail transition to full-window campaign art with horizontal navigation in front. The character view layers a world environment, a large character plane, concise editorial copy and selection controls. The phone rendition tested retained a wide stage and cropped some controls in the observed view. CHALDE.AI uses these composition principles with original branding and scenes and a stacked phone layout. [Official home](https://hsr.hoyoverse.com/en-us/home) · [Official character page](https://hsr.hoyoverse.com/en-us/character)

## Demonstrated scope

The site uses a horizontal global header. Home presents Chaldea Security Organization and a Morgan feature against an original polar command center. Servants opens a three-record carousel with dedicated pages for Morgan, Altria Caster and Oberon. Their themes use an asymmetrical throne hall, a low warm dawn composition and a mirrored nocturnal forest. The theme configures color, art placement and foreground treatment. Character changes animate with a reduced-motion alternative. A keyboard-accessible control moves into the Spirit Origin record, including references to matching owned NA copies.

The public NA display records come from Atlas Nice Servant revision `3f038c`. The gallery opens without an account or installed catalog. Those display facts are distinct from account-region and combat data. Environment titles and introductions are original editorial copy. [Morgan](https://api.atlasacademy.io/nice/NA/servant/309) · [Altria Caster](https://api.atlasacademy.io/nice/NA/servant/284) · [Oberon](https://api.atlasacademy.io/nice/NA/servant/316)

The archive audit captured the NA catalog and one Nice Servant batch for each featured ID in a disposable database. The offline read retained `charaGraph`, `charaFigure` and `faces` for all three. Archive verification passed for four manifests and thirteen response links.

## Asset audit and permissions

| Category | Atlas reference | Local presentation |
| --- | --- | --- |
| Ascension and final illustration | `extraAssets.charaGraph`, stages 1–4 for all three records. | Each stage can resolve an approved figure, card or portrait. |
| Full figures and narrow figures | `charaFigure.ascension`, stages 1–3. `narrowFigure.ascension`, stages 1–4. | Full figure has priority and scales across the scene. |
| Faces | `BasicServant.face` and `extraAssets.faces`. | Optional approved portrait. |
| Costumes | Morgan `704030`, Altria Caster none, Oberon `2800130` and `2800140`. | Selectable by indexed Spiritron Dress when media is staged. |
| Craft Essences, skills and materials | `BasicEquip.face`, Nice Equip image references, `NiceSkill.icon` and `NiceItem.icon`. | The manifest accepts these categories. Gallery skills render approved slot art. CE and material placements are pending. |
| Class marks | The catalog provides class identifiers. An image source with applicable rights was not established. | Original class symbols, or explicitly staged approved class art. |

Atlas archive batches retain the JSON and its reference fields. URL availability establishes neither authorization nor offline image bytes. The official Japanese fan guidelines restrict copying game imagery and icons. The project requires a specific grant for the local use and any intended redistribution. Official figures, portraits, costumes and icons are therefore absent from this build. The gallery uses original scene art and requests no third-party images. [Atlas OpenAPI schema](https://api.atlasacademy.io/openapi.json) · [Official FGO fan guidelines](https://www.fate-go.jp/guidelines/)

### Stage permissioned art

Keep the images, grants and manifest outside the repository in a user-controlled local directory. This example assumes permission has already been obtained. Each source file must be a PNG, JPEG, WebP or AVIF of at most 12 MB in the same directory as the manifest.

```json
{
  "version": 1,
  "rights_confirmed": true,
  "assets": [
    {
      "region": "NA",
      "catalogId": "704000",
      "kind": "figure",
      "variant": "ascension-1",
      "file": "provided.webp",
      "credit": "Required attribution for the approved file",
      "rights_reference": "Internal reference to the recorded grant"
    }
  ]
}
```

Use `ascension-1` through `ascension-4` or `costume-ID` for gallery art, a lowercase class name with `default` for class marks, and the Servant ID with `slot-1` through `slot-3` for skill icons.

```powershell
uv run --locked python scripts/stage_showcase_art.py C:\path\to\local-artwork.json
npm.cmd --prefix frontend run build
```

Vite includes staged files in the local build. The delivery manifest omits source paths and grant references. Images use digest URLs with private browser caching for up to 24 hours. The browser re-fetches the manifest when opening the application. Stage a replacement manifest and rebuild when withdrawing permission. Clear browser cache when previously downloaded bytes must be removed immediately. The staging directory is ignored by Git.

## Original production assets

Four scenes in `frontend/src/assets` were created with the built-in ImageGen tool. The largest WebP is roughly 264 KB. The original emblem and local fonts carry over from the earlier console. These are the production prompts.

+- **chaldea-command.webp.** Original cinematic environment key art, wide landscape 3:2, matte painting for a sophisticated Japanese sci-fi game companion. Antarctic high-altitude research headquarters at blue hour observed from inside a curved dark glass command bridge. Center-right towering transparent celestial simulation sphere and very fine concentric radar marks, airy white-blue moonlight refracts through it; beyond glass, dramatic snowbound peaks and distant airborne ice dust. Dramatic elegant high-contrast matte painting, glacial cyan and midnight navy, few restrained amber lights. Dark and quiet left 40 percent specifically for editorial web text, focal area around 72 percent width. Deliberate premium layout, full-bleed, no people, no logos or real franchise artwork, no typography, no words, no labels.
- **morgan-court.webp.** Original cinematic 3:2 wide anime game environment key art, an austere abandoned throne hall on an island of black volcanic glass mirrored on shallow turquoise floodwater, a monumental sharp cyan slit of light behind an EMPTY minimal obsidian throne at 70% across. Slender fractured prisms and ordered stepped lines. Emerald-tinted cold light, dark Prussian blue, silver edges, volumetric mist, tiny strokes of frost. Calm left 40 percent mostly dark negative space suitable for text, contrast and sharp jewel-like accents on the right. Editorial high-end painted backgrounds, quiet and forbidding. No people or character silhouette, no weapons, no existing IP, no decorative UI, no text, no logos.
- **altria-dawn.webp.** Original cinematic 3:2 landscape matte-painted anime game environment key art. A luminous dawn running across a coastal meadow and a winding chalk path toward a distant standing-stone ring above luminous white sea. Focus around 69 percent width on a floating broken halo of golden light embraced by tiny pale-white magical motes. Paper-like fine-grained painterly textures and low mist, warm honey gold, ivory and muted forest green, deep soft forest shade on left 40 percent for white letter overlay. Windblown bright wildflowers and grasses along low foreground, earnest and open atmosphere, strong directional composition. Landscape only, no person, no preexisting character or art, no symbols from any franchise, no words, no UI, no logos.
- **oberon-night.webp.** Original cinematic 3:2 anime game environment key art. Dreamlike nocturnal forest of tall thorns framing a deeply indigo void, a broken antique pale silver lunar disc and two vast abstract translucent wing-shaped layers of dusk-blue fog at 72 percent width, silver dust, muted spectral violet veins, subtle white moths in the distance. The left 42 percent is deep and quiet ink-black woods, deliberately reserved for editorial white title overlay. Foreground thorn architecture and ring broken into shards creating asymmetric movement. High-end matte painting with dark luminous atmosphere, blue-violet and pale gray, sophisticated controlled contrast. This is entirely environmental abstract art, no human, no character silhouette or existing character art, no text, no UI, no logos.

## Continuation

Craft Essences, Quests, Farming, My Chaldea, Future observation and Intelligence keep their available workflows. Their dedicated scenes and additional routes remain pending the artwork milestone. Visual verification uses real NA catalog identities and original environments. Physical devices, Safari and production visual acceptance with licensed character files remain pending.

## Verification

Chrome captured and inspected the command home, the selector and all three lead scenes at 1440 × 960 and 390 × 844. Playwright also checked expansion of each Spirit Origin record, verified skills and Noble Phantasms, final ascension selection, the known costume counts and navigation before opening account setup. Its five viewport runs retained the existing roster, material planning, battle replay and persistence checks. The visual captures are under `frontend/.playwright-artifacts/cinematic/`. The test suite includes local artwork manifest approval, the digest and private cache policy, and removal of a withdrawn file at the local origin.
