# Khana SigLIP validation baseline

2 December 2026 · AssistVision `vision-assist-testing`

The unchanged recognizer identified **202 of 270 images (74.81% top-1 accuracy)**. Macro F1 was **82.79%**. Median warm CPU inference took **10.92 s per image**.

## Evaluation

The balanced Khana validation set supplied 30 images for each of nine direct catalog mappings. Khana's `anda curry` mapped to `egg curry`. Each image was scored against all **61 catalog labels**, including labels outside the evaluation classes. The reference and held-out test splits were unused.

Four subtype mappings were excluded from ground truth, with 30 validation records each. Khana's medu vada covers a single subtype of catalog `vada`. The archived `pongal` label does not distinguish savory and sweet versions. `Biryani` has unverified ingredient variants. `Dal khichdi` is a specific rice-and-lentil preparation whose fit to the generic `khichdi` catalog row is unverified. All four catalog labels remained eligible predictions.

The [evaluator](../experiments/evaluate_khana_siglip.py) used the app's `food_id.identify` entry point with OpenCV BGR input, the original 26 views, prompts and confidence logic, and the cached `google/siglip-base-patch16-224` checkpoint at revision `7fd15f0689c79d79e38b1c2e2e2370a7bf2761ed`. The run resumed from 179 saved rows and appended 91. The original bytes were verified after resumption, and all 270 rows matched unique validation manifest hashes.

## Results

| Metric | Result |
|---|---:|
| App top-1 accuracy | 74.81% (202/270) |
| App top-3 accuracy | 80.37% (217/270) |
| Full-catalog raw-score top-3 accuracy | 89.26% (241/270) |
| Macro precision | 96.54% |
| Macro recall | 74.81% |
| Macro F1 | 82.79% |
| Incorrect catalog predictions | 68 |
| Incorrect predictions outside the nine evaluated classes | 60 |
| Unknown outputs | 0 |
| Mean / median / P95 warm inference | 11.17 s / 10.92 s / 14.20 s |

App top-3 counts a hit in the first three returned candidates. The app returned one candidate for 240 images and three for only four images. Raw top-3 ranks each of the 61 labels by its maximum score across the 26 views, before the shortlist logic. Macro metrics average the nine ground-truth classes. Outside-class predictions count as misses for the true class, which helps explain the gap between macro precision and recall. The app forces a fallback candidate, so zero unknowns provides no evidence about rejection of non-food or out-of-catalog images.

| Food | Correct / support | Top-1 accuracy | Precision | F1 |
|---|---:|---:|---:|---:|
| Aloo gobi | 23/30 | 76.67% | 95.83% | 85.19% |
| Chapati | 26/30 | 86.67% | 96.30% | 91.23% |
| Dhokla | 24/30 | 80.00% | 100.00% | 88.89% |
| Egg curry | 22/30 | 73.33% | 91.67% | 81.48% |
| Idiyappam | 28/30 | 93.33% | 96.55% | 94.92% |
| Idli | 10/30 | 33.33% | 100.00% | 50.00% |
| Palak paneer | 29/30 | 96.67% | 93.55% | 95.08% |
| Poha | 21/30 | 70.00% | 100.00% | 82.35% |
| Uttapam | 19/30 | 63.33% | 95.00% | 76.00% |

The largest confusions were **idli → sambar (8)**, **egg curry → rasam (6)**, **poha → lemon rice (5)** and **idli → coconut chutney (4)**. Uttapam errors were spread across multiple labels, including appam, dosa, sambar and coconut chutney (two each). The idli errors are consistent with an accompaniment receiving a higher crop score than the main dish. The other errors suggest one generic prompt per label may give SigLIP too little information to distinguish visually similar preparations. Khana uses archived dish labels. These results measure single-label recognition on those images, with mixed-plate and wearable-camera performance still unmeasured.

## Timing and next experiments

Timings cover the per-image recognition call, including view selection and scoring, on the Intel Core i7-8665U CPU with four PyTorch threads. Image decode, cold setup, Flask, nutrition and portion estimation are outside the timed call. The resumed process loaded the cached model in 14.76 s and built the existing in-memory text cache in 8.56 s. Later images reused that cache.

The batch check combined two images at a time for six validation images. All six retained the exact returned candidates and rounded scores, and the same raw top-three order. Score matrices were within tolerance but none was bit-for-bit equal (maximum absolute difference **1.34 × 10⁻⁶**). Observed time per image was **8.68 s batched** versus **13.22 s serial** on this small sample. The baseline used the original serial path throughout.

1. On validation, compare prompts with Indian food aliases, ingredients and appearance, starting with idli, uttapam, poha and egg curry.
2. Compare whole-image and crop combinations so a high-scoring accompaniment is less likely to displace the main dish. Track accuracy and P95 together.
3. Evaluate an unknown or review option on dedicated non-food and out-of-catalog examples. Keep the held-out test locked until the improved method and thresholds are fixed.

The food identification (5/5), plate and portion (8/8), and Flask application (29/29) regression checks passed. The Flask checks used temporary databases and meal folders. An independent check recalculated the metrics and confirmed that the recognizer, food catalog and live SQLite database hashes matched their pre-run values.

Local artifacts are in `data/khana_local/siglip_baseline_v1/`. [Predictions CSV](../data/khana_local/siglip_baseline_v1/predictions.csv) · [Metrics JSON](../data/khana_local/siglip_baseline_v1/metrics.json) · [Confusion matrix CSV](../data/khana_local/siglip_baseline_v1/confusion_matrix.csv) · [Confusion matrix PNG](../data/khana_local/siglip_baseline_v1/confusion_matrix.png) · [Run provenance](../data/khana_local/siglip_baseline_v1/provenance.json) · [Batch check](../data/khana_local/siglip_baseline_v1/batch_probe.json)
