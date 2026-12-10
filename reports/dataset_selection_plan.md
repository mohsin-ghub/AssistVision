# Indian-food dataset selection plan

Task 2 recommendation for AssistVision, 2 December 2026. This is an acquisition and evaluation plan. No image archive has been acquired.

## Recommended sources

| Role | Selection and condition |
|---|---|
| **Primary public classification candidate** | **Khana**, Omkar Prabhu’s 80-label Indian dish collection. It offers the strongest documented breadth: Figure 3 sums to 131,819 images, the paper specifies 500×500 images and 70/15/15 splits, and several South Indian staples directly overlap the catalog. The author permits noncommercial research/education and states the collection does not own image copyrights. Keep any approved use local. Verify the download, split manifests, upstream provenance, and permitted use of derived artifacts before acquisition or distribution. [Project](https://khana.omkarprabhu.in/) · [Author's archive landing page](https://drive.google.com/file/d/1fmGRWGqyvdCHjXq81noSAD9Lwnqb1HNZ/view) |
| **Complement for classification** | The Hugging Face distribution of Anshul Mehta’s **Massive Indian Food Dataset** is a compact secondary source for `dosa`, `dal`, `biryani` and `dhokla`. Verify its Google Images provenance and the plain-dosa mapping before reuse. The Hugging Face release reports 4,770 labeled rows. Preserve its 3,809/961 train/test partition and treat Kaggle and the Hugging Face mirror as one source. Report source-specific performance and deduplicate against Khana. [Original Kaggle listing](https://www.kaggle.com/datasets/anshulmehtakaggl/themassiveindianfooddataset) · [Hugging Face distribution](https://huggingface.co/datasets/bharat-raghunathan/indian-foods-dataset) |
| **Complement for boxes and masks** | **RASOI**, from the Food Computing Lab at Ashoka University, is the preferred thali challenge lead for localization. The creator specifies CC BY-NC-SA 4.0 and attribution. The Kaggle landing page is known, but the archive contents and access could not be verified publicly. **IIIT Hyderabad’s Indian Thali Dataset** is the mask alternative if data access and an explicit data license are verified. Keep both out of the single-dish classification split. [Ashoka dataset terms](https://fkg-india.github.io//library/datasets/) · [IIIT Hyderabad author repository](https://github.com/yasharora102/Indian_Thali_ICVGIP2025) |
| **Primary independent application test** | Newly collected, consented AssistVision photos from distinct meal sessions. Keep a separate XIAO test and unknown/non-food test. This supplies real observations for plain rice, plain dosa, sambar and difficult regional preparations, and covers the ESP32 capture conditions absent from the web collections. [Wearable data plan](wearable_camera_data_collection_plan.md) |

If public image rights or the release contents prevent use, independently collected photos become the primary source for the pilot. Website access alone does not establish a usable training or test license.

## Proposed 16-dish pilot

Keep existing canonical catalog names and group these into provisional priorities. The exact labels, catalog keys and source availability are listed in [food_catalog_mapping.csv](food_catalog_mapping.csv).

| Coverage | Proposed types |
|---|---|
| Direct Khana classes or confirmed spelling equivalents | Idli, idiyappam, uttapam, poha, chapati, dhokla, aloo gobi, palak paneer, egg curry. |
| Require subtype screening | Vada (use confirmed medu vada), savory pongal (exclude sweet pongal), biryani (record preparation, check ingredients and the generic nutrition mapping), and khichdi (review dal khichdi compatibility before using the generic row). |
| Fill with independently labeled photos | Plain dosa, plain rice, sambar. Confirm the Massive `dosa` class actually contains plain examples. IndianFood10 offers a promising plain rice label with unresolved release access and terms. |

Begin with fewer classes if the grouped data or license checks fail. Keep rava/neer/set/masala dosa, parotta, curd rice, lemon rice, tomato rice, rasam, sambar, dal, pulao and chutney distinct in the study annotations wherever relevant. Sambar is part of the pilot, while most other variants can be added after enough labeled examples are collected. Preserve known-but-outside-pilot foods as a separate unknown evaluation category when applicable. Keep composite thalis and dishes such as `rajma chawal` out of the single-food catalog mapping until their components are annotated.

## Image and compute budget

**Measured in Task 1.** The HP EliteBook 840 G6 has an Intel i7-8665U, four physical CPU cores, eight logical processors, 15.81 GiB physical RAM, and 174.63 GiB free disk at audit. PyTorch was CPU-only. The cached SigLIP v1 recognized one local frame using 26 views and 61 labels in 7.694–8.699 s for three warm runs, median 8.215 s. Peak process working set in that run was 1,355.62 MiB. [Task 1 benchmark](siglip_audit.md#baseline-measurements)

**Planning estimates.**

- Target **75–125 usable distinct images per class**, or **1,200–2,000** for 16 classes, across training, validation and test. These are post-screening goals. Thousands of published images do not establish how many legally usable, deduplicated or independently sourced images will remain. Confirm same-recipe and same-camera group counts before fixing partitions.
- At an assumed 50–250 kB per retained JPEG, the pilot is about **60–500 MB** before manifests, alternate crops and backups. JPEGs can be decoded in batches without writing resized copies. The Khana archive listing reports **6,904,199,066 bytes** (about 6.43 GiB). Reserve **15–20 GB** as an operational budget if both archive and extracted data must coexist. This budget includes working space and is not an extracted-size measurement. Recalculate from archive metadata before extraction.
- At 768 dimensions × 4 bytes per FP32 feature, **1,200–2,000** one-view embeddings occupy about **3.52–5.86 MiB** before indexes or metadata. Ten reference images for each of 16 classes would require about **0.47 MiB** for feature values. Normalized text/prototype vectors and a 16-class linear probe are small. Keep reference source JPEGs on the development machine and package only approved derived artifacts for mobile.
- Multiplying the observed 8.215 s by 1,200–2,000 gives **2.74–4.56 h** of recognition-only work if every image were scored with the unchanged 26-view routine at that rate. It is a workload illustration, with no extrapolated batching guarantee. For one-view embedding generation use `elapsed hours = images × views / measured images per second / 3600`. A future 50–100-image dry run should measure decode and encoding throughput at batch sizes 1, 2 and 4 or at sizes appropriate to available RAM. Record model load time, memory, view count and sustained throughput.
- Regularized logistic regression on the cached vectors is a small CPU task. Use an isolated training environment after approval and measure fit time. GPU access would improve the feasibility of continued transformer training. LoRA or partial fine-tuning will also need enough independently labeled images, model activation and optimizer memory, and a separate training budget. No training or feature extraction has been run for Task 2.

## First implementation task after approval

Create a reproducible, manifest-first acquisition and validation workflow using only approved releases. Verify terms and the actual archive contents, record checksums and revisions, inspect a small sample for label quality, and resolve the proposed canonical mappings. Freeze the grouped split and collect the consented device pilot. The first model experiment should measure the unmodified SigLIP baseline on the labeled data, then compare Indian-food prompts against it. [Evaluation protocol](evaluation_protocol.md)
