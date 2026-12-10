# Indian-food recognition evaluation protocol

Task 2 design for AssistVision on `vision-assist-testing`, 2 December 2026. This is a proposed protocol. See the [Task 1 audit](siglip_audit.md) for the measured host baseline.

## Evaluation units and partitions

| Partition | Contents and access | Permitted use |
|---|---|---|
| **A — training and reference** | About 70% of eligible independent groups when constructing a new split. Keep the approved reference bank and prototype source images within A. | Reference embeddings, image-image search, class prototypes, linear probe training and any later fine-tuning. Training-only augmentations inherit their source group. |
| **B — validation** | About 15%, with the same canonical labels and independent sessions or source groups. Retain dedicated unknown examples for calibration. Subdivide for model selection and score calibration when sample size supports it. | Prompt and crop selection, classifier comparison, fusion weights, score calibration and review/rejection thresholds. |
| **C — independent test** | About 15% for a newly constructed split, plus an external held-out source if feasible. Record file hashes and seal a versioned test manifest with evaluation-only access. | Final comparison after decisions are frozen. A published source's official test split remains intact. A task-specific mapping can report unmapped labels and coverage without moving any official test images. |
| **D — wearable prototype test** | New independent ESP32-CAM meal sessions, covering Indian foods, mixed plates and capture conditions. Keep any hardware pilot sessions outside the locked test. | Measure real device performance, source shift, transfer failures, and nutrition/portion handoff. [Wearable collection plan](wearable_camera_data_collection_plan.md) |
| **E — unknown / non-food** | Separate validation and sealed test sets. Include foods absent from the active pilot taxonomy, excluded variants that resemble known foods, plate-only and non-food images. Keep closely related unknown food families or capture objects disjoint across validation and test when practical. | Fit rejection in E-validation and report false accepts on E-test. Score unknown foods, non-food objects and adverse-quality cases separately. |

70/15/15 refers to independently assigned groups, with label balance checked after grouping. Use stratified grouped assignment with a recorded seed. For a source with official train/test partitions, hold its test data intact and take a validation subset from the train side if appropriate. Check duplicates across official partitions and flag contaminated pairs. Exclude affected training copies to preserve the official test set, publish what was excluded, and report any supplementary clean-subset result separately. A class without sufficient independent validation and test groups can remain exploratory.

## Manifest and leakage checks

Use a versioned manifest with dataset ID and release, upstream sample ID, source URL or uploader/group ID if available, license status, relative image path, SHA-256, perceptual hash, original label, canonical key, mapping status, meal/session and physical serving IDs, camera/source type, image dimensions, split and annotation version. Use linked object rows for boxes or masks. Separate annotations and any consent records from model predictions. Keep identifying metadata out of shared outputs.

1. Check archive provenance, file type and decodability. Quarantine malformed images and separate any unverifiable labels or ambiguous mappings.
2. Build exact duplicate groups with SHA-256. Hash consistently decoded, orientation-normalized images to find re-encoded copies with identical pixels.
3. Use perceptual hashes to propose near duplicates across all sources, including upstream mirrors. Tune a provisional distance on a labeled sample of pair matches, review boundary cases, and consider crop-aware comparisons where resized crops evade a whole-frame hash. Do not interpret visually similar dishes as duplicate images without evidence.
4. Link related captures through meal ID, burst, common preparation, original source, watermark/stock series, and subject when applicable. Use the connected groups from exact, near-duplicate and provenance edges during splitting. Freeze each resolved connected group's split before feature generation.
5. Check that test files, duplicates, crops and derived vectors are absent from references and training. Keep the selected prompts, decision thresholds and calibration away from C/D/E-test. Record split and artifact hashes, random seed, excluded counts and leakage checks before running the final evaluation.

## Experiments and metrics

- Start with commit `4ef2ecf`, the Task 1 checkpoint revision and processor config, the complete 61-label runtime catalog, and the current center-frame/26-view policy. On the pilot dataset, count predictions of other supported catalog labels as errors. If a pilot-only candidate list is evaluated, declare it as a separate condition and use that same list across methods.
- Compare baseline, prompt ensemble, reference nearest neighbor, class prototypes, and frozen linear probe. Compare calibrated fusion only after scoring components separately. Use one image embedding per view across compatible scorers. Record checkpoint/catalog/prompt/bank version and whether scores are calibrated.
- **Single dish** — top-1/top-3 accuracy, macro F1, per-class counts, and confusion matrix. Report uncertainty intervals by independent meal or source group where feasible.
- **Multi-food** — meal-level precision, recall and F1 and per-dish performance. For labeled regions, use one-to-one matching and report AP or precision/recall at stated IoU thresholds. Report mask IoU for segmentation, and keep per-plate and per-region results distinct.
- **Unknown and confidence** — report unknown false acceptance, known-item rejection, per-category errors, and risk versus coverage. Use reliability curves or ECE and an appropriate scoring rule if presenting calibrated probabilities. Reveal in advance which errors require confirmation. Select thresholds from B and E-validation.
- **Mobile/laptop performance** — record cold/warm inference, p50/p95 where enough independent samples exist, device model, crop count, RAM, transfer and end-to-end latency. Measure upload/transfer, JPEG decode, encoder, scoring and UI time separately. Report the CPU numbers from Task 1 as a starting reference.

Public web images could have appeared in the original pretraining corpus, whose exact membership cannot be checked here. New ESP32-CAM captures give a better independently collected test for this application. The stored webcam frames from Task 1 have no independently verified annotation manifest and do not enter the locked evaluation by default.
