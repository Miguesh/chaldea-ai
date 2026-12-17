# Authorized scanner recording and annotation

See the [Servant capture, OCR and review guideline](vision-review-guideline.md) for the capture order, copy reconciliation steps and quality measures.

Use recordings made by the account owner or with explicit permission covering capture, labeling, evaluation and retention. Agree on who can access the clips and when they will be deleted. Disable notifications and remove private overlays. Store media and labels outside Git. Assign pseudonymous session, recording and account IDs.

## Local setup and mass-view recording

Put MOV or MP4 recordings anywhere below the project’s `cuenta_mia/` folder. File names and numbered parts are hints. English NA landscape views use recorded UI anchors and grid geometry. Start in **My Chaldea → Spirit Origin Scanner**. Use **Reference only** for navigation or calibration footage. The project’s supplied calibration filename is treated as reference-only by default. Use FFmpeg and ffprobe on PATH and install Tesseract with English language data. Windows also checks the standard Tesseract installation folder. `CHALDEA_TESSERACT` can point to another local executable.

| Clip | Capture and label |
| --- | --- |
| Servant grid by Level, HP and ATK | Preserve the actual sort indicator. Pause on a screen and keep overlapping complete rows as you scroll. Capture duplicates when possible. Label each visible value and cap separately. |
| Active Skills | Use the multi-Servant Skill grid. Label the three slots and any visible unavailable state. |
| NP and Append Skills | Use the combined view. Label the visible NP value and all five tokens in order. Preserve a hyphen as the raw token. Record a locked state only when independently supported. |
| Craft Essences | Use the roster grid and continue through overlapping rows. Label level, cap and the diamond row independently from the rarity stars. Independently verify Limit Break semantics before using marker counts as labels. |
| Class Score | Capture the tree and its visible state legend plus the effects panel when present. Label tree, node, state and bonuses separately. A cumulative effect screenshot can be reviewed without allocating individual node unlocks. |
| Mystic Codes | Show the Master Equipment details of each outfit. Verify availability separately from merely displaying a preview. Label item, level and cap when visible. |

Capture each region and language separately. Record device model, app version, pixel resolution, effective viewport bounds, orientation, and frame rate with each clip. Retain transition footage for future segmentation work and mark its start and end timestamps. Include both clean holds and cases with blur, motion or clipped edges. Keep an original copy when consent permits and record any crop or transform applied to a derivative.

## Servant field extraction

The scanner compares outlined shapes against synthetic digits, slashes, commas, and dashes in the high-resolution Servant crops. The level, HP, ATK, active Skill, NP and Append bands each constrain their own layouts. The HP and ATK readings are anchored to their visible labels so letters at the left edge do not become extra digits. The active and Append lines support single-digit levels and level 10. The scanner checks multiple frames per visible identity. It rejects weak shapes and retains disagreements when the available observations fail to support one reading. The recognition score measures optical fit and is not a calibrated probability. Rerun a scan against the existing recordings to rebuild an older cache. Source crops from earlier imports remain addressable through their original jobs.

**Review detected Servant attributes** shows field coverage for the owned roster, including saved values that differ from the new scan. Each proposed value has a source crop. A repeatedly displayed dash is reported as a visible marker and carries no inferred numeric level. A level or skill stays unrecorded where the evidence is ambiguous without manual review. Only **Confirm and import** writes the reviewed choices.

HP and ATK OCR outputs remain visible as raw observations. Only a crop-linked visual transcription can preselect an HP or ATK change. Stage a private JSON array whose entries contain `crop`, `catalog_id`, `field` (`hp` or `atk`) and the integer `value`. The local command verifies every crop against the named scan, the clear Servant identity and the correct screen. Use separate crop entries for visibly conflicting readings. An identity with conflicting verified readings for either stat requires copy review before either stat can join the batch.

```powershell
uv run --locked python scripts/stage_vision_stat_review.py PATH.json --account ACCOUNT_UUID --job JOB_UUID
```

Open **Review verified HP and ATK** for a signed preview of missing and differing values. An identical rerun reuses the latest matching transcriptions for the same account, catalog revision and set of analysis caches. Changes in that scope require their own review. The local staging file lives under the database's private `.vision/stat-reviews/` folder. Keep it and the referenced crops outside version control. Staging changes the scanner's review. Account attributes change only after the user confirms the preview.

Active Skill levels are recorded by visible slot, with previously stored Atlas variant keys recognized as aliases in the same pinned catalog. A raster reading of a slot does not establish completion of a Rank Up Quest or which skill variant is active. Append progress uses the pinned Append Skill reference.

Bulk identity selection leaves groups with separate copies for visual review. Establish a distinct anchor crop for each copy and link each confirmed value to that copy's exact crop. Stage a private JSON array with `catalog_id`, `anchor` and optional `fields` entries containing `crop`, `field` and integer `value`. Leave unreadable or ambiguously assigned fields blank. The same crop cannot belong to two reviewed copies. If a roster already contains an independently created copy of the same identity, match the copies individually.

```powershell
uv run --locked python scripts/stage_vision_copy_review.py PATH.json --account ACCOUNT_UUID --job JOB_UUID
```

Open **Review missing Servants** to see the separate copies and confirm the import. Private labels stay under `.vision/copy-reviews/` and can be reused on identical reruns for the same account and catalog revision.

The [official NA ninth anniversary notes](https://fate-go.us/9th_anniversary/campaign/) confirm the two additional Append Skills. The [Tesseract image quality guide](https://tesseract-ocr.github.io/tessdoc/ImproveQuality.html) describes the effect of segmentation and background noise on small text regions.

## Annotate and evaluate

Label time ranges in milliseconds and normalized field rectangles as x, y, width and height. Link each view to the same copy only when the capture sequence or independently reviewed evidence establishes the identity. Mark ambiguous, absent, transitioning or unreadable values separately. Use a second reviewer blinded to OCR outputs for held-out labels and keep the adjudicated ground truth with disagreement notes. Store OCR confidence and reviewer label confidence separately. Split by capture session and, when possible, device and owner. Report denominators, coverage, exact matches, error by confidence bin and unreviewed proposals before changing any threshold.

Run the standalone audit to analyze locally without referencing an account. Prepare the blind retained-crop worksheet, open the indicated crops locally and fill `session` with the capture session group. Enter the observed catalog ID and optional field, raw token and numeric value. Add a row for another field on the same crop, leaving value blank for a hyphen. For full-screen recall and owned-copy reconstruction evaluation, annotate independent frames and copy tracks outside this worksheet. The worksheet only samples retained detection crops, with at most one from each 1.5-second window.

```powershell
uv run --locked python scripts/audit_account_vision.py
uv run --locked python scripts/evaluate_vision_annotations.py prepare
uv run --locked python scripts/evaluate_vision_annotations.py score
```

The original CLI proof of concept still accepts the **video**, **level** and **crop** CSV columns for a level on an already selected copy.

```powershell
uv run --locked python -m chaldea_ai scan evaluate PATH.csv
```

## Privacy and retention

`cuenta_mia/`, the default `.chaldea/` directory and local SQLite databases are ignored by Git. Keep a custom database and its `.vision` sibling in a private directory. The web API serves only exact cropped evidence associated with the requested job and account. It cannot upload a video or accept a system path. Original videos are read-only inputs. Temporary decoded frames are removed after normal completion or cancellation. If a process is forcibly stopped, stale `decode-*` directories can remain inside the private workspace. Completed caches, job manifests and labels stay local until the owner removes them. Stop the server before selectively clearing the `.vision` workspace. Retain the crops referenced by reviewed evidence for any account whose provenance you need to reproduce. A roster backup preserves its evidence reference and does not embed video or images.
