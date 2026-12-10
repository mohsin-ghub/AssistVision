# Khana recognition experiment

Whole-image SigLIP with the original catalog prompts correctly recognized **222/270** validation images. This adds 20 correct predictions over the original 26-view recognizer. The experimental entry point uses the existing text encoder cache and one image embedding per image.

| Method (61 candidates) | Top-1 % | Raw top-3 % | App top-3 % | Macro precision / recall / F1 % | Accepted / 270 | Review | Accepted accuracy % | CPU median / P95 s |
|---|---:|---:|---:|---|---:|---:|---:|---|
| A. Original | 74.81 | 89.26 | 80.37 | 96.54 / 74.81 / 82.79 | 270 | 0 | 74.81 | 10.918 / 14.200 |
| B. Enhanced text | 80.74 | 91.48 | 80.74 | 97.35 / 80.74 / 87.82 | 220 | 50 | 87.73 | 0.334 / 0.406 |
| C. Reference reranking with original text | 81.48 | 91.48 | 81.48 | 96.74 / 81.48 / 88.32 | 219 | 51 | 87.67 | 0.335 / 0.406 |
| D. Enhanced text and references | 80.37 | 91.48 | 80.37 | 96.84 / 80.37 / 87.41 | 220 | 50 | 87.73 | 0.335 / 0.406 |
| **E. Original text, whole image** | **82.22** | **92.96** | **82.22** | **97.76 / 82.22 / 89.07** | **219** | **51** | **88.58** | **0.334 / 0.406** |

Top-1 and both top-3 measures cover all 270 images before review. Raw top-3 uses the three highest scores. App top-3 uses the available shortlist entries after the original confidence and fallback rules. Macro metrics equally weight the nine ground-truth foods below. Each has support 30. Predictions of other catalog foods count as misses for the true class. The baseline predictions and macro metrics were reproduced across all 270 images.

| Food | Original correct / 30 | Selected correct / 30 |
|---|---:|---:|
| Aloo gobi | 23 | 20 |
| Chapati | 26 | 27 |
| Dhokla | 24 | 24 |
| Egg curry | 22 | 22 |
| Idiyappam | 28 | 27 |
| Idli | 10 | 23 |
| Palak paneer | 29 | 30 |
| Poha | 21 | 24 |
| Uttapam | 19 | 25 |

## What changed the result

Visual review covered two validation errors from each of four confusion pairs. Both idli plates had visible accompaniments. Across the eight idli → sambar errors, a crop gave sambar its highest score every time. In six cases the whole-image winner was already idli. Whole-image recognition reduced that confusion from eight images to one. Both poha examples showed a yellow grain-like dish. In the egg curry examples eggs were difficult to distinguish, and one uttapam example showed a folded, dosa-like preparation. These observations support visual ambiguity in some images. The available evidence cannot establish a labeling error.

Each of the 61 enhanced text vectors averages three normalized SigLIP prompt embeddings, including the original prompt and two descriptions of the dish, then normalizes the result. With the original 26 views, enhanced prompts alone scored **201/270** versus **202/270** originally. They helped idli but did not improve aggregate accuracy. Whole-image enhanced prompts reached **218/270**.

The reference bank contains 900 normalized 768-dimensional whole-image embeddings across the nine direct mappings. Medu vada, pongal, biryani and dal khichdi retain their documented subtype uncertainties. Reference files are addressed by canonical catalog key and image hash, with atomic writes, resume support, cached processor configuration and checkpoint provenance. Extraction used batches of eight on CPU. Reference paths were confined to the reference split, direct validation hashes, pixel hashes and group IDs were disjoint, and the prior preparation audit recorded zero cross-split duplicate matches. The held-out split stayed sealed.

The **restricted nine-label diagnostic** gave class-mean prototypes **254/270** and nearest neighbors **250/270**. In the full catalog, text supplies the positions available to supported and unsupported foods. Image evidence can reorder only the nine supported labels within their existing positions. Every unsupported score is preserved. With original whole-image text, prototypes scored **220/270** and nearest neighbors **213/270**. Prototype reranking therefore remains the preferred reference experiment. The selected method needs only the existing model and catalog for scoring.

Fusion standardizes text logits and image cosine similarities across the nine supported labels within each image. It combines the standardized evidence at validation-selected weights of 0.25, 0.5 or 0.75, then assigns the existing text score columns in that order. Five stratified validation folds selected crop, reference method, fusion weight and review thresholds using the other four folds within each experiment. The table pools out-of-fold predictions. Final settings were refit on all validation rows. Comparing the experiment families on these same rows makes these development results. Accuracy on the other 52 foods, unknown foods and wearable images remains unmeasured.

The uncertainty rule flags a low score or a small lead over the runner-up. Calibration maximized accepted accuracy subject to at least 80% calibration coverage. E achieved **81.11% out-of-fold coverage**. Its final thresholds are **0.10 score and 0.05 margin**. Applied back to their fitting set, they accepted 216/270, including 192 correct. The CLI returns the candidate together with its status, including `confirmation_required`.

## Running and verifying

From the repository root in PowerShell, run the experimental recognizer on a local image.

```powershell
& .\.venv\Scripts\python.exe -B experiments/khana_recognition.py "C:\path\to\food.jpg"
```

The original Flask entry point remains available. To reproduce the experiment, run `experiments/khana_features.py` followed by `experiments/khana_compare.py` with the same interpreter. All model operations run locally. The cached 26-view path reproduced the 270 saved app shortlists, raw top-three rankings and rounded top scores. The maximum absolute embedding difference in nine reference batch-versus-single checks was below 0.000001. Warm CPU latency uses the original recorded calls for A and individually timed image encoding plus measured scoring for B–E. It excludes setup, disk I/O, decoding and Flask. Laptop timings do not establish mobile latency.

The [local results](../data/khana_local/siglip_4b/) include A–E prediction CSVs, confusion matrices, per-class metrics, crop and fusion ablations, review decisions, the reference comparison, and final settings. All 65 existing checks and three focused recognition tests passed. The volume suite used the existing research environment with SciPy. The application tests used temporary meal folders and databases.
