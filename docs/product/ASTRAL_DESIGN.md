# Astral Fantasy Intelligence

## Composition

The baseline uses a large dashboard banner, uniform metric boxes, inline ownership forms and a continuous replay log. The redesign draws on an original midnight observatory to establish a visual identity for a player companion. Home leads with the active Master and a collection preview. The desktop rail carries five icons and a separate settings entry. The small-screen header and safe-area tab bar leave editorial space for each destination.

## Design tokens and components

Astral Void `#080B15` is the canvas, Deep Cosmos `#151D31` is the raised surface, Mana Blue `#89D9FF` identifies focus and charge, Mystic Violet `#B9A6F4` marks magical records, Saint Quartz `#DCC58E` identifies primary actions and rarity, and Celestial Ivory `#F0E9DC` is the reading color. Cormorant Garamond gives titles a bookplate silhouette. Manrope and tabular numerals keep operational text legible.

Use angular picture frames, fine rules, a filled gold primary action, quieter secondary actions, class-tinted heraldry and evidence tags with explicit labels. Collection cards open focused detail sheets with dedicated edit states. Desktop places formation beside scenario controls. Mobile groups replay by wave and keeps the result and limits before expandable evidence. Development presents the current trained copy next to its goal. Intelligence presents guided tools and evidence separately from inputs.

## Images and accessibility

The observatory and original geometric emblems are project assets. A display-only resolver can use an explicitly approved same-origin asset, with a local fallback for each supported kind. The Atlas game-data integration remains independent of artwork. Synthetic entries always use synthetic heraldry. The interface needs no third-party media requests.

Use native buttons, form labels, visible keyboard focus, semantic headings and modal dialogs with Escape and focus restoration. Preserve clear error, loading and empty states. Prefer 44 CSS-pixel touch targets and respect reduced motion. Test the actual application at 390 × 844, 430 × 932, 768 × 1024, 1440 × 960 and 1920 × 1080.

## Before and after

| Area | Baseline in 845855b | Astral console |
| --- | --- | --- |
| Home | Generic banner, metric boxes and catalog administration. | Original observatory composition, visible profile, collection preview and review journal. Settings owns catalog metadata. |
| Roster | Catalog search and copy editing occupied the collection screen. | Collection-first cards with sorting, list view and incremental rendering. Catalog search and per-copy detail open in separate sheets. |
| Operations | A continuous action list made each wave difficult to scan. | Ranked formation, enemy HP, wave buttons and charge transitions. Immediate model limits sit above expandable evidence. |
| Progress and AI | Upgrade form and account assessment card. | Current copy and skill evidence, target and material ledger, guided questions and evidence-linked actions. |

Visual test captures are generated under `frontend/.playwright-artifacts/astral/`. The suite uses real FastAPI and an isolated SQLite database. All screen content shown in screenshots uses the synthetic catalog and profiles. The viewport checks use Chromium. Full assistive technology testing, physical iPhone and Safari remain open. Long account names can shorten in the compact selector, while Home displays the complete name.

## Asset provenance

- `frontend/src/assets/astral-observatory.webp` is original environment art made with the built-in ImageGen tool and encoded locally as WebP. It depicts an imaginary observatory and contains no account data or game artwork.
- The wordmark, emblem, heraldry and navigation and action icons are original SVG paths and CSS. Their implementation lives in `frontend/src/ui.tsx`.
- Cormorant Garamond and Manrope are shipped locally using the pinned Fontsource packages. The font projects use the SIL Open Font License 1.1. The repository and the compiled site include both license notices under `frontend/public/licenses`. [Cormorant project](https://github.com/CatharsisFonts/Cormorant) · [Manrope project](https://github.com/googlefonts/manrope)
- The Atlas schema exposes `BasicServant.face`, `BasicEquip.face`, Servant and equipment `extraAssets`, and skill and item `icon` fields. The archive can retain source payloads with those fields where captured. The normalized catalog intentionally contains no media licenses, and class icons have no enabled source. The console does not use those image URLs or fetch or mirror game art. [Atlas OpenAPI schema](https://api.atlasacademy.io/openapi.json)
- To integrate authorized art, a caller can supply a typed `ApprovedArtwork` with credit and a local raster URL under `/assets/`. The resolver checks kind and origin and always prefers original synthetic heraldry for synthetic entries. An absent or failed image retains the fallback. Full-body art and icon feeds await an approved provider or local asset mapping.

The ImageGen prompt was:

> Use case: game-asset. Create one original wide 3:2 cinematic environment painting for an indie astral-fantasy tactical RPG companion. A midnight observatory suspended over a dark sea of violet clouds, ancient brass orrery and gossamer orbital rings framing a white luminous crescent and a tall faceted pale-violet crystalline spire. The dramatic focal point is placed at 75% across, with left third falling naturally into near-black navy negative space for UI overlay. Crisp engravings, atmospheric thin silver nebula, rich deep indigo blue, very restrained cyan and antique gold glints, refined concept art with visible painterly detail, strong focal depth, elegant ethereal game key visual. No text, letters, UI, logos, characters, existing game references or borders. Edge-to-edge painting.
