# Video scanner proof of concept

The implemented proof of concept samples a normalized crop from local MOV or MP4 using FFmpeg and reads digits using Tesseract. It binds the reading to an owned Servant selected by the user and saves typed observations for review. Agreement above the proposal threshold may suggest a level. A human review applies or corrects it. The evaluation command reports video coverage, exact matches, and accuracy among clips with a proposal. Independent identity and duplicate detection are future evaluation targets.

The initial user flow records one guided category at a time as MOV or MP4 on iOS or Android. Serve the core categories in this order of coverage. Servant level, NP level, ATK, HP, Active Skills, Append Skills, and Craft Essence level. Optional categories include Command Codes and the All Class Score Effects screen. A later classifier can route a continuous recording to multiple categories. An individual screenshot can add or update a single item, and a form can supply any missing field.

| Boundary | Input | Output |
| --- | --- | --- |
| Ingest and normalize | Session, category, user-supplied media | Metadata and normalized viewport frames with timestamps and crop transforms |
| Select and classify | Frames | Useful, classified frames with motion, blur, and quality observations |
| Detect and track | Candidate frames | Card regions, partial visibility, and temporal track IDs |
| Recognize | Tracks, frames, catalog candidates | OCR text, proposed identities, per-field confidence, and raw references |
| Aggregate and reconcile | Observations, other views, existing account | Proposed instance links, unresolved candidates, conflicts, and coverage |
| Review and commit | User decisions and validated proposals | Transactional, idempotent account updates |

Ingestion should detect the viewport and black borders, normalize screen coordinates, and select frames adaptively. Evaluate FFmpeg, OpenCV, OCR, template matching, and embeddings at the appropriate boundary. Track the same visible instance across frames and allow multiple tracks to map to the same catalog ID. Distinct ascension portraits can point to one definition. Preserve ambiguity between similar portraits and between duplicate copies. Reconciliation must treat missing observations as incomplete coverage and protect user-confirmed values.

## Evaluation

Use authorized or synthetic annotated videos spanning device resolutions, aspect ratios, blur, crops, scroll speeds, and duplicate copies. Split by recording and device to avoid shared-frame leakage. Measure catalog identification accuracy, field-level OCR exact match, duplicate-count accuracy per category, reconciliation accuracy over labeled links, false positives per scanned recording, coverage against annotated entries, and processing time per input minute with hardware reported. Publish denominators and confidence strata. Set acceptance targets after baselining with labeled recordings.

Keep raw observations separate from consolidated records. Record session ID, source time, confidence, and frame references. Permit deletion of raw media without invalidating confirmed account state, subject to a documented retention policy.

## Next-stage research protocol

1. Collect opt-in real clips across NA and JP with consent and retention terms. Record app version, mode, device, resolution, orientation and capture conditions. Exclude private overlays. Assign independent labels for viewport, catalog identity, persistent owned-copy track, level, NP, skills and Craft Essence where each is visible. Mark ambiguous and occluded instances explicitly.
2. Split by recording and capture session before tuning. Keep devices and users isolated between training and evaluation where sample size permits. Audit a subset of labels independently and record adjudication rules for duplicates.
3. Evaluate viewport detection, then frame deduplication using near-identical crops and temporal distance. Preserve the original coordinate transform and time. Check that deduplication retains enough independent evidence for each tracked card.
4. Evaluate Servant and Craft Essence identification separately from copy tracking. Use authorized assets or authorized labels. Compare predicted trajectories against annotated distinct owned instances, including repeated portraits.
5. Measure field-specific exact matches and abstention for level, NP, skills and Craft Essences. Treat unknown or unreadable values as separate labels. Report capture coverage as well as conditional accuracy.
6. Calibrate confidence on held-out clips using reliability bins and coverage-versus-error curves. Select a proposal threshold from observed false-update risk and user review capacity. Keep human review as the authority for confirmed values and preserve conflicts.
7. Report sample size, region/device strata, failures, speed and the interval estimation method. Publish synthetic regression results separately from authorized real-world results. Keep each scanner change gated by its measured improvement on the held-out corpus.
