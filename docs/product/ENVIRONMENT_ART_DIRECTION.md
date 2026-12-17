# Environmental art direction

CHALDE.AI layers character illustrations over original scenic artwork. Architecture, distance, and light establish the environment. Express the identity of a Craft Essence through the complete illustration, then introduce effects, lore, and the account record beneath it.

## Visual references and exploration

The Honkai Star Rail character page uses deep scenery and large illustrations. The exploration adopts that relationship between subject and environment with original layouts and artwork. [Honkai Star Rail characters](https://hsr.hoyoverse.com/en-us/character)

ArtStation's portfolio guidance prioritizes large, sharp images and lets artwork lead. The live portfolio surface returned HTTP 403 in the renderer. The published portfolio guidance remains accessible. [ArtStation portfolio guidance](https://magazine.artstation.com/2025/12/new-on-artstation-faster-portfolios-bigger-uploads-better-job-tools/)

Google Arts & Culture's gallery tours establish a place before presenting an object, then let visitors inspect the artwork at full detail. CHALDE.AI applies those ideas with a separate artwork viewer and readable artwork captions. [Virtual galleries](https://artsandculture.google.com/project/pocket-gallery?hl=en-GB) · [Art Camera and close viewing](https://artsandculture.google.com/story/5-ways-to-get-the-most-from-google-arts-amp-culture/ygWRyQcm_tUYuw?hl=en)

Five isolated browser explorations compared an observatory court, a garden crossing, a vault exhibition, a narrative library and a tidal exhibition with the live console. Each used existing local full-resolution artwork and was captured at 1440 × 960 and 390 × 844 before implementing the production change. The Servant direction retains soft edge integration from the previous hero and uses a stronger environment. The Craft Essence direction keeps the entire image, presents it before the data on small screens, and uses the available width on desktop. Comparisons are kept in the private `.chaldea/environment-review` folder.

## Asset inventory and boundaries

The installed Atlas NA 3f038c media index has 18,932 verified local records. Among them are 119 full-size Terminal maps (112 at 2048 × 2048 and seven at 4096 × 4096), 12 tiny Terminal images and 293 narrow banners, typically 456 × 134. The map and banner sources are the Atlas Terminal and Banner families. The installed image index contains no verified environment plates for battle, story, summon rooms or Chaldea interiors. The separate Asset Storage inventory lists 30,980 metadata entries. Its map and background references do not establish installed pixels or scene usage rights.

The commercial benchmarks were used for visual study only. Official illustrations retain the existing loopback paths and regional access checks. The Atlas maps remain in their existing context and are not new showcase assets. The new scenes are original environmental illustrations, generated with the built-in ImageGen tool without official artwork as a prompt input.

## Selection and rendering

- Servant scenes use available traits and attributes with a deterministic fallback. The world decision is editorial. It does not assert that a scene is a canonical location. The chosen ascension retains the existing resolution order of an approved figure, the matching Saint Graph, its portrait, and the archive fallback.
- Craft Essence exhibition families are scene, illuminated, panorama, intimate, celestial, narrative, dark, and natural. Semantic cues, category, image aspect, brightness and color contribute to selection. A seeded fallback distributes entries with little metadata. Each family controls stage geometry, artwork position, emphasis or lighting.
- The exhibition uses the existing full-art route and renders the native aspect ratio. The viewer supports fit, 1:1 size with scrolling, a separate original-file link, Escape, and restoring focus. Missing artwork remains explicitly labeled.
- Account attributes, duplicate-copy navigation, artwork provenance, catalog mechanics and regional permissions are independent of scene selection. The image references are bundled with the console. Only the selected scenic plate is requested by the active stage.
- The NA private exhibition adds approved Studio scenery for the selected catalog identity. Each family supplies a crop anchor and the title receives a localized contrast layer. The full original stays independent and the existing scene remains under the private image for fallback. Phones use the 1080 px variant and desktop layouts use the 1536 px variant. [Delivery and verification workflow](../development/private-exhibition.md)

## Verification

The production audit resolved a stage for 420 NA Servants and 475 JP Servants using their installed traits and attributes. It resolved an exhibition for all 2,143 installed NA Craft Essences using the metadata fallback, with runtime adaptation when an illustration is available. Captures cover 23 catalog dossiers and the home stage at desktop and mobile sizes. The browser checks verified complete Craft Essence proportions, actual-size preview, Escape and focus restoration, unchanged owned stats, and no sideways page overflow at those sizes.

## Original environments and generation prompts

The four new raster plates are in `frontend/src/assets/environments/`. Each is 1586 × 992 and distributed as WebP. The project also retains its five original background plates for the shared scene library.

### imperial-vault.webp

Original detailed cinematic environment plate for a dark fantasy illustration exhibition, wide landscape 16:10. Seen from a human-height observer across a vast late medieval observatory-palace, midnight indigo stone, soaring open marble arcade and gilt ribs, a distant inlaid bronze celestial mechanism visible through the tallest aperture, warm amber lamps low along the edges, two deeply layered foreground pillars at the extreme edges and a long polished midnight floor with subtle gold reflections. The center-right sightline behind an artwork is medium-dark global value and uncluttered; the skyline above and outer thirds offer complex architectural detail. Strong receding perspective, authentic shadow and patina, charcoal teal and antique gold. Painterly environmental concept art with clear shapes and fine materials, no characters, no lettering, no emblems, no image frames or rectangular panels, no symbols or existing game imagery.

### terraced-grove.webp

Original cinematic landscape painting for a fantasy website, wide landscape 16:10. A verdant terraced mythic mountain garden at early spring sunrise. Camera on a weathered sandstone bridge with a low mossy balustrade in the extreme foreground, pale magnolias and bronze lanterns to the edges, clear turquoise water below, carved limestone gate opening onto staggered green cliffs half lost in luminous distant mist. A long diagonal ridge creates real depth. Sunrise comes from left; crisp focal architecture on left and distant right; pale open air in the middle. Sophisticated hand painted concept illustration with fine stone and petal detail, mint and softly warmed ivory, no characters, no lettering, no frames, no existing properties.

### tidal-arcade.webp

Original cinematic illustrated scene wide landscape 16:10. Midnight ocean observatory and tidal ruin after a storm, viewer under a dark ancient arcade at the mouth of a sea cave. Wet rough masonry at extreme left and right, layered broken arches at different distances, distant crescent-tinted sea horizon, short waves crossing reflective coastal stone, blue-violet silver moonlight through a cloud break, muted copper at waterline. Side frames have deliberate fine roughness, the center at eye level is open water and darker middle values for the artwork. Painted environmental concept art, fine believable material and spatial depth, no characters, no boats required, no lettering or sigils, no recognizable game locations.

### amber-gallery.webp

Original detailed fine-art architectural interior for an immersive digital gallery, wide landscape 16:10. A warm memory archive inside an old temple library, soot-brown timber ribbed ceiling, softly lit carved amber shelves and pale parchment strips, warm autumn light crossing a waxed stone floor from high paper screens to the right, bronze lamps and dark carved balustrades in the foreground corners. Asymmetric sightline recedes towards a distant stair with fine architectural ornament; the middle-left remains gracefully dim with environmental detail in the outer thirds. Polished painterly environmental illustration, graphite shadows, warm brass and cedar. No people, no paintings, no markings, no text, no logos, and no reference to any existing game asset.
