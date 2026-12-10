# AssistVision SigLIP audit

**Date** 2 December 2026  
**Scope** Original AssistVision checkout, `vision-assist-testing` at `4ef2ecfaedec45ff9f500c30497d0ab9fc013204`. This audit covers the current desktop and ESP32 image path and the feasibility of improving Indian-food recognition with SigLIP.

## Findings

- Local inference with the cached SigLIP weights worked with network access blocked. The current 26-view recognition pass took a median **8.215 s** over three warm CPU runs on one stored frame. This was a latency test.
- The catalog has **61 unique food labels**. The checkout contains no independently labeled Indian-food test set or reference-image embedding bank. Baseline food-recognition accuracy cannot be measured from the available evidence.
- The current model always returns a fallback label for a nonempty catalog. The app can record that fallback automatically. The display multiplies the matching score by 100. No project-specific confidence calibration has been validated.
- The existing responsive browser interface uses a laptop host. Standalone phone inference, app-private phone storage and physical-button-to-auto-analysis integration are pending.

## Repository map

The tracked inventory contains 281 files at the audited commit. The following counts group generated research assets and repeated scene files. Ignored local runtime state is listed separately below.

| Tracked location | Files | Relevant contents |
|---|---:|---|
| Root | 9 | README, lab notes, study plan, ignore rules, three requirement files, and the Windows and Unix launchers. |
| [app](../app) | 15 | `app.py` implements Flask routes, ingestion, background analysis, nutrition, SQLite and reports. `templates/capture.html`, `capture_detail.html`, `_captures.html`, `_dashboard_data.html` and the other Jinja templates handle capture, progress, records and review. `static/care.css` has phone-width breakpoints. `test_app.py` exercises the routes and database with temporary fixtures. |
| [src](../src) | 18 | `food_id.py` loads the model and handles preprocessing and scoring. `plate_items.py` does plate rectification, food masking, clustering and leftovers estimation. `intake.py` computes meal intake and alerts. `glasses_client.py` and `rig_client.py` communicate with hardware. `calibrate.py` and `make_aruco.py` support calibration. `mono_depth.py`, `depth_metrics.py`, `volume.py` and `stats.py` support research, and seven `test_*.py` scripts cover these modules. |
| [data](../data) | 122 | `foods.csv`, the printed ArUco sheet, 34 synthetic turntable scene pairs of spec and ground-truth files, 24 wearable scene pairs of spec and ground-truth files, and four shell scripts. Each “pair” in this inventory is one spec plus its ground-truth JSON. |
| [experiments](../experiments) | 13 | `n5k_mono_benchmark.py` and `n5k_analyze.py` measure depth and volume. `synth/` generates Blender scenes, runs reconstruction/monocular analyses, and summarizes camera geometries and leftovers. `hw_analysis.py` processes scale/turntable measurements when available. |
| [hardware](../hardware) | 21 | XIAO camera glasses sketch and config, earlier ESP32-S3 rig sketch with stepper and HX711 drivers, and CAD/print/build guide material. |
| [paper](../paper) | 47 | LaTeX, bibliography, figures and sources, manuscript PDF, and a camera geometry study guide. The reported synthetic and Nutrition5k results concern geometry or intake. |
| [results](../results) | 36 | 18 Nutrition5k result files and 18 synthetic result files, including estimates and summaries. |

There are two local Python environments, `.venv` for the app and `venv` for geometry research on this machine. No native Android or iOS project, on-device export, packaged model, service worker, or mobile-local database was found in the tracked inventory. `app/care.db` and `data/meals/` are local runtime files. Flask defaults to loopback and serves browser camera code using `getUserMedia`, which requires a secure browser context for a phone accessing a LAN host. [MDN camera API](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia)

## Capture to nutrition

1. **Browser or device capture.** The Capture page takes a 13-frame browser JPEG burst at a nominal 350 ms gap, via canvas at quality 0.95. Multipart `POST /capture/upload` includes the `frames` files, `meal_id`, phase, label and frame size. In glasses mode, the browser calls `POST /capture/glasses/burst` with meal metadata. The host uses `POST /trigger`, polls `GET /status`, then reads `GET /frame?i=N` from the XIAO. The Flask device preview proxies `GET /capture`. The firmware can also capture from a physical button and keeps the newest JPEG burst in PSRAM. The CLI can wait for this press, but Flask does not watch for it or automatically enqueue CLI-indexed captures. The older turntable client can submit a scale-based meal through `POST /api/meals`. [Capture UI](../app/templates/capture.html#L188) · [Ingest routes](../app/app.py#L1269) · [Glasses client](../src/glasses_client.py#L43) · [Camera firmware](../hardware/firmware/assistvision_glasses/assistvision_glasses.ino#L227) · [Rig client](../src/rig_client.py#L123)
2. **Local storage and dispatch.** Uploads must include JPEG prefixes and a valid meal ID and phase. A cleared phase needs an existing served capture. The app saves `frame_NN.jpg` and `meta.json` under `data/meals/<meal_id>/<served|cleared>/`, then indexes that phase in SQLite. `ANALYSE=thread` uses daemon threads and per-meal locks, `sync` runs inline, and `off` disables dispatch. The browser polls `/api/captures`. Typical states are `identifying`, `identified`, then `done`, or `error`/`unavailable`. Leftovers use `analysing`. [Storage](../src/glasses_client.py#L67) · [Job dispatch](../app/app.py#L1031) · [Browser polling](../app/templates/capture.html#L141)
3. **Image and crop preprocessing.** `centre_frame` sorts JPEG names and decodes the middle file with OpenCV in BGR. A 13-frame burst uses `frame_06.jpg`. `food_id._image` converts BGR to RGB and converts grayscale to RGB where needed. The classifier builds 26 inputs from that frame, comprising the original, a 3×3 grid with half-width/height crops, and a 4×4 grid with one-third-width/height crops. These are overlapping rectangular windows driven by a fixed grid. The cached processor bicubically resizes each RGB input to 224×224, rescales by 1/255 and normalizes using mean and standard deviation 0.5 per channel. [App frame selection](../app/app.py#L794) · [Crop and conversion code](../src/food_id.py#L46)
4. **Text and image scoring.** The app loads all catalog names and formats one English prompt per name as `a photo of {}, a type of food.` The processor lowercases/tokenizes the text, pads to the model maximum of 64 tokens and truncates longer inputs. The Transformers model generates pooled 768-dimensional vectors for images and text. Both vector sets are L2-normalized. The matrix product gives cosine similarity. The application uses `logit = exp(logit_scale) × cosine + logit_bias` followed by a sigmoid independently for every image/label pair. The cached scalars are approximately 4.765 and −12.932 before exponentiating the scale. Per-class scores do not sum to one. Text features are cached by ordered label tuple for the life of the process. [Model and text cache](../src/food_id.py#L34) · [Scoring](../src/food_id.py#L82)
5. **Shortlisting and unknown handling.** Each label gets its best score over all views. The app includes labels at or above 0.85 and always includes a fallback. The fallback normally uses the full frame's top class. If that full-frame score is below 0.5 and the best score across views reaches 0.5, the fallback switches to the strongest class across the views. The app sorts by the best score, limits the returned set to six, preserves the fallback within that cap, and rounds to three decimals. A weak or out-of-catalog picture can still produce a label and a meal. The score remains a match value, and the current app does not retain its winning crop or runner-up score. [Selection](../src/food_id.py#L111) · [Result UI](../app/templates/capture.html#L86)
6. **Plate regions and multi-food labeling.** After shortlisting, the app separately rectifies the plate to a 300×300 view using both ArUco markers or an ellipse assuming a 25 cm round plate. The mat path validates homography fit and the outline path checks contour shape. OpenCV compares pixel Lab color and local texture with a presumed clean rim, morphologically cleans the mask, and clusters masked pixels using color and position. Cluster count equals shortlist length, with a special case for one class. The app crops up to 80×80 pixels around each centroid and reruns SigLIP against just the shortlisted names. Every region takes the highest-scoring given class. Multiple regions can resolve to one class, and a dish omitted by the first shortlist cannot return at this stage. [Plate processing](../src/plate_items.py#L30) · [Region labeling and serving](../app/app.py#L817)
7. **Portion and nutrition.** Flask groups visible area by canonical catalog name using case folding. A supported item gets `area_cm2 × g_per_cm2`. An item without assigned area or a coefficient uses the catalog's `serving_g`. Estimates round to the nearest 5 g with a 5 g floor. Nutrition scales the kcal, protein, carbohydrate and fat values per 100 g by the estimated weight. The manual single-item scale path can instead use entered weight directly. `analyses` stores foods and items as JSON plus nutrition totals and method. `meals` and `meal_items` store the linked entry and item rows. Served-only entries default to 100% eaten. A cleared photo estimates leftovers using matched areas and the 1.5 area exponent, then updates the existing entry. [Catalog and nutrition](../app/app.py#L87) · [Serve and leftovers](../app/app.py#L833) · [SQLite schema](../app/app.py#L54)

## Exact model and runtime

| Property | Verified value |
|---|---|
| Checkpoint | `google/siglip-base-patch16-224`, SigLIP v1 Base. Cached Hugging Face snapshot `7fd15f0689c79d79e38b1c2e2e2370a7bf2761ed`. The application passes the symbolic model name without a pinned revision. |
| Parameters | **203,155,970** total by enumerating the loaded tensors. Vision **92,884,224**, text **110,271,744**, plus two scalar parameters. The loaded float32 parameter tensors occupy 812,623,880 bytes. |
| File size | Cached `model.safetensors` is **812,672,320 bytes** (775.02 MiB). The snapshot also contains model/preprocessor configs and SentencePiece/tokenizer files. |
| Location | On this machine the Hugging Face cache is `C:/Users/admin/.cache/huggingface/hub/models--google--siglip-base-patch16-224/snapshots/7fd15f0689c79d79e38b1c2e2e2370a7bf2761ed/`. The app resolves it via the library cache. |
| Vision encoder | Transformers `SiglipModel.get_image_features` calls the vision transformer. For 224×224 input and 16×16 patches, the grid has 14×14 patch positions. Hidden size 768, 12 layers, 12 attention heads and MLP width 3,072. A learned attention pooling head produces a 768-D vector. |
| Text encoder | Transformers `SiglipModel.get_text_features` calls the text transformer with vocabulary 32,000, up to 64 tokens, hidden size 768, 12 layers and 12 heads. The installed implementation pools the last sequence position and projects to 768. `_pooled` handles library return variants in the application. |
| Loading | `AutoProcessor.from_pretrained` and `AutoModel.from_pretrained` in a lazy process singleton. `eval()` and `torch.no_grad()` are used for inference. The parameter device is CPU and dtype is float32. The cached model is pretrained on WebLi and listed as Apache-2.0. [Checkpoint card](https://huggingface.co/google/siglip-base-patch16-224) · [Original research](https://arxiv.org/abs/2303.15343) |
| Offline verification | A fresh Python child used `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1` plus a Python audit hook that blocked socket connect, host resolution and sendto events. The existing `_load` and `identify` calls completed on the cached snapshot. On a fresh machine the assets must first be available locally. The app does not itself force the offline flag or `local_files_only`. [Hugging Face offline instructions](https://huggingface.co/docs/transformers/installation#offline-mode) |

The installed Transformers source at `.venv/Lib/site-packages/transformers/models/siglip/modeling_siglip.py` was inspected for encoder pooling. This processor/model pair emitted BOS/EOS token ID warnings during load. The inference still completed. Treat the warnings as a compatibility item to investigate when pinning the baseline environment.

## Catalog and dataset audit

The CSV columns are `name,serving_g,g_per_cm2,kcal_100g,protein_100g,carbs_100g,fat_100g`. All 61 names are unique after case folding and removing punctuation and whitespace. Dragon fruit is the only current row without an area coefficient and intentionally uses a reference portion. The existing records link by display name. There is no explicit stable ID, alias or language mapping. Nutrients are approximate. Dragon fruit provenance is documented in the README. Other rows have no per-row source field or measured area-coefficient provenance in the checkout. [Catalog](../data/foods.csv) · [README](../README.md#L120)

The following is a descriptive grouping of all 61 supported names.

- **South Indian staples and sides (20)** — idli, dosa, sambar, upma, pongal, curd rice, rasam, idiyappam, vada, uttapam, coconut chutney, avial, thoran, lemon rice, pesarattu, appam, kootu, beans poriyal, cabbage poriyal, keerai.
- **Other Indian staples, foods used across regions, and related entries (22)** — chapati, dal, biryani, poha, paratha, khichdi, chole, palak paneer, aloo gobi, pulao, raita, kheer, puri, dhokla, samosa, rajma, chicken curry, fish curry, egg curry, mixed vegetable curry, pickle, papad.
- **Other and general entries (19)** — fried rice, omelette, porridge, rice, curd, milk, bread, banana, apple, dragon fruit, salad, soup, noodles, pasta, pizza, sandwich, ragi porridge, kurma, wheat upma. Several of these are common Indian preparations as well. These groups describe catalog coverage and do not measure regional accuracy.

Semantic overlap exists among plain rice, curd rice, lemon rice, fried rice, pulao and biryani, and between generic porridge and ragi porridge or upma and wheat upma. Labels such as `vada`, `dal`, `pickle` and `kurma` span multiple preparations. Aliases such as `idly`, `dosai`, `sambhar` and `pitaya` are absent. Examples of uncovered dishes include puttu, puran poli, thepla and misal pav. Decide from user needs and expected visual separability whether to add broad categories or specific dishes. Water, medicine, empty plates and unrelated foods are useful rejection examples.

| Dataset or artifact | Verified availability and fitness |
|---|---|
| Local meal captures | **195 JPEGs**, **15** metadata JSONs and **12** top-level meal folders. Read-only SQLite inspection found 12 served and 3 cleared webcam phases. These are repeated captures with app-generated outputs or optional user labels. No independent annotation manifest or documented consent/license was found for benchmark or redistribution. Used one frame for timing only. |
| Nutrition5k | The checkout has result CSVs/JSON/reports. `results/n5k/gt.csv` has 507 rows, with 503 `ok` and 4 `no_roi`. The raw RGB-D dataset and default `~/n5k` input folder are absent. The available results evaluate volume, depth and mass. The source dataset comes from California cafeterias, with dish and ingredient nutrition labels. The source documents a Creative Commons 4.0 release. [Nutrition5k upstream](https://github.com/google-research-datasets/Nutrition5k#license--contact) |
| Blender turntable and glasses scenes | 34 and 24 scenes respectively, each with spec and ground-truth JSON. Blender definitions contain controlled food shapes, plate/material and camera settings, with exact synthetic volume targets. No rendered image/depth sets are present in those folders. No separate dataset license was found in the checkout. |
| Small reported recognition trial | The README states 31/32 single dishes correct. The images, expected labels, split and raw predictions were unavailable here. The optional real-model test expects `~/fid_eval/idli.jpg` and that fixture is absent. No accuracy number can be reproduced from these materials. |
| Recognition artifacts | No Indian-food dataset manifest, labels-only evaluation script, local reference embeddings, text prompt bank on disk, model adapter or frozen-encoder classifier was found. The live process cache for text prompts is in memory. Synthetic item analysis evaluates leftover estimation, which is a different task. |

## Laptop and feasibility

| Verified resource | Finding |
|---|---|
| System | HP EliteBook 840 G6, Windows 11 Pro. Intel Core **i7-8665U**, 4 physical cores and 8 logical processors. |
| Graphics | Intel UHD Graphics 620 integrated graphics, driver 31.0.101.2135. WMI reports 1 GiB in its `AdapterRAM` field. As the device is integrated, this field does not establish dedicated VRAM or total usable shared GPU memory. No NVIDIA device or CUDA runtime was observed. |
| RAM and storage | 16,976,572,416 bytes physical RAM (15.81 GiB). 6.02 GiB available at the Windows inventory snapshot. C: had **174.63 GiB free** of approximately 298.79 GiB. |
| Inference environment | `.venv` Python 3.13.5, PyTorch 2.15.0+cpu, Transformers 5.24.1, Hugging Face Hub 2.5.0, safetensors 0.8.0, Pillow 13.0.0, NumPy 2.5.5, opencv-python-headless 5.1.0.95, Flask 3.1.3, SentencePiece 0.2.3, Protobuf 7.36.2. |
| Acceleration | Installed PyTorch reports AVX2, MKL and oneDNN/MKLDNN available, CUDA unavailable, and four intra-op and four inter-op threads. No DirectML package or GPU inference configuration is present. No iGPU execution was benchmarked. |
| Research and missing tools | `venv` has Python 3.13.5, SciPy 1.18.1, Open3D 0.20.0, NumPy 2.5.5 and opencv-contrib-python 5.1.0.95. `.venv` lacks SciPy, scikit-learn, ONNX, ONNX Runtime, LiteRT conversion tooling, PEFT and Accelerate. |

- **Reference embeddings and linear classifiers** are practical on this CPU with labeled photos. Extract features once in small batches and reuse them. A linear head consumes cached embeddings and can be trained on CPU once the approved training dependency and dataset exist.
- **LoRA and partial fine-tuning** are technically possible with a suitable training setup. This CPU-only system and available RAM make iterative transformer training a poor first use of the laptop. Backpropagation still needs activations and optimizer state. Partial unfreezing generally increases compute and memory. No training runtime was measured.
- **Quantization and export experiments** are feasible on laptop CPU given a compatible toolchain and representative calibration images. The observed vision parameter count implies roughly **354.33 MiB of float32 weights** before graph packaging. This is an estimate for the image encoder, not a mobile model size or RAM measurement. Validate operator support, preprocessing and device performance before choosing a mobile format.
- **SigLIP 2** classes are present in the installed Transformers source. A controlled evaluation on CPU is plausible when the candidate checkpoint is available. No SigLIP 2 snapshot was cached. No checkpoint was downloaded and no compatibility or performance result is claimed. [SigLIP 2 checkpoint](https://huggingface.co/google/siglip2-base-patch16-224)

## Baseline measurements

Used the existing `food_id._load` and `food_id.identify` from the audited checkout without changing their source. One stored 1280×720 webcam JPEG was decoded once outside the timed recognition function and reused for all runs. Each recognition pass used 26 views and 61 labels. PyTorch reported its existing four threads. This is single-process timing on the audit laptop. The OS file cache was not cleared.

| Measurement | Result |
|---|---:|
| Framework and app imports | 6.354 s |
| First process-level model/processor load from the existing cache | 5.781 s wall, 4.922 s process CPU |
| First recognition after load, including first prompt encoding | 11.654 s wall, 45.438 s process CPU |
| Warm recognition, cached text embeddings, three runs | 8.215 s, 7.694 s, 8.699 s wall |
| Warm median, observed range | **8.215 s**, 7.694–8.699 s |
| Memory from Windows process counters | 228.26 MiB working set after imports, 1,106.39 MiB after load, 1,355.62 MiB observed peak working set, about 1,420.09 MiB private bytes at the last warm sample |
| Text embedding output | `(61, 768)` |
| Recognition accuracy | **Unavailable.** No suitable independently labeled evaluation set was found. |

These timings exclude capture and upload, JPEG decode, Flask writes, the second per-region SigLIP pass, and OpenCV portion processing. The memory figures cover the process and libraries. No p95, device power, physical camera timing or clinical accuracy is inferred from this sample. CPU time sums work across threads.

### Automated test results

All eight existing script suites exited successfully. The app and mock hardware tests used isolated temporary directories and loopback fake servers. App tests intentionally emit a traceback for a forced analysis failure and still pass. Tests used `python -B` and left the live database and captures outside their fixture roots. The opt-in single-image SigLIP test was skipped because its labeled sample is absent. The real-model timing run above used the existing recognizer separately.

| Script | Result |
|---|---:|
| `src/test_food_id.py` | 5/5, mocked score behavior and image conversion |
| `src/test_plate_items.py` | 8/8 |
| `src/test_intake.py` | 6/6 |
| `src/test_glasses_client.py` | 5/5, simulated device |
| `src/test_rig_client.py` | 4 checks passed, simulated device and firmware contract |
| `src/test_geometry.py` | 2/2 |
| `src/test_volume.py` | 6/6 using `venv`, which has SciPy |
| `app/test_app.py` | 29/29 |

These **65 automated checks** measure implementation behavior. The tests that mock recognition scores do not measure model accuracy.

## Findings to address after approval

| Priority | Finding and implication |
|---|---|
| P0 | **Weak guesses become records.** A printed percentage is a sigmoid match score with no local calibration. The nonempty-catalog fallback and per-region argmax always name a food, and every shortlist entry receives a portion, even when no region supports it. Separate uncertain, unknown and confirmed outcomes before inserting meal items. |
| P1 | **The fixed middle frame and crop grid waste or lose visual evidence.** The model analyzes 26 views even when one good region is enough. The smallest crop grid reaches approximately 99% of width/height at its far edge. Repeated max aggregation can elevate incidental matches, and poor center-frame focus cannot be corrected by a clear frame elsewhere in the burst. |
| P1 | **The served image and geometry are repeated.** `identify_served` reads the JPEG, then `analyse_locked` and `reanalyse` read it again. The CSV is loaded twice on served analysis. `items_on_plate` rectifies the image and `item_regions` rectifies it again before inference. The region pass can thus spend work on foods that have no area coefficient. Subset prompts create additional text embeddings for each ordered shortlist and the process cache has no size limit. Profile stages before optimizing. |
| P1 | **Shortlist size masquerades as item count.** k-means uses exactly the number of shortlisted names, and fixed squares around centroids can include a neighbor or exclude a large elongated item. Multiple chunks can get the same class. Distinct servings of the same class are grouped. Missing classes and their quantity can be obscured by fallback servings. Keep localization and label assignment separately measurable. |
| P1 | **Version and failure visibility.** Unpinned Transformers/Torch versions and model revision make exact reproduction difficult. `available()` checks imports rather than assets and runtime health, and `analysis_tools` catches broad exceptions. A cache miss and missing dependency can present as different generic failures. Snapshot pinning and an offline startup check would improve diagnosability. |
| P1 | **Portion limits affect nutrition interpretation.** Printed calibration sheet IDs 0/1 do not use the plate mat's expected spacing; the new reprojection check rejects that layout. The fallback assumes a round 25 cm plate. Food area and CSV coefficients approximate edible grams. Portion research is separate and these quantities have no measured kitchen-scale validation in this audit. |
| P2 | **Operational boundaries.** The phone interface depends on a laptop today. Camera and Flask endpoints have no access controls in their current LAN mode. Upload validates JPEG prefix, with no explicit app-level count/size check. Host verifies JPEG prefixes without confirming returned frame burst IDs. File writes and database commits are separate, and daemon work is not durable across restart. Git ignores the local database and image folders, which must stay out of benchmark artifacts without annotation, consent and provenance. |

The [improvement plan](food_recognition_improvement_plan.md) evaluates the proposed techniques in order and defines how to preserve the current local capture, portion and nutrition interfaces.
