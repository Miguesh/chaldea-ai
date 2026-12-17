# Servant capture, OCR and review guideline

Use this workflow for the English NA Servant roster. Keep original recordings and labels in private project storage. Take all views in the same session before changing levels, skills or copies. This makes cross-view comparisons interpretable.

## Capture the roster

Use the owned Servant inventory with filters cleared. Keep the game's headings and sort label visible so the scanner can identify each screen. Record in landscape at the device's original resolution. Let each page rest for about two seconds, scroll by two or three rows at a time and keep at least one complete row between views. Pause on the first and last full rows. Keep overlays clear of the text and class icon.

| Suggested filename | Screen | Capture and verify |
| --- | --- | --- |
| `00_calibration.mp4` | Inventory navigation | Show the viewport and the route to each recording view. Treat this clip as reference footage. |
| `01_servants_level.mp4` | Level sort | Capture current level and level cap, including level-1 copies at the end of the roster. |
| `02_servants_hp.mp4` | HP sort | Show the HP label and every digit on the owned card. Preserve the thousands separator. |
| `03_servants_atk.mp4` | ATK sort | Capture the displayed ATK on the owned card before equipment and team effects are shown. |
| `04_servants_skills.mp4` | Active Skills grid | Capture slots 1 through 3 in order. Give level 10 and short dash glyphs an extra pause if they are blurred. |
| `05_servants_np_append.mp4` | NP and Append Skills grid | Capture NP level and all five Append slots. Keep a dash distinct from a number and a blank. |

Use numbered parts when a recording would exceed the scanner's 240-second limit. Overlap the final row of one part and the first row of the next. Where copies share a name, show two copies together or open their individual cards during an extra confirmation clip. Capture the portrait or Ascension appearance, class, lock indicator, level and any other visible difference. Keep a copy of the equipped roster view separate if it displays different stat totals.

## Read and reconcile the evidence

1. Confirm the view from the recorded header and anchors. Use filenames as supporting context. Mark an unreadable header or a transition frame as unresolved.
2. Match the portrait and class against the pinned regional catalog. Keep variants with similar names distinct, such as Xu Fu (Alter Ego) and Xu Fu (Avenger). Record the catalog identity, visible card, source recording and timestamp.
3. Count simultaneously visible cards before comparing to the saved roster. Review all recognized identities that have zero owned copies, including those excluded from bulk selection as possible duplicates. Compare copies independently of identity counts.
4. Assign fields to a specific copy. Match across views with the same class, appearance and stable copy markers. Preserve both observations when two recordings disagree. An extra card visible in its own field of view is a useful review candidate even if the automatic simultaneous count did not reach it.
5. Crop the exact field at source resolution. Read HP and ATK with their labels and delimiters. Parse current level and cap separately, preserve each skill slot, and allow level 10. Preserve a visible dash as an observation. Use `unreadable` or `not shown` when appropriate.
6. Compare raw OCR with the original crop for each HP and ATK change. Agreement between frames can repeat the same recognition error. A catalog base value can flag a possible mismatch. Save the value seen on the owned card with its crop reference.
7. Review the import preview by action and by copy. Check the old value, the proposed value and its source for each correction. Stage verified evidence separately from the saved roster. After approval, compare the resulting owned IDs and field values with the preview.

See the [scanner collection and review commands](scanner-collection-guide.md) for staging stat and copy evidence.

## Improve the OCR and retention rules

Keep the identity audit independent from the digit reader. Retain the clearest crop for each visibly different copy and pass its field crops through OCR after matching the card. A limit shared by every copy of a catalog identity can spend the entire reading budget on the first copy. Test that a later copy and the end of a scroll remain represented in the evidence.

Compare any change to crop geometry, sampling interval, resize, contrast or digit parsing on the same held-out cases. Inspect HP and ATK as a full label and digit string when testing a new mask or template. Include abbreviated and false leading-digit readings in regression fixtures. Test blur and overlays as well as clean inputs, and keep conflicting values available for visual review.

## Measure quality before changing the reader

Build a validation set from original recordings, including frames the scanner skipped. Split by recording session so repeated crops of the same card cannot cross between calibration and evaluation. Include common and difficult cases such as white and yellow digits, comma-separated stats, motion blur, partially hidden text, level 10, dashes, similar portraits and separate copies. Have a second reader label the crop without seeing the OCR output when possible.

Record the received field, screen, timestamp, crop, expected text, numeric value where present, identity, visible copy and reason for any uncertainty. Group the OCR and roster results by screen and field. Include denominators for these measures:

- **Identity recall** counts recognized catalog identities out of the identities independently visible in the recordings.
- **Copy recall** counts correctly distinguished copies out of the copies supported by the evidence. Report simultaneous evidence separately from repeated appearances.
- **Field exact match** compares parsed numbers to the verified reading. Include a breakdown for HP, ATK, level, cap, NP and each skill slot.
- **Review coverage** shows how many expected fields have verified readings, how many display a marker and how many remain unresolved. Track proposed additions, changes and conflicts separately.

Run a fresh identity pass against the current roster when a user reports omissions. This script reads the original files at 200 ms intervals and writes candidate crops and an audit JSON. Keep the output under the private project directory.

```powershell
uv run --locked python scripts/audit_vision_roster.py --account ACCOUNT_UUID --output .chaldea/account-vision/verification/roster-audit
```

Review unfamiliar or extra-copy results in the crops before staging any change. Treat counts from sampled frames as evidence of what was found. A momentarily visible card may still fall between samples. For unresolved cards, request or capture the specific screen and copy rather than renaming or replacing the existing recordings.

## Craft Essence progression

1. Decode the original recording from beginning to end. During a scroll, compare adjacent frames and use an unobstructed card when possible. Store the recording digest, source timestamp and bounding box with each private crop.
2. Examine the illustration, rarity and card position before reading the level and to its right the explicitly displayed cap. Keep a full card crop for traceability. A larger strip can help read compressed digits, but the strip does not establish the card identity by itself.
3. Count the separate diamonds above the rarity stars. Gold and yellow-green indicate active diamonds. A fully visible row of four inactive diamonds is an observed zero. Mark cropped, obscured, nonsequential or absent diamonds as unknown. Keep experience cards without diamond rows unknown even when their level and cap are visible.
4. Compare confirmed values with the pinned `ascensionAdd.lvMax.ascension` table. A cap can reveal a discrepancy that requires another look, and cannot substitute for observing the diamonds. Level-indexed `atkGrowth` and `hpGrowth` can supply derived stats for supported cards only. Keep their provenance separate from video observations.
5. When several copies share an illustration, compare scroll continuity and the physical grid cells. For a frame-based review, transcribe all copies in one identified frame. For a timeline review, reconcile the positions against the existing copies before staging. Repeated sightings of a position count as one copy.
6. Keep the review JSON private. Stage it against the account and job that own the crops, then open the signed preview. Compare updates and additions separately and ask the Master to confirm. Compare the account export and the evidence after an authorized import.

```powershell
uv run --locked python scripts/stage_vision_essence_review.py PRIVATE_READINGS_JSON --account ACCOUNT_UUID --job JOB_UUID
```

The JSON is an array of `crop`, `catalog_id`, and `fields` records. Include only the transcribed `level`, `level_cap`, and `limit_break` values under `fields`. The preview calculates supported ATK and HP. The marker detector is an optical hint and does not substitute for visual review.

## Reviewed Craft Essence positions across a recording

Use `scripts/stage_vision_essence_timeline.py` for a completed NA scan when independent review has established that additional copies occupy distinct positions across the recording. Reconcile the positions with the saved copies before staging. Keep the reviewed manifest, original frame evidence, and backup under the private workspace.

The manifest contains the recording SHA-256, the existing copy counts for the included catalog IDs, and the reviewed copies. Each copy includes its catalog ID, one-based section, row and column, frame time in milliseconds, crop bounds as normalized x, y, width and height, level, level cap and PNG SHA-256. Name each crop file by its SHA-256. The identity uses the recording and grid position. The existing recovery screen shows the additions and requires the usual signed preview. Confirmed copies retain their evidence and can be reconciled without replaying the import.

```powershell
uv run --locked python scripts/stage_vision_essence_timeline.py PRIVATE_TIMELINE_JSON --crops PRIVATE_CROP_DIR --account ACCOUNT_UUID --job JOB_UUID
```
