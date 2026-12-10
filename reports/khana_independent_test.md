# Khana independent test evaluation

2 December 2026 · AssistVision vision-assist-testing

Whole-image SigLIP scored **388/450 (86.22%)**, compared with **370/450 (82.22%)** for the 26-view recognizer (**+4.00 percentage points**).

| Metric | Original 26-view | Whole image |
|---|---:|---:|
| Top-1 accuracy | 82.22% | 86.22% |
| Raw top-3 accuracy | 90.89% | 94.00% |
| App shortlist top-3 accuracy | 85.11% | 86.22% |
| Macro precision | 98.17% | 96.42% |
| Macro recall | 82.22% | 86.22% |
| Macro F1 | 88.77% | 90.92% |
| Correct / incorrect | 370 / 80 | 388 / 62 |
| Mean inference | 7.734 s | 0.334 s |
| Median inference | 7.618 s | 0.329 s |
| P95 inference | 9.943 s | 0.455 s |
| Prediction coverage | 450/450 (100.00%) | 364/450 (80.89%) |
| Accepted-prediction accuracy | 82.22% | 93.68% |
| Confirmation required | 0 | 86 |

The reduction in incorrect predictions was **18** (22.50%). Median CPU inference was **23.18× faster**, a **95.69% latency reduction**. Mean inference was 23.13× faster (95.68% latency reduction).

## Per-class results

| Food | Original correct / 50 | Whole image correct / 50 | Change (pp) |
|---|---:|---:|---:|
| aloo gobi | 46/50 | 46/50 | +0 |
| chapati | 48/50 | 44/50 | -8 |
| dhokla | 41/50 | 40/50 | -2 |
| egg curry | 41/50 | 43/50 | +4 |
| idiyappam | 46/50 | 45/50 | -2 |
| idli | 24/50 | 39/50 | +30 |
| palak paneer | 47/50 | 48/50 | +2 |
| poha | 37/50 | 35/50 | -4 |
| uttapam | 40/50 | 48/50 | +16 |

## Protocol and limitations

The frozen configuration recorded both recognizers, the catalog, the runtime versions and model checkpoint hashes before opening the held-out manifest. Both ran offline using the original prompts and all 61 catalog labels. Each of the nine directly mapped classes contributed 50 paired images. Test hashes, normalized pixel hashes and duplicate-group IDs were disjoint from the directly mapped reference and validation records.

Raw top-3 uses the three highest catalog scores. App top-3 uses up to three candidates returned by the existing shortlist rules. All 450 predictions contribute to accuracy and the confusion matrices. Macro precision, recall and F1 give equal weight to the nine test classes. A prediction outside those nine counts as a miss for the true class.

The original recognizer accepts every prediction. The whole-image recognizer requests confirmation below a score of 0.10 or a lead of 0.05 over the runner-up. Both cutoffs were calibrated on validation and frozen for this test.

Timings measure warm single-image inference on the same CPU. Decode, disk I/O, model loading, initial text embedding setup and Flask are outside the timed calls. Order alternated across images. Both methods reused the original in-memory text embeddings. Each method encoded its image views independently.

This test measures nine archive-labeled dishes. Mixed meals, unknown foods, wearable capture, phone latency and the other 52 catalog labels as ground truth remain unmeasured.

All 65 existing regression checks and three focused recognition tests passed. Flask tests used temporary meal folders and databases.

[Original predictions](../data/khana_local/siglip_task5/A_predictions.csv) · [Whole-image predictions](../data/khana_local/siglip_task5/B_predictions.csv) · [Original confusion matrix](../data/khana_local/siglip_task5/A_confusion.csv) · [Whole-image confusion matrix](../data/khana_local/siglip_task5/B_confusion.csv) · [Metrics](../data/khana_local/siglip_task5/metrics.json) · [Frozen configuration](../data/khana_local/siglip_task5/frozen.json)

To resume an interrupted run, run the evaluator from the repository root. It skips saved image pairs.

```powershell
& .\.venv\Scripts\python.exe -B experiments\khana_final_test.py
```
