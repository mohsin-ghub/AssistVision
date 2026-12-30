# VisionAssist: An Edge AI System for Meal Intake Monitoring in Geriatric Care

**AssistVision / VisionAssist · Engineering handover and evidence audit · 30 December 2026**

| Decision | Handover position |
|---|---|
| Release baseline | `main` includes the VGA implementation from `c05782d` through [PR #5](https://github.com/mohsin-ghub/AssistVision/pull/5) at `bc29b14`. |
| Last completed milestone | **Phase 3C Phase 1 complete**, including permanent VGA, cold power cycle and physical button upload. See [PROJECT_STATUS.md](PROJECT_STATUS.md) for the owner's verification. |
| Resume here | **Phase 2 — Plate Detection and Food Segmentation Improvement**. Start with the saved folded dosa images, offline. |
| Main risk | A correctly transferred photo can yield a wrong dish and a plausible but inaccurate serving. Read [the two investigations](#s18) before interpreting the dashboard. |
| Operating policy | Use the image and plate first, then a food-specific serving if unreliable or unavailable. Corrections stay optional. Preserve the existing differences in consumption accounting. |

**Reading the evidence.** Code and local files describe the audited snapshot. “Reported” refers to project records or the owner's update, “rechecked” to this audit, “inferred” to interpretation, and “planned” to unfinished work. Dates before the first local commit come from notebooks, reports and artifacts. Historical tests are separate from the reproduction in Section 17. Paths are relative to the repository unless specified. No private resident examples are needed.

## Contents

- [1. Project overview](#s1)
- [2. Complete development history](#s2)
- [3. Technology stack](#s3)
- [4. System architecture](#s4)
- [5. Directory structure and change map](#s5)
- [6. AI and machine learning](#s6)
- [7. Datasets and preparation](#s7)
- [8. Image preprocessing and computer vision](#s8)
- [9. Portion and weight estimation](#s9)
- [10. Nutrition calculation and accounting](#s10)
- [11. Flask backend and API](#s11)
- [12. Database and persistence](#s12)
- [13. Frontend and user workflow](#s13)
- [14. Hardware](#s14)
- [15. Embedded firmware](#s15)
- [16. Wi-Fi and discovery](#s16)
- [17. Testing and experiment history](#s17)
- [18. Real dosa investigation](#s18)
- [19. Most recent verified status](#s19)
- [20. Engineering problems and troubleshooting](#s20)
- [21. Installation and reproduction on Windows](#s21)
- [22. Git and version control status](#s22)
- [23. Feature status matrix](#s23)
- [24. Mandatory remaining tasks only](#s24)
- [25. Continuation guide](#s25)

[Appendices and final coverage review](#appendices)

<a id="s1"></a>
## 1. Project overview

### 1.1 The problem in plain language

A caregiver may know what was served without knowing how much was eaten. Remembering each portion, writing down leftovers and looking up nutrients becomes harder across many meals. Two similar dishes can also supply different amounts of energy and protein. The project aims to turn a deliberate photo into a useful, correctable meal record while reducing repetitive typing.

In the intended use, the wearer looks at the plate and presses a button. A small camera sends one picture over local Wi-Fi. A nearby laptop suggests a dish and quantity, displays estimated nutrition and retains the picture for review. The caregiver can correct the identity, enter additional foods or change quantities. A later picture is optional. A serving estimate alone cannot establish what somebody ate.

Spectacles are intended to keep the camera near the wearer's line of sight and leave hands available between captures. A press specifies the moment and limits incidental recording, traffic and unnecessary analysis. Those are design rationales, not measured usability benefits. The paper describes a carer wearing the camera. The current bench system does not identify a wearer or infer a resident from a face.

### 1.2 Engineering contract

| Requirement | Implementation or acceptance condition |
|---|---|
| Capture and transfer | One JPEG per debounced press, local authenticated upload, plus optional browser stills, webcam, file and historical burst input. Preserve the picture even when inference fails after receipt. |
| Identify food | Rank the local catalog on CPU, keep uncertain choices for review, allow correction and optional resident-specific references. |
| Estimate quantity | Prefer supported photo estimates, fall back automatically, show the basis and allow measured values. Avoid treating an average as ground truth. |
| Record intake | Support multiple foods and served, remaining and consumed quantities. Retain meal identity during corrections. Follow Section 10 for route-specific behavior. |
| Review history | Show date-based meals, goals, available nutrients, pending photos, reports and local alerts. |
| Operate offline | After setup, use local assets, local storage and a LAN or camera AP. No internet inference service. Laptop availability is still required for push delivery. |
| Reliability and responsiveness | Acknowledge storage before slow button analysis, recover interrupted work, prevent a second linked meal, keep the browser optional and bound network waits. No formal latency or uptime target recovered. |
| Privacy and reproducibility | Keep private files local, restrict access to trusted participants, retain experiment provenance and separate repeated shots from independent meals. No clinical validation or production access-control claim. |

### 1.3 Scope through time

The initial research asked how accurately images could recover metric food volume. A turntable and scale design led to head-sweep simulations, a burst client and per-dish before/after analysis. The present prototype combines a single ESP32-CAM still, a laptop vision-language model, classical image geometry, nutrition tables and Flask. The camera owns acquisition and transport. The laptop owns inference, corrections, storage and display. “Edge” here includes that local computer.

The target is a battery-powered spectacle-mounted version of this meal workflow, validated against independent weighed meals. USB capture works. Reliable real-world identity, segmentation and grams, wearable power, mounting and final wearable verification remain open. Medication monitoring is outside scope by owner decision. A dated removal commit was not recovered. Earlier phone, rig, XIAO, mandatory paired-scan and depth research ideas do not define the current acceptance criteria.

<a id="s2"></a>
## 2. Complete development history

### 2.1 Before the standalone repository

Read [NOTES.md](NOTES.md), [STUDY.md](STUDY.md), [README.md](README.md), [the paper source](paper/main.tex) and the dated status entries together. The study schedule is a learning plan. It cannot establish when a feature shipped. Task numbers restart across work streams.

| Period and evidence | Objective, implementation and change | Check, outcome and remaining boundary |
|---|---|---|
| 12 Aug 2026 · NOTES | Set up Python geometry, move working data to a larger drive and resolve Windows write access and Git ownership issues. Verify OpenCV 5 after an unexpected major upgrade using `src/test_geometry.py` and `make_aruco.py`. | Synthetic intrinsics recovered to 0.0001 px. Four markers detected. A nominal 50 mm print at 300 dpi renders 50.038 mm, corner centres span 49.953 mm. One-pixel convention explained the difference. Physical print scale still requires measurement. |
| Before snapshot, precise order unavailable · hardware and paper | Motorized ESP32-S3 rig design combined HX711 mass, indexed turns, JPEG scans, calibrated marker scale and reconstruction. `rig_client.py` and `experiments/hw_analysis.py` support bench characterization. | Firmware compilation and simulated client coverage are recorded. Rig measurements are absent. October price estimates are not purchase dates. |
| Research phase · E1–E4 | Compare single-view depth with multi-view reconstruction, exact synthetic meshes and RealSense depth. Add height-field integration, uncertainty analysis and view, texture, compression and scale ablations. | Dense textured scans worked much better than sparse geometry. Single-density conversion performed poorly. See Section 17. No production depth model resulted. |
| Research phase · E5–E7 | Estimate eaten volume by differencing scans, then simulate a shorter wearable sweep and test centre-frame per-item masks. Add CAD, burst firmware, client, caregiver flow and intake calculations. | Simulation showed viewpoint sensitivity. Drawn-plate tests exposed texture expansion, leading to erosion. A CAD assembly and render are design evidence only. |
| By 2 Dec · `reports/siglip_audit.md` | Desktop Flask/SQLite app, Jinja pages, webcam burst storage, catalog estimates, local SigLIP over 26 views, meal links and alerts existed. Local meal artifacts extend back to late November. | 65 automated checks reported. Cached CPU pass took 8.215 s median on a stored example. Existing 31/32 claim lacked independently reproducible labels. Exact first UI and AI implementation dates unavailable. |
| 2–3 Dec · dataset and model reports | Compare dataset candidates, prepare deduplicated Khana pilot, measure legacy baseline, evaluate prompts, crop selection, prototype and neighbor features and uncertainty rules. Freeze whole-image text scoring. | 202 to 222 correct on 270 validation images. Held-out 388/450. Selection and integration use different method letters. Only nine ground-truth categories. |
| 3 Dec · Task 6 integration | `src/food_recognition.py` and `app/app.py` replace routine 26-view inference with whole-image recognition and confirmation. Legacy rollback retained. | 69 checks, opt-in real fixture excluded. Three isolated offline uploads, warm 0.580–1.942 s. Device behavior still untested then. |
| 3 Dec status block · Tasks 7, 7B | Expand the original food table with optional INDB, custom records, missing values, source-aware manual editor and multiple foods per capture. Back up and migrate meal items. | 71 then 72 checks. Chrome correction replaced a wrong prediction with 125 g puttu and 60 g banana, 155.88 kcal reported, then edited banana to 50 g without a second meal. No reliable automatic decomposition. |
| Early Dec · Task 9 and automatic review entries | Add `portion_review.py`, `food_memory.py`, photo comparisons, drafts, empty flags and resident-scoped suggestions. Save first, analyze later, retain failures. | 76 and separately 73 checks in different reports. One rice image needed review, rice with sambar auto-logged. No precise chronology between these undated entries inferred. |
| 6–8 Dec · hardware notes and Task 4/5 | Adapt the prototype to AI Thinker and OV3660, copy CameraWebServer, keep Station, add optional AP, Flask proxy and browser preview. | 80 tests and mocked stream/still flows. First custom target build 1,135,991 flash bytes, 72,796 global bytes. Working board subsequently verified. |
| 9 Dec · Capture and Task 6 | Close stale MJPEG sockets on navigation and distinguish preview versus still timeouts. Move from serial button edges to task-driven single JPEG capture. | 86 checks, Node navigation simulation, mocked rollover and frame failures. Owner verified transitions, holds and three JPEGs. Concurrency endurance unestablished. |
| 9 Dec · Task 7 | Add raw Flask receiver, atomic publication, shared configuration and one POST from the frame buffer. Previously the button only captured locally. | 96 receiver-stage then 97 upload-stage checks. Loopback byte match, phone LAN access, manual submission and two owner-confirmed 201 responses. At this point no recognition queue. |

### 2.2 Standalone timeline and merged branches

| Date in 2026 | Commit or record | Development, evidence and residual issue |
|---|---|---|
| Dec 10 | `84922ba` | Initial standalone snapshot brings the earlier research, software and firmware together. README credits [upstream snapshot 94137ac](https://github.com/Blazikener/AssistVision/tree/94137ac30baf65afc8c4f11fb01d2195f8262795). Status cites earlier `vision-assist-testing` audit `4ef2ecf`. Neither is a local parent. |
| Dec 10 | `bb331bf` | Migration and webcam fix in Capture, Flask and recognition diagnostics. Chrome localhost produced two fresh 13-frame 1280×720 bursts. Two QVGA uploads, repeatable apple scores and 98 tests plus 16 subtests reported. LAN HTTP webcam restrictions remain. |
| Dec 10 | `c19bd94` | Task 8.2 adds `esp32_queue.py`, journal and SQLite claims after inbox save. 107 tests. Two 2,984/3,122-byte JPEGs queued separately. No worker yet. |
| Dec 10 | `f9a11a5` | Task 8.3 adds renewable worker, capture copy and review. 113 tests plus 16 subtests. Two low-score apple suggestions survived restart, two more 6,451/5,779-byte photos lacked quantities. |
| Dec 10 | `17f9963` | Task 8.4 adds standard serving recovery, estimate cards and editor changes. 117 tests plus 16 subtests. Two apples became 150 g and 78 kcal each without confirmed intake. |
| Dec 11 | `c7c8827` → `ae4dd44` | Automatic sole-resident assignment replaces fixed ID, optional weights and correction rules. 118 tests plus 16 subtests. Owner verified review, confirmation, browser-closed processing and restart. PR #1 merges `feature/automatic-food-recognition`. Multiple residents still require assignment. |
| Dec 11–12 | `5c38bb0` → `09ec2d8` | `feature/portable-networking` adds signed server discovery, configuration helper changes and dashboard/editor integration. 129 discovery-stage and 131 unified-dashboard checks reported. Chrome showed one card after confirmation. PR #2 merged Dec 12. |
| Dec 12 | `be24144` → `43b32a8` | `feature/wifi-provisioning` adds saved networks, observed camera IP, UI and protocol tests. Single-record then five-network stages record 131 then 134 tests. PR #3. |
| Dec 12 | `09526b8`, `4171f20` → `a32058b` | Parallel `feature/wifi-setup` includes AP fallback, provisioning and AP push. Merge resolution incorporates main, PR #4 lands combined implementation. 137 tests, 16 subtests and four host tests reported. Home and hotspot switching, AP preview and push verified. |
| Dec 21 | Local `captures/phase3b` and `phase3c` | Screen and cabbage controls test optical changes. Exclude moving-camera run. No supported physical dish conclusion. |
| Dec 25 | Dosa audit and controlled scene | Two portions expose identity and plate failures. Resolution alone does not solve either. Choose VGA as a practical working baseline. |
| Dec 25 tests, Dec 26 commit | `c05782d` | Change active sketch boot settings and status file only. VGA boot, HTTP and MJPEG artifacts retained. Later owner update confirms power cycle and single-button workflow. Exact update timestamp unavailable. |

<a id="s3"></a>
## 3. Technology stack

### 3.1 Runtime and tooling

Versions below are local metadata from `.venv`, SQLite and executable inspection unless labeled historical. The manifests are minimums or unpinned except Flask. Reasons below describe observable roles where selection rationale is absent.

The [December model audit](reports/siglip_audit.md) identifies an HP EliteBook 840 G6 running Windows 11 Pro with a Core i7-8665U, four physical cores, eight logical processors, integrated UHD 620 and 15.81 GiB physical RAM. This is the recorded development host, not a minimum specification. The depth experiments have separate hardware records.

| Layer | Technology and version | Use and boundary |
|---|---|---|
| Host | Windows, PowerShell, Python 3.13.5, venv, pip | Launch, tests, pathlib and filesystem storage, threads, locks, sockets, JSON, CSV, hashing, dates and UUIDs. Earlier geometry notes reference Python 3.12.10. |
| Web | Flask 3.1.3, Werkzeug 3.1.9, Jinja2 3.1.6 | Factory, request contexts, threaded local HTTP, form handling and server-rendered fragments. No application-wide login. |
| Storage | Python sqlite3, SQLite 3.49.1 | Single-file transactions, partial unique index, queue UPDATE RETURNING, backups. Filesystem and DB have different failure boundaries. |
| UI | HTML, CSS, browser JavaScript, Fetch, FormData, mediaDevices, Canvas, Blob, sessionStorage | Local forms, camera streams, JPEG encoding, automatic refresh and previews. Device permissions and secure contexts affect webcam. Node 24.13.1 runs UI simulation. |
| Vision | OpenCV `cv2` 5.1.0, NumPy 2.5.5, Pillow 13.0.0 | BGR arrays, ArUco, masks, geometry, RGB model inputs and JPEG validation. App manifests request headless OpenCV, installed provider differs. |
| Inference | PyTorch 2.15.0, Transformers 5.27.0, SigLIP Base v1 | CPU image and text feature extraction. Historical frozen run used Torch 2.15.0+cpu, Transformers 5.24.1, OpenCV 5.1.0 and four CPU threads. |
| Assets | huggingface-hub 2.6.0, safetensors 0.8.0, SentencePiece 0.2.3, protobuf 7.37.0 | Snapshot cache, weights, tokenizer assets and serialization support. Initial acquisition required. |
| Research | SciPy 1.18.1, Matplotlib 3.11.2, Open3D 0.20.0 | Optimization, assignment, statistics, plots, point clouds. `requirements.txt` comments record older versions. Keep research dependencies separate from the web stack. |
| Reconstruction and design | Blender Python, COLMAP, OpenMVS, CAD scripts, STL/STEP, Graphviz DOT, LaTeX/BibTeX and Bash | Render, reconstruct, analyze and publish simulations. External binaries, models, scenes and research environment are not bundled as a runnable lab. |
| Embedded | Arduino C/C++, Arduino IDE version unknown, reported CLI 1.6.0, ESP32 Arduino core 4.0.0 | AI Thinker build, esp_camera, esp_http_server/client, FreeRTOS tasks, WiFi, lwIP, Preferences/NVS, PSA HMAC and PSRAM. Separate earlier XIAO core 3.3.12 record. |
| Transport | Wi-Fi IPv4, UDP broadcast and unicast, HMAC-SHA256, HTTP, multipart MJPEG | Discover peers without fixed DHCP assignments. Plain local HTTP carries JPEGs. Discovery authentication does not encrypt traffic. |
| Verification and history | pytest 9.2.0, unittest, mocks, Node, assertion-based C++ tests, Git 2.47.0.1 and GitHub | Temporary storage and simulated devices isolate software checks. Remote tracking refs show the last known synchronization. |

<a id="s4"></a>
## 4. System architecture

### 4.1 Overall system

```mermaid
flowchart LR
 subgraph Camera["AI Thinker ESP32-CAM"]
   B[GPIO 13] --> T[FreeRTOS capture task]
   S[OV3660] --> J[JPEG frame buffers]
   J --> T
   J --> W[CameraWebServer]
 end
 subgraph Laptop["Laptop"]
   F[Flask] --> Q[Inbox and queue]
   Q --> A[Local worker]
   A --> M[SigLIP and OpenCV]
   F --> M
   M --> C[Catalog and portions]
   C --> D[(SQLite)]
   F <--> D
   F <--> P[Meal photos]
 end
 T -->|HTTP push| F
 F <-->|Still and stream| W
 U[Browser] <--> F
```

### 4.2 End-to-end workflow

```mermaid
flowchart TD
 A[Photograph served food] --> B{Button upload?}
 B -->|Yes| C[Save original and register job]
 C --> D{Sole resident assigned?}
 D -->|No| E[Hold job and show warning]
 D -->|Yes| F[Worker reads photo]
 B -->|No| G[Save browser burst or still]
 G --> H[Read middle frame]
 F --> I[Identify food]
 H --> I
 I -->|Uncertain or failed| R[Pending Review]
 I -->|Accepted| J[Estimate grams or use serving]
 J --> K{Button path?}
 K -->|Yes| L[Served estimate if complete]
 K -->|No| N[Record meal assuming full serving]
 L --> O[Confirm intake]
 R --> O
 O --> P[Linked meal and nutrients]
 N --> P
 P --> Q[Dashboard and records]
```

### 4.3 Hardware to software

```mermaid
sequenceDiagram
 participant U as Browser
 participant F as Flask
 participant E as ESP32
 participant D as Disk and SQLite
 E->>F: Signed UDP probe
 F-->>E: Signed listener address and port
 U->>F: GET /capture/esp32/discovery
 F-->>U: Fresh camera IP or null
 U->>F: POST /capture/esp32/stream
 F->>E: GET /stream on 81
 E-->>F: Multipart JPEG frames
 F-->>U: Relayed bytes
 U->>F: POST /capture/esp32/still
 F->>E: GET /capture on 80
 E-->>F: One JPEG
 F->>D: Save phase and capture
 F-->>U: 201 and frame links
```

### 4.4 Physical capture and upload

```mermaid
sequenceDiagram
 participant B as Button
 participant E as Camera task
 participant F as Receiver
 participant D as Inbox and DB
 participant W as Worker
 B->>E: Stable press notification
 E->>E: Acquire and validate JPEG
 E->>F: Discover then POST raw JPEG with bearer
 F->>F: Check peer, auth, type, limits and decode
 F->>D: Stage file, journal, rename, attempt registration
 F-->>E: 201 after durable file publication
 E->>E: Return frame buffer
 W->>D: Recover journals and claim assigned job
 W->>W: Recognize and estimate
 W->>D: Publish capture, result and job outcome
```

### 4.5 Food recognition

```mermaid
flowchart LR
 A[BGR frame] --> B[RGB 224 square]
 B --> C[Image vector]
 D[61 prompts] --> E[Cached text vectors]
 C --> F[Scaled similarity and sigmoid]
 E --> F
 F --> G[Rank and check margin]
 G --> H[Conditional mixed or focused checks]
 H --> I[Accept or suggest for review]
 C --> J[Optional resident memory]
 J --> K[Separate suggestion]
```

### 4.6 Portion estimation

```mermaid
flowchart TD
 A[Accepted names and photo] --> B{Overhead marker 3?}
 B -->|Yes| C[Calibrated footprints]
 B -->|No| D{Single apple with marker 2?}
 D -->|Yes| E[Silhouette volume times density]
 D -->|No| F[Mat homography or plate ellipse]
 F --> G[Mask and cluster]
 G --> H[Area times food coefficient]
 C --> H
 H --> I{Usable grams?}
 E --> I
 I -->|Yes| J[Round photo grams]
 I -->|No| K[Look up standard serving]
 K -->|Missing| L[Quantity review]
 K -->|Available| M[Served grams]
 J --> M
```

### 4.7 Nutrition calculation

```mermaid
flowchart TD
 A[Catalog ID] --> B[Reference nutrients and reference grams]
 B --> C[Scale by applicable grams]
 C --> D{Unconfirmed button estimate?}
 D -->|Yes| E[Display served nutrition only]
 D -->|No| F[Save meal items]
 E -->|Confirm or correct| F
 F --> G[Apply stored eaten share]
 G --> H[Aggregate by resident and date]
 H --> I[Goals and incomplete values]
```

### 4.8 Logical database relationships

```mermaid
erDiagram
 RESIDENTS ||--o{ CONTACTS : has
 RESIDENTS ||--o{ ALERTS : receives
 RESIDENTS ||--o{ MEALS : owns
 RESIDENTS o|--o{ CAPTURES : assigned
 RESIDENTS o|--o{ ESP32_UPLOAD_JOBS : assigned
 RESIDENTS ||--o{ FOOD_MEMORY : scopes
 MEALS ||--o{ MEAL_ITEMS : contains
 CAPTURE_GROUP ||--o{ CAPTURES : phases
 CAPTURE_GROUP ||--o| ANALYSES : result
 CAPTURE_GROUP ||--o| CAPTURE_REVIEWS : review
 CAPTURE_GROUP ||--o| FOOD_MEMORY : reference
 CAPTURE_GROUP ||--o| MEALS : records
 ESP32_UPLOAD_JOBS o|--|| CAPTURE_GROUP : reserves
 CUSTOM_FOODS o|--o{ MEAL_ITEMS : may_supply
```

`CAPTURE_GROUP` represents a shared text ID, not a stored table. Catalog links are encoded in strings. See [Section 12](#s12) for enforced constraints.

### 4.9 Automatic network discovery

```mermaid
flowchart TD
 A[Try saved Station networks] -->|Connected| B[Select Station interface]
 A -->|Unavailable| C[Start camera AP]
 C --> D[Select AP interface with client]
 B --> E[Broadcast AVQ1 on UDP 45831]
 D --> E
 E --> F[Check MAC, peer and fresh nonce]
 F --> G[Send AVR1 and remember camera for 90 s]
 G --> H[Validate response and reject ambiguity]
 H -->|One server| I[Use HTTP endpoint]
 H -->|Timeout or conflict| J[Back off and re-probe]
 J --> E
 C --> K[Optional Wi-Fi setup]
 K -->|Successful save| B
```

### 4.10 Pending Review and correction

```mermaid
flowchart LR
 A[Missing or incomplete meal] --> B{Usable served estimate?}
 B -->|Yes| C[Dashboard review entry]
 B -->|No| D[Pending Review]
 D --> E[Inspect photo and alternatives]
 E -->|Failed analysis| F[Retry if eligible]
 E --> G[Choose food or create custom entry]
 C --> G
 G --> H[Adjust rows and quantities]
 H -->|Draft| I[Retain served choices]
 H -->|Confirm| J[Create or update same meal]
 J --> K[Refresh totals and meal card]
 J -->|Single photo opt-in| L[Store memory reference]
```

<a id="s5"></a>
## 5. Directory structure and change map

### 5.1 Repository boundaries

```text
AssistVision/
  app/                       Flask factory, services, tests, local DB and backups
    static/ templates/       shared JS and CSS, HTML pages and fragments
  src/                       recognition, geometry, clients, intake and tests
  firmware/                  active sketch, setup tool, protocol guide and tests
    AssistVision_Firmware/   active Arduino sketch directory
    backup/                  ignored early camera and migration copies
    tests/fakes/             host Preferences substitute
  hardware/                  historical rig and glasses designs
    firmware/                assistvision_glasses and assistvision_rig
    glasses/                 cad/out, render, tutorial and parts notes
  data/                      foods.csv, aruco_sheet.png and optional INDB
    meals/                   private phase folders, incoming originals and journals
    khana_local/             private pilot, baseline, 4B and Task 5 artifacts
    synth/ synth_glasses/    specifications and ground truth
  experiments/               recognition, portion, rig and depth evaluations
    synth/                   rendering, reconstruction and analysis
  captures/                  ignored phase3b and phase3c scripts and evidence
  reports/                   decisions, protocols, comparisons and evaluation
  results/                   n5k and synth numeric evidence
  paper/                     main source, figures, diagrams, tables and references
  .venv/ .pytest_cache/      local generated dependencies and cache
```

Root launchers `run_app.bat` and `run_app.sh` bootstrap the app and open localhost, with different platform pip behavior. `requirements-app.txt` and `requirements-food.txt` are the runtime manifests. `requirements.txt` is the broader geometry stack. `.gitignore` marks local assets, though already tracked notes remain versioned. `test_upload.jpg` is a local image without a reliable evaluation label. The linked [file index](#files) covers individual sources including local-only scripts.

### 5.2 First places to change

| Goal | Read in order | Check |
|---|---|---|
| Plate localization and mask | [plate_items.py](src/plate_items.py) → [app.py](app/app.py) `photo_weights` and `served_weights` → marker modules | `src/test_plate_items.py`, `app/test_task9.py` and controlled crops |
| Label decisions | [food_recognition.py](src/food_recognition.py) → [food_id.py](src/food_id.py) → `recognize_foods` | `src/test_food_id.py`, evaluation CSVs and physical cases |
| Estimates and intake | `analyse_served`, `process_button_upload`, `manual_meal` → `portion_review.py`, `meal_catalog.py`, `src/intake.py` | Confirm both routes separately in temporary storage |
| Display and editing | `dashboard_data`, `capture_rows` → Jinja fragments → `manual_meal.js` | Reopen DB, verify one card, source, totals and review count |
| Network or transfer | `esp32_discovery.py`, `esp32_queue.py`, `capture.html` → firmware sketch and headers | Protocol, browser and receiver tests. Preserve VGA. |

<a id="s6"></a>
## 6. AI and machine learning

### 6.1 Model identity and execution

The default is a **pretrained, zero-shot image–text classifier with calibrated decision rules**. It compares a photograph with the descriptions of foods. Local resident memory can supplement that decision with a separate reference suggestion. No fine-tuning run, new trained head or mandatory Khana reference bank is evidenced. The depth networks in Section 17 estimate geometry. SigLIP 2, LoRA and linear classifiers were feasibility ideas in the audit and plans.

The [recognition plan](reports/food_recognition_improvement_plan.md) also proposed a Tip-Adapter-inspired vote, a frozen linear probe and calibrated fusion. The experiments implemented prompt ensembles, prototype and neighbor comparisons, score fusion trials and conditional review. No deployed Tip-Adapter, logistic probe, adapter checkpoint or independently benchmarked mobile inference runtime was found.

[food_id.py](src/food_id.py) names `google/siglip-base-patch16-224`. The cached revision is `7fd15f0689c79d79e38b1c2e2e2370a7bf2761ed`. Tensor shapes rechecked in `model.safetensors` sum to **203,155,970 parameters**. The older audit attributes 92,884,224 to vision, 110,271,744 to text and two to learned scale and bias. The 812,672,320-byte weight file is about 775 MiB on disk. Runtime memory also includes tensors, buffers and Python.

The vision transformer represents a 224×224 image as 14×14 patches of 16×16 pixels. The text transformer uses a 32,000-token vocabulary, up to 64 tokens and padded, truncated sequences. Base encoders use 768-dimensional hidden representations, 12 layers and 12 attention heads per the model audit. Each side returns a pooled feature. `_pooled` accepts tensor or pooled output and can take the first hidden token when pooling is absent. The model runs in evaluation mode with gradients disabled on the laptop. There is no explicit GPU transfer.

`_load` checks the local cache first under a lock. An OSError triggers a normal pretrained load which may access the network unless offline mode is enforced. `available` checks imports only. A separate lock protects normalized text vectors keyed by the ordered names tuple. Warm calls reuse them. A restart loses these in-memory objects, while downloaded files and opted-in SQLite vectors persist.

### 6.2 Actual scores

1. Format each name as `a photo of {}, a type of food.`, for example `a photo of dosa, a type of food.`. The normal 61 labels come from `foods.csv` in file order.
2. Normalize each image and text feature to length one. Their dot product is cosine similarity, so vector direction determines the match.
3. Compute `z = exp(logit_scale) × dot(image,text) + logit_bias` when the model exposes both scalars. Return `1 / (1 + exp(-z))` per candidate. These independent sigmoid scores need not sum to one. They do not express measured probabilities of correctness.
4. Rank descending with stable tie handling. Margin is the first score minus the second. For 0.38 and 0.35, the 0.03 lead sends the photo to review despite a relatively high winner. A high wrong match can still pass. Decisions precede display rounding to three decimals.

### 6.3 Current decision tree in `identify_whole`

| Condition | Action |
|---|---|
| No names | Raise an error. No invented unknown nutrient row. |
| Whole-image score below 0.10 **or** lead below 0.05 | Request review provisionally. Equality passes. |
| Review or score below 0.50, width ≥224, height ≥1.5×width and rice available | Compare whole and full-width crop from 26% to 83% height with additional `white rice with …` prompts for available dal, kootu, sambar, rasam, mixed vegetable curry, fish curry and chicken curry. |
| Combined prompt wins crop with score ≥0.70, same prompt full ≥0.60 and crop lead ≥0.08 | Return rice and that side as two names with null scores. Otherwise a stronger full combined score than the original winner forces review and suppresses focused rescue. |
| Still uncertain, no suspected mixture and shorter side ≥448 | Score nine half-width, half-height windows at 0, ¼ and ½ offsets along both axes. Take each label's maximum. A focused score ≥0.30 and lead ≥0.10 can resolve review only when the same label won the whole frame. Strong disagreement merges maxima to reorder suggestions and retains review. |
| Ordinary accepted prediction | Keep the winner and other candidates scoring ≥0.85, up to three. Review returns up to three ranked alternatives. The optional diagnostic log retains raw top five and margins by stage. |

**Top-1** is the highest-ranked candidate. **Raw top-3** means the true dish appears among the first three scores. The filtered application list may have just one entry. Alternatives are not three detected regions. A rejected photograph is “unknown” operationally. There is no dedicated open-set classifier.

`FOOD_RECOGNIZER=legacy` invokes `identify`. It scores one whole frame plus a 3×3 half-size grid and a 4×4 grid at fraction 0.33, step 0.22. It keeps maxima ≥0.85 and a fallback winner, switching fallback to the best crop when the whole score is below 0.5 and the best across views is at least 0.5. Up to six items survive. Flask sets review false for this recognizer. Its tendency to prioritize accompaniments was costly for idli. Modern conditional crops differ from both that baseline and the frozen whole-only experiment.

### 6.4 Personalization

On an explicit single-food photo confirmation, `food_memory.remember` normalizes a little-endian float32 vector, records a digest of decoded pixels and stores the model/revision/processor fingerprint from `embedding_key`. It rejects a conflicting re-use of the same photo or another same-food reference with matching hash or cosine ≥0.995. Default limit is five recent examples per resident and food. Changing the label, converting to multiple foods, removing a reference, undoing or deleting can invalidate memory.

`suggest` compares the incoming whole-frame vector only with allowed catalog IDs for the same resident and encoder. It keeps the best cosine per food, requires ≥0.88 and a lead ≥0.04 when a rival exists, and returns at most one. This is a suggestion for the editor, separate from automatic scoring. A failure to store memory can leave the meal successfully saved. The test in Section 17 measures suggestion coverage, not training improvement.

<a id="s7"></a>
## 7. Datasets and preparation

### 7.1 Khana

[Dataset selection](reports/dataset_selection_plan.md) favored Omkar Prabhu's [Khana 2025](https://khana.omkarprabhu.in/) for breadth. The local summary reports a 6,904,199,066-byte `dataset.tar.gz` with 131,819 image members in 80 folders. The archive itself was not revalidated. The retained pilot and manifests were available. [Comparison CSV](reports/dataset_comparison.csv) also reviews The Massive Indian Food Dataset, Enhanced Indian Food Classification, Indian Food Images Dataset, Indian Food Images, Food20 repack, RASOI, Indian Thali, Weight Estimation Dataset, IndianFood10/20, SOHL, Food-101 and FoodSeg103. No equivalent scored runs on those alternatives were located.

`experiments/prepare_khana.py` scans archive members, decodes images, accounts for EXIF orientation, converts to RGB, checks for very low variation and computes file and normalized pixel digests. It uses grayscale perceptual and difference hashes including horizontal mirrors, DCT and neighbor comparisons, plus sharpness for quality. The configured pHash, dHash and strong pHash distances are 6, 12 and 3. From 31,739 pilot candidates the recorded exclusions were 568 byte/pixel copies, 2,984 perceptual copies and 134 conflicting-label images, with zero corrupt pilot files. The original archive supplied no official splits.

| Mapping | Catalog keys | Reference / validation / test |
|---|---|---|
| Direct, used in strict results | idli, idiyappam, uttapam, poha, chapati, dhokla, aloo gobi, palak paneer, egg curry (anda curry) | 900 / 270 / 450 |
| Subtype review, excluded from strict results | vada (medu vada), pongal, biryani, khichdi (dal khichdi) | 400 / 120 / 200 |
| Missing from intended 16 | plain dosa, plain rice and sambar. Variants and mixed dishes were kept separate | 0 / 0 / 0 |

Seed `assistvision-khana-pilot-v1-20261202`. Each retained class has 100 references, 30 validation and 50 test images. Rechecked **2,340 JPEGs**, all matching manifest SHA-256, with 2,340 distinct file hashes, pixel hashes and group IDs. Source meal identity remains unavailable. The 1,300 references are not a supervised training split. The 900 direct references became normalized 768-value embeddings. The local 1,440 NPZ files include reference and validation variants, not another 1,440 photographs.

The near-duplicate test requires pHash distance ≤6 together with either pHash distance ≤3 or dHash distance ≤12. The summary reports no cross-split perceptual matches. The audit rechecked the digests and group IDs rather than rerunning the archive scan. The pilot contains 13 × 180 images, including the four uncertain subtype mappings. The 61-label catalog SHA-256 is `92fbf1721a8e60d120d10a805c7b2b686b7aa8a944a89c32c2f209f21823a605`, matching the frozen evaluation fingerprint.

### 7.2 Catalog and nutrition sources

| File | Verified content | Mapping |
|---|---|---|
| [data/foods.csv](data/foods.csv) | 61 distinct names, 61 positive serving weights and 60 area coefficients. Dragon fruit has no area coefficient. | `legacy:<casefolded name>`. All recognition labels, standard weights and nutrients are in [Appendix A](#labels). The legacy ID prefix is also used by the default recognizer. |
| `data/nutrition_database.csv` | 1,006 unique codes, 83 columns, 926 populated unit-serving energy fields. Local July 7 export of Anuvaad INDB 2024.11 according to status. | `indb:<food_code>`, display `food_name`, search `normalized_food_name` with underscores changed to spaces. Optional lookup and correction. |
| `custom_foods` | Zero custom records in the audited DB, feature available. | `custom:<id>`. Reference weight and optional macros, micronutrients and source. No automatic prompt creation. |

Combined 1,067 source rows before custom entries, 1,058 distinct case-insensitive display names. The nine overlapping names are appam, avial, chicken curry, dhokla, idli, pizza, poha, sambar and uttapam. The selected source matters. Sambar also accepts `samber` and `sambhar` in search. Searching puttu can locate rice puttu. A lookup result does not expand automatic recognition.

### 7.3 Other data and provenance

Nutrition5k is a public RGB/depth and weighed-dish research source credited in README. Local `results/n5k` contains derived ground truth, model tables and summaries, not the complete source image collection. Synthetic data supplies true mesh volumes with ceramic and steel plate variants. `data/synth` and `data/synth_glasses` retain per-scene `spec.json` and `gt.json`. Live meal folders and button inbox originals are private operational data. They are neither a labeled training set nor a statistically independent evaluation cohort. The December camera captures are controlled or exploratory evidence only.

<a id="s8"></a>
## 8. Image preprocessing and computer vision

### 8.1 Acquisition and recognition inputs

| Stage | Code and behavior | Consequence |
|---|---|---|
| Hardware push | `esp32_upload` verifies complete JPEG boundaries and Pillow decoding before publication. The worker reads dimensions with Pillow and decodes the original using `cv2.imread`. | Original compressed bytes are retained. Optical quality is not guaranteed by a successful decode. |
| Browser inputs | `capture.html` asks for up to an ideal 1920×1080 webcam stream, waits for advancing frames and uses Canvas JPEG quality 0.95. Default 13 frames with 350 ms gaps. Uploaded JPEGs are sent as `frames`. ESP32 still is one frame. | Browser quality 0.95, OpenCV JPEG quality and the ESP32 sensor setting 10 use different scales. |
| Selection | `centre_frame` sorts lowercase `.jpg` filenames and reads index `len(frames)//2`. A 13-frame sequence uses zero-based 6. | No sharpest-frame search or multi-frame fusion in ordinary recognition. |
| Conversion | `food_id._image` converts Pillow or grayscale to RGB, otherwise keeps three BGR channels, reverses and copies. | Passing an RGB NumPy array directly reverses its colors. The plate functions expect BGR. |
| Model processor | Cached preprocessor resizes to 224×224, resample 3 (bicubic), rescales by 1/255, then applies channel mean and SD of 0.5. | `(p/255 − 0.5)/0.5` maps 0 to −1 and 255 to +1. Rectangles become squares without a letterbox. Focus crops are made before this step. |
| Geometry | The separate portion path works from the decoded source frame. It creates a 300×300 view for mat/ellipse analysis. | Whole-image classification can succeed with no plate, and plate detection failure alone does not force identity review. |

### 8.2 Quality diagnostics

`captures/phase3b/benchmark.py::metrics` converts RGB to gray. Mean and standard deviation estimate brightness and contrast. The percentages at ≤10 and ≥245 approximate dark and bright clipping. `sharp320` is variance of the Laplacian after INTER_AREA resize to 320×240. A patterned tablecloth can raise it without improving food detail. The dosa `weights.py` also measures mean OpenCV HSV saturation. `leaf.csv` contains regional cabbage measurements.

These are experiment measurements. No production sharpness gate, explicit histogram equalization or live background suppression precedes normal SigLIP scoring. Bright white rims, shadows, reflections and printed patterns can affect scores and the geometry differently.

<a id="s9"></a>
## 9. Portion and weight estimation

### 9.1 Decision order

`app.py::served_weights` case-folds names, looks up catalog records and calls `photo_weights`. ValueError and OpenCV errors return no grouped estimate. Only finite positive grams survive filtering. The existing code checks geometry and numeric validity but lacks a general test of whether a plausible positive area gives a trustworthy mass.

| Kind | Meaning | Example |
|---|---|---|
| Measured | Food mass from an external scale with the plate accounted for | 45 g supplied for the controlled dosa |
| Image-estimated | A projection or silhouette converted by an assumed food model | 180 cm² × 0.25 g/cm² = 45 g, illustrative only |
| Standard serving | Fixed catalog average or supported serving inference when a photo cannot supply weight | Dosa 100 g, appam 80 g |
| Corrected | A person supplies or edits the quantity. It may be measured or a judgment. | Change 100 to 45 and confirm. This updates the meal, without changing the coefficient. |

### 9.2 Calibrated and markerless geometry

1. **Single overhead marker.** [marker_portion.py](src/marker_portion.py) expects only ID 3 in `DICT_4X4_50`, a 5 cm square. The shortest edge must be ≥30 px, longest/shortest ≤1.12 and maximum absolute adjacent unit-vector dot product ≤0.15. A perspective transform maps corners to a 5×5 cm square. At least 90% of border pixels must lie within 20 Lab units of median background. Threshold foreground at distance ≥25, blank the marker with 20% padding, then 3×3 elliptical opening and closing. RETR_CCOMP contours are transformed to cm, subtracting holes. Ignore regions under 2 cm². Reject clipped, marker-adjacent or very distant regions beyond six marker sides. Match footprint count and assigned names. A detected but invalid setup can end this attempt without trying an ellipse.
2. **Special apple case.** [apple_portion.py](src/apple_portion.py) uses only ID 2 and `5 / mean side pixels` cm per pixel. It thresholds Lab chroma distance ≥18, excludes a 15% marker border and applies 5×5 opening and closing. Require one complete nearby silhouette, width 3.5–12 cm, height 3–12 cm, aspect 0.60–1.35 and fill 0.62–0.88. For horizontal slice diameters `d` and vertical increment `h` in cm, mass is `0.808 × π/4 × Σ(d²) × h` grams. Rotational symmetry and density are assumptions.
3. **Mat.** [plate_items.py](src/plate_items.py) `top_down` requires 50 mm markers 0 and 1 with centres at ±170 mm horizontally. Fit a homography with eight corners. Reject maximum corner errors above 10% of each observed marker side. Warp the ±15 cm plane at 1,000 px/m with inverse mapping and linear interpolation. A planar mapping cannot recover food height.
4. **Ordinary plate.** `view` falls back on ValueError to `plate_view`. Convert to gray, Gaussian blur 5×5, Canny 50/150, dilate with a 3×3 kernel, then `RETR_EXTERNAL` and `CHAIN_APPROX_NONE`. Fit ellipses to contours of at least five points. Require ellipse area ≥8% of frame, minor/major ≥0.35, rotated bounds entirely inside the image, ≥85% of contour points within normalized radius 1±0.10 and contour area ≥85% of ellipse area. Choose the largest survivor. Rotate and independently scale its axes to radius 125 at (150,150) in a 300 px square. Raise `no plate found` if none survive.

**Scale caveat.** The markerless code effectively assumes a 250 mm plate. It does not measure diameter or read the controlled scene's 27 cm note. For a 27 cm plate, even an ideal normalized footprint would have an area factor of `(25/27)² ≈ 0.857` relative to true area under a flat circular model. This possible 14.3% underestimate did not cause the recorded fallback, since the fit itself failed.

### 9.3 Food masking and multiple foods

`food_mask` computes radial distance, converts BGR to OpenCV Lab and takes the median of the 110–125 mm ring. Inside 110 mm, keep pixels with Lab distance >12 **or** 7×7 local grayscale standard deviation > median rim standard deviation +6. Compute standard deviation as `sqrt(max(mean(g²)−mean(g)²,0))`. Open with 5×5 and erode with 7×7 to undo texture spread. Pale food can blend into ceramic. Floral rims can contaminate the reference. Occlusion, partial rims and textured cloth can defeat the outer fit before segmentation.

`items_on_plate` requires ≥50×K food pixels for K names. One item uses the entire mask. Otherwise cluster [L,a,b,0.5x,0.5y] using OpenCV k-means++, seed 0, five attempts, up to 50 iterations and epsilon 0.5. A 9×9 vote smooths labels. Report centroids and `area_cm² = pixels / 100` at the normalized 1 mm grid. `item_regions` takes up to 80×80 px per centre. `classify_regions` ranks only the nominated names and sums like-named cluster weights. The overhead route instead requires all names represented. Neither guarantees that every dish has been found. The manual editor supports explicit additional foods.

### 9.4 Conversion and fallback

Use `grams = area_cm² × g_per_cm2` when supported. For example 18,400 mask pixels yield 184 cm² and 46 g with the dosa coefficient. `nutrition` rounds image estimates with `max(5, floor(grams/5 + 0.5) × 5)`, here 45 g. Standard serving values bypass that rounding. A fold can halve visible area with the same mass. Stacking, density, height, water content and varied preparation break a constant mass-per-area assumption.

- Ordinary served analysis uses grouped photo grams or the food's `serving_g`. The button path rounds supported photo grams then `button_served_item` tries positive serving or estimated serving. If a legacy serving is missing, it can use one unique positive weight among exact case-folded INDB names or aliases. If none is available the item needs quantity review.
- `manual_meal.js::estimatePortion` requests a photo estimate for a single new legacy selection when the editor has the endpoint. Missing results or request failure fall back to typical serving. Other catalog sources and multi-row selections use available typical weights. Existing rows have safeguards against overwriting edits.
- Current priority matches the requested order in these paths. A failed fit can still give a useful default. A bad but accepted mask or wrong identity can return misleading grams. Reliability checks and measured validation are the gaps.

### 9.5 Leftovers and empty plates

`refresh_portion_review` stores waiting, empty, estimated or uncertain states. `review_pair` requires one valid footprint on both sides for overhead ID 3 and uses the area ratio directly. Otherwise try mat for both, or ellipse for both. Require before area ≥500 px, after ≥100 px, after ≤before and no more than 22% of rim pixels farther than 24 Lab units from each rim median. Report area and remaining percentages to one decimal.

For the mound model, `remaining % = 100 × (after area / before area)^1.5`. One quarter of the area implies 12.5% of the mass. A known 120 g serving gives 15 g left and 105 g eaten. The editor's optional image estimate requires one food, served weight and blank remaining and consumed fields. It rounds consumed to 0.001 g half-up, capped at served. Such arithmetic precision is not physical accuracy.

`items_eaten` also matches leftover pixels to the nearest served cluster below distance 60. `plate_eaten` supplies a whole-plate comparison. Legacy `analyse_leftovers` can use these paths. With `LEGACY_PORTION=False` the ordinary cleared dispatch refreshes review instead of silently replacing intake. Mark an empty served plate explicitly to block intake and remove an automatic camera meal. Undo a non-camera record first. Confirming no food remaining prevents a positive remaining entry until cleared. No after photo is required.

<a id="s10"></a>
## 10. Nutrition calculation and accounting

### 10.1 Nutrients and examples

`load_foods` reads `kcal_100g`, `protein_100g`, `carbs_100g` and `fat_100g`. INDB maps `energy_kcal`, `protein_g`, `carb_g` and `fat_g` respectively. Custom values refer to a user-specified positive serving. Energy is scaled from catalog kcal independently of the macros. `meal_catalog.portion` uses `reference nutrient × grams / reference_g` rounded to six decimal places. Direct camera `nutrition` rounds kcal to an integer and macros to one decimal.

| Verified example | Grams | kcal | Protein g | Carbs g | Fat g |
|---|---:|---:|---:|---:|---:|
| Dosa standard | 100 | 168 | 3.9 | 29 | 4 |
| Dosa corrected, consumed in full | 45 | 75.6 | 1.755 | 13.05 | 1.8 |
| Dosa served 45, remaining 10 | 35 | 58.8 | 1.365 | 10.15 | 1.4 |
| Appam standard, the wrong identity in several trials | 80 | 96 | 2 | 19.2 | 1.2 |
| Apple standard | 150 | 78 | 0.45 | 21 | 0.3 |

INDB separates per-100 g fields from `unit_serving_*` fields. When both energies are positive, estimated reference serving is `round(100 × unit_serving_energy_kcal / energy_kcal, 1)`. This ratio can produce extreme values. Historical reconciliation in status traces unusual totals to ASC247 and ASC248, with derived 353.5 and 697.8 g servings. Inspect the selected source before attributing a surprising total to duplicate insertion.

The 27 mapped micronutrient fields cover calcium, phosphorus, magnesium, sodium, potassium, iron, copper, selenium, chromium, manganese, molybdenum, zinc, vitamins A, E, D2, D3, K1, K2, folate, thiamine, riboflavin, niacin, pantothenic acid, B6, biotin, C and carotenoids. `micronutrient_totals` groups names case-insensitively and converts g, mg and µg through mg to the first item's unit. A missing entry or null value makes that total incomplete. Other export columns, including fibre and cholesterol, do not become automatic dashboard goals. Unknown values stay null. Unknown identity requires review.

### 10.2 Route-specific semantics to preserve

| Route | How intake enters totals |
|---|---|
| Ordinary confident served analysis, including `esp32-cam` browser still, upload, webcam and supported burst | `analyse_served` can call `record_meal` with zero left and 100% eaten. Each different capture ID can count separately. The UI's confirmed/recorded state is not proof that consumption was observed. |
| `esp32-button` raw POST | Worker can publish nutrition for an estimated serving with null eaten percentage. No automatic linked intake meal. Confirm in the editor to record it. |
| Uncertain or failed | Saved photo stays available for review. Identification alternatives alone create no nutrient transaction. |
| Manual confirmation | Explicit consumed value wins where consistent. Otherwise served minus remaining, or full served if remaining is blank. Direct consumed alone and zero are valid. Negative, nonfinite, excessive or inconsistent triples are rejected. Existing saved quantities can be retained. |
| Historical `/api/meals` | Accepts gram pairs or volume pairs. Volumes become shares of a nominal 100-unit serving. Never interpret those synthetic units as a measured weight. |

If served is missing, the editor reconstructs a meal-level serving from consumed plus any remaining grams. Meal-level uneaten is `max(0, sum(served) − sum(consumed))`, rounded to six decimals. Item-specific remaining can be unknown. For discarded food, supply actual consumption and avoid entering a contradictory triple. `meal_intake` treats ≤2 g served as empty in its scale-oriented calculation, flags left above served by >2 g and clamps left into bounds. The separate photo-volume helper uses 5 mL and a 10% tolerance.

### 10.3 Dashboard arithmetic

Camera items can store full-serving nutrient amounts with `eaten_pct`. Manual items store scaled consumed amounts at 100%. Daily macros use `Σ(item nutrient × eaten_pct/100)`, with incomplete items or missing values handled separately. `dashboard_data` excludes incomplete linked records from day meals, merges unconfirmed estimates as separate cards and uses only the day meals for nutrient totals. Its gram sum uses served weights. Its measured intake subset requires a non-camera source, positive leftovers or a cleared capture. Thus an automatically logged meal may affect nutrients without entering that measured subset. Historical summaries and Records use their own meal queries.

The editor updates the linked meal and replaces item rows as needed. New manual nutrient values use consumed grams and saved source metadata. Unchanged standalone entries can retain existing rows. `summary` gives a 14-day series by default, a weekly served/eaten ratio, daily average, trend and alert state. Report uses seven days. Default dashboard goals are 1,800 kcal, 50 g protein, 225 g carbohydrate and 60 g fat, with weight-based protein or explicit overrides. Prototype alert logic uses a low-meal default below 50% for three meals and a separate protein gap rule of 1 g/kg for three short days. These are configurable software assumptions, not clinical recommendations. Notification names in SQLite are a local log.

**Owner decision:** leave the existing full-consumption assumption where implemented. Keep tests out of production storage. A consumption-accounting redesign is intentionally deferred.

<a id="s11"></a>
## 11. Flask backend and API

### 11.1 Lifecycle and concurrency

[app/app.py](app/app.py) is the launcher and factory. `create_app` sets config, camera observation, locks, context-local SQLite access, Jinja filters and route functions. Explicit DB or meal-root factory parameters disable default worker startup unless requested. The CLI builds with the worker initially disabled, optionally seeds demo data, binds threaded Werkzeug first, then starts the worker unless analysis is off and enters the discovery responder context. Shutdown closes discovery and joins the worker. A factory import alone does not reproduce the CLI's UDP listener.

`ANALYSE=thread` dispatches ordinary captures to background threads with pending keys and per-capture locks. `sync` runs ordinary analysis inline and `off` suppresses automatic dispatch. A camera-save lock and phase checks limit duplicate bursts. Ordinary tasks lack the button queue's persistent leases. `save_analysis_error` retains review information. Manual or scale records and empty plates have safeguards against automatic reanalysis.

### 11.2 Upload contract and recovery

- Button POST requires a loopback or private LAN peer, configured shared value, `Authorization: Bearer <shared-value>` and raw `Content-Type: image/jpeg`. Reject nonlocal peers 403, disabled uploads 503, bad auth 401, wrong media 415, empty, incomplete or undecodable 400, over 4 MiB or 12,000,000 pixels 413. Failure to publish the image returns 500. Bearer comparison uses constant-time comparison.
- Write a temporary `.part` file in `MEALS_ROOT/.incoming/esp32`, create a sibling `esp32-pending` JSON journal and rename the staged file to a UTC timestamp plus UUID JPEG. Try registration with a short DB timeout. A 201 receipt contains `filename`, UTC `received_at` and `bytes`, optionally `warning`. A registration exception after file save can still return 201. Recovery revisits journals at DB access and worker claims.
- Registration assigns the sole resident or holds the job. `esp32_queue.assign` exists as a helper. No public assignment route was found. Adding a resident later should not be assumed to release existing waiting jobs. Use one intended profile before capture.
- A transactional claim selects queued or expired work while excluding an active job, with a 300 s lease and 30 s heartbeat. Worker polls after 0.5 s idle. At startup `reconcile_button_estimates` revisits eligible historical missing-quantity results without overriding meals or drafts. A valid claimant publishes capture and analysis with settlement. Reclaim uses the same capture ID. Separate uploads of identical bytes intentionally get separate IDs.
- Recognition failure can be retried for an assigned failed job. A completed no-match is a review case. Retry uses the saved photo. The camera never automatically resends a failed POST. Losing the HTTP response leaves delivery ambiguous.
- `LOG_FOOD_RECOGNITION=1` adds model, source, image dimensions, candidate count, stage top-five scores, margins and outcome. Network logs distinguish connect, header and body failures. Keep logs, exports, photos, local paths and DB backups private.

### 11.3 Request conventions

The [full endpoint table](#api) lists every decorated rule. UI actions use form fields unless specified. A burst target uses `meal_id` (1–64 ASCII letters, digits, hyphen or underscore), `phase` (served or cleared), optional `resident_id` and `label` truncated to 200 characters. A served button-format ID is reserved. Cleared images inherit the served identity and label, and storage rejects missing served or duplicate phases. Successful browser captures return 201 with `meta`, `frames` and `folder`. New manual photos instead accept up to eight JPEGs or PNGs of 8 MiB each, decode through OpenCV and convert PNG to JPEG. Ordinary multipart `frames` validation checks the JPEG prefix, unlike the strict button endpoint.

A synthetic JSON still request body could be `{"ip":"192.168.4.1","meal_id":"demo-01","phase":"served"}`. This request writes a capture. A read-only discovery response can be `{"fresh":false,"ip":null}`. The app has no general login. UI errors may return HTML, JSON, redirects or an empty body depending on handler. Unknown resources commonly return 404, input errors 400 and state conflicts 409. A valid device credential does not protect dashboard routes.

<a id="s12"></a>
## 12. Database and persistence

### 12.1 Actual SQLite schema

The live `app/care.db` was opened with SQLite URI `mode=ro&immutable=1` for schema and non-identifying checks. The pre-Task 7 and pre-Task 9 backups are historical copies. The ignored button verification `test.db` is separate. No application startup was used against production. Below is the live DDL, including named indexes. PK and UNIQUE declarations also generate SQLite internal indexes where applicable.

```sql
CREATE TABLE residents (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INTEGER, notes TEXT,
  low_pct REAL NOT NULL DEFAULT 50, streak INTEGER NOT NULL DEFAULT 3, weight_kg REAL, kcal_goal REAL, protein_goal REAL, carbs_goal REAL, fat_goal REAL);

CREATE TABLE contacts (id INTEGER PRIMARY KEY, resident_id INTEGER NOT NULL, name TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('family', 'doctor')), reach TEXT);

CREATE TABLE meals (id INTEGER PRIMARY KEY, resident_id INTEGER NOT NULL, served_at TEXT NOT NULL,
  label TEXT, served_g REAL NOT NULL, left_g REAL NOT NULL, source TEXT NOT NULL DEFAULT 'manual', capture_id TEXT);

CREATE TABLE alerts (id INTEGER PRIMARY KEY, resident_id INTEGER NOT NULL, created TEXT NOT NULL,
  message TEXT NOT NULL, notified TEXT NOT NULL);

CREATE TABLE captures (id INTEGER PRIMARY KEY, meal_id TEXT NOT NULL, phase TEXT NOT NULL,
  resident_id INTEGER, label TEXT, created TEXT NOT NULL, frames INTEGER NOT NULL, source TEXT NOT NULL,
  framesize TEXT, sensor TEXT, folder TEXT NOT NULL, UNIQUE (meal_id, phase));

CREATE TABLE analyses (meal_id TEXT PRIMARY KEY, updated TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('identifying', 'identified', 'analysing', 'done', 'error', 'unavailable')),
  foods TEXT, items TEXT, method TEXT, eaten_pct REAL, protein_g REAL, error TEXT,
  kcal REAL, carbs_g REAL, fat_g REAL, grams REAL, needs_confirmation INTEGER NOT NULL DEFAULT 0);

CREATE UNIQUE INDEX meals_capture ON meals(capture_id) WHERE capture_id IS NOT NULL;

CREATE TABLE meal_items (
  id INTEGER PRIMARY KEY, meal_id INTEGER NOT NULL, name TEXT NOT NULL,
  protein_g REAL, eaten_pct REAL NOT NULL, grams REAL, kcal REAL, carbs_g REAL,
  fat_g REAL, quantity TEXT, food_id TEXT, micronutrients TEXT, nutrition_source TEXT);

CREATE TABLE custom_foods (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
  serving_g REAL NOT NULL, kcal REAL, protein_g REAL, carbs_g REAL, fat_g REAL,
  micronutrients TEXT NOT NULL, nutrition_source TEXT);

CREATE TABLE capture_reviews (meal_id TEXT PRIMARY KEY, served_empty INTEGER NOT NULL DEFAULT 0,
  cleared_empty INTEGER NOT NULL DEFAULT 0, estimate TEXT, portions TEXT, suggestions TEXT, draft TEXT);

CREATE TABLE food_memory (
  capture_id TEXT PRIMARY KEY, resident_id INTEGER NOT NULL, food_id TEXT NOT NULL,
  food_name TEXT NOT NULL, embedding BLOB NOT NULL, image_sha256 TEXT NOT NULL,
  encoder TEXT NOT NULL, confirmed_at TEXT NOT NULL, source TEXT NOT NULL);

CREATE INDEX food_memory_resident ON food_memory (resident_id, encoder, food_id);

CREATE TABLE esp32_upload_jobs (
    upload_id TEXT PRIMARY KEY,
    capture_id TEXT NOT NULL UNIQUE,
    image_path TEXT NOT NULL UNIQUE,
    received_at TEXT NOT NULL,
    resident_id INTEGER,
    status TEXT NOT NULL CHECK (
        status IN ('awaiting_assignment', 'queued', 'processing', 'failed', 'done')
    ),
    error TEXT,
    claim_token TEXT,
    claim_until INTEGER
);

CREATE INDEX esp32_upload_jobs_ready
    ON esp32_upload_jobs (status, received_at, upload_id);
```

### 12.2 Identity and record flow

| Entity | Interpretation and lifecycle |
|---|---|
| `residents`, `contacts`, `alerts` | Profile, thresholds and goals, family/doctor contact details and local alert messages. Resident deletion removes related contacts, alerts, memory and meal data, detaches captures and clears job assignments. |
| `captures` | One phase row per text meal key, with source, timestamp, counts and disk folder. Its numeric ID is not the meal's numeric PK. A group can have served and cleared rows. |
| `analyses` | Same text group key. Foods and items are JSON text. Raw statuses have SQL checks. `identified` with method `served_estimate` becomes a displayed served estimate. With confirmation needed, method `unavailable` means quantity review, otherwise food confirmation. |
| `capture_reviews` | Empty flags and JSON estimate, portions, suggestions and draft. A manual linked meal can appear done even when older analysis is retained. |
| `meals` and `meal_items` | Optional `meals.capture_id` refers to the text group. `meal_items.meal_id` is the **integer** meal PK. The unique partial index prevents two meals for one non-null group. Standalone meals may have null capture ID. |
| `custom_foods` | Reference serving and nullable nutrients, unique normalized name. Catalog IDs in items can instead reference external CSVs. Nutrient snapshots preserve historical values. |
| `food_memory` | One reference per capture with resident, food, encoded vector, digest, encoder identity, source and time. Composite resident index supports retrieval. |
| `esp32_upload_jobs` | UUID upload identity, unique capture key and absolute inbox path, assignment, status, error and expiring claim information. Ready index supports ordered claims. |

No declared foreign-key constraints were found. Integrity relies on application checks, transactions and indexes. A synthetic group `demo-01` could have two photosets, one review, one analysis, one `meals` row numbered 42 and several item rows pointing to 42. The browser merges by group to avoid duplicate cards. There is no separate daily nutrition table. [Relationship diagram](#s4) shows the logical joins.

### 12.3 Migration, storage and recovery

First DB access uses a schema lock and `BEGIN IMMEDIATE`. Existing meals without both review and memory structures trigger a Task 9 backup. `migrate_meal_items` backs up a pre-Task 7 schema, rebuilds nullable protein and provenance columns and copies shared fields. Initialization creates missing structures, adds selected resident, meal and analysis columns, creates the capture index and runs historical nutrition backfill. Application teardown closes the connection.

Backfill selects older non-manual items with no kcal and no catalog ID. It retains known gram inputs and allocates a positive unassigned meal mass in proportion to standard servings where the source represents weight. Nominal glasses/photo shares use typical weights instead. Unknown names are not newly identified by migration. The routine fills legacy energy, carbohydrate, fat, weight and quantity fields. These reconstructed estimates differ from a manually sourced INDB nutrient snapshot.

`src/glasses_client.py::save_meal_phase` stores JPEGs and `meta.json` below `data/meals/<key>/<phase>/`. `sync_captures` indexes externally saved phases, removes rows whose metadata disappeared and skips unpublished button served folders. Ordinary reads can therefore trigger writes. Keep the DB, original inbox, journals and meal tree together when migrating private installations. Absolute stored paths may require reconciliation. Undo removes the meal, items, saved portions and memory while retaining photos. Delete also removes phase folders, analysis, review and associated button job where present. The inbox original is separate. No automatic retention policy was found.

<a id="s13"></a>
## 13. Frontend and user workflow

### 13.1 From startup to intake

1. **Home and profile.** `/` redirects to the first resident by ID. If none exists, `profile_id` creates a default “Me” profile. Edit it through **Profile & goals** before using the button. Adding another person via `/residents/new` makes automatic button assignment ambiguous. Enter name, optional age, weight and notes, goals and low-intake settings. Low percentage is clamped to 1–100 and streak to 1–10. Add or remove family and doctor contacts. Deleting a profile is destructive.
2. **Dashboard.** Select a date or use previous, next and Today. See macro goals, meals, pending count, assignment warnings, contacts and alerts. Five-second fragment refresh includes a pending-count header. Served estimates and recorded meals appear together newest first. **Review entry** becomes **Edit entry** after confirmation.
3. **Capture & analyse.** Choose computer camera, upload, ESP32-CAM Wi-Fi or the separate AssistVision burst protocol. Grant webcam permission on localhost or HTTPS. Choose the correct camera and connect. Automatic ESP32 discovery polls every five seconds. Manual mode accepts a private IPv4 address. Preview parses multipart Content-Length and JPEG boundaries, displays object URLs and cancels on disconnect or navigation. Reconnect to adopt a changed address. Still capture uses the connected camera. The physical button needs no browser interaction.
4. **Capture results.** The page shows saved captures, thumbnails and processing progress. Open detail for served and optional leftover images, food suggestions, error and eligible retry, empty flags, undo, delete or editing. A picture can be retained before recognition completes. A linked manual record takes precedence over a repeat analysis.
5. **Pending Review.** The count spans dates. Nonempty served groups without a complete linked meal or valid served estimate appear here. Review an unidentified photo, choose the actual food, add more rows if necessary or save for later. The suggestions represent alternatives unless the pipeline accepted multiple items. Waiting assignment is a separate queue warning.
6. **Manual entry and correction.** Choose a catalog result by partial name, check its source, add or remove rows, inspect macro and micronutrient previews, then save. One to 100 rows are supported. A new standalone meal accepts time, label and optional attachments. Capture edits preserve the original association. Only an opt-in single-food capture can be remembered. Remembered foods provides a link back to the photo and removal.
7. **Serving and intake.** Keep the suggested weight or correct it. Save a served draft without intake, or explicitly confirm consumption. Use either a served or consumed value if nothing valid is prefilled. Remaining and consumed are optional when served exists. Optional leftovers use the same group. Select the photo comparison only with one food and known served grams.
8. **Custom food.** Enter a unique name up to 160 characters, reference weight at least 0.001 g, optional macros, source up to 300 characters and uniquely named micronutrients up to 60 characters with g, mg or µg. Numeric validation caps at 1,000,000 and rejects nonfinite or negative values. Blank optional nutrients remain unknown.
9. **Records and weekly report.** Filter meal history by resident, source, query and date range. Meal pages hold 50 records. Summary tiles, alerts and photo lists have broader scopes. Records refreshes every five seconds. Meal CSV respects meal filters, capture CSV exports all indexed phases. Weekly intake is printable. Treat CSVs as sensitive.

### 13.2 Interaction boundaries

Recognition, estimation and refresh are automatic when enabled. Corrections and leftover pictures remain optional. Review is necessary to resolve an unidentified photo, and intake confirmation is necessary for a button estimate to become a meal. A normal browser still can already have recorded full intake. `home.html` is not the active root response. Demo loading and historical form routes exist independently of current dashboard navigation.

<a id="s14"></a>
## 14. Hardware

### 14.1 Components and evidence

| Component | Purpose and connection state | Evidence limit |
|---|---|---|
| AI Thinker ESP32-CAM | Active USB-powered camera and Wi-Fi board | Boot, HTTP, stream, PSRAM and physical press confirmed |
| OV3660 | Camera sensor on the board's camera connector | Sensor-specific settings in sketch and reported live behavior |
| ESP32-CAM-MB | USB programming and serial carrier for the bench prototype | Listed as required in [hardware notes](hardware/glasses/README.md). Upload and serial operation reported. No pin-by-pin continuity log. |
| CH340C | USB-to-serial interface identified in the owner brief | Independent chip marking, driver version and COM number unavailable |
| External normally open button | GPIO13 to GND. Idle high, press low | Physically verified. Intermittent loose jumpers reported. Secure during integration. |
| 3.7 V LiPo | Planned wearable power. Notes suggest flat 400–600 mAh | Exact cell, capacity, current capability and runtime unverified |
| Protected TP4056 module | Planned single-cell charging and protection | Installed board, protection variant and charge setting unverified |
| MT3608 | Planned boost stage for 5 V board supply | No verified load or startup measurements |
| Spectacle frame | Planned camera alignment, stable button access and power mounting | CAD is earlier XIAO design evidence. Current fit and wearability unverified. |

### 14.2 Existing connections and configured pin map

| Interface | Connection | Basis |
|---|---|---|
| Programming and current power | Laptop USB to programmer and seated ESP32-CAM | Bench workflow. No separate serial jumper configuration inferred. |
| Press | GPIO 13 to one button contact, other contact to board ground | Owner-verified. Internal pull-up. Leave microSD unused. |
| Camera D0–D7 | GPIO 5, 18, 19, 21, 36, 39, 34, 35 in order | AI Thinker definitions in `camera_pins.h`, onboard mapping |
| XCLK, PCLK, VSYNC, HREF | 0, 22, 25, 23 | Configured camera signals |
| SCCB data, clock | 26, 27 | Sensor configuration bus |
| Power-down, reset, flash LED | 32, −1 (no assigned reset pin), 4 | Internal configuration. Flash intensity defaults to zero. |

### 14.3 Planned power and mounting

The documented concept is a single cell with a protected charging module, protected output to a boost stage and a regulated supply to the camera. The hardware README describes B+/B−, OUT+/OUT− and a 5.0 V target. This is a design record, not verified wiring. The USB carrier is the present configuration. No simultaneous battery and programmer supply arrangement is established. Confirm the actual modules, polarity, cell limits, protection and stable loaded output with qualified supervision before fitting the wearable. No reliable final connector map, runtime or thermal evidence was found.

<a id="s15"></a>
## 15. Embedded firmware

### 15.1 Boot and camera settings

The active sketch is [AssistVision_Firmware.ino](firmware/AssistVision_Firmware/AssistVision_Firmware.ino). `board_config.h` deliberately retains an ESP32S3_EYE define for final vertical flip while the AI Thinker pin branch matches first. Select **AI Thinker ESP32-CAM**. The older glasses and rig sketches use different contracts.

| Setting | Permanent working value |
|---|---|
| Output | JPEG VGA 640×480, quality 10 |
| Brightness, saturation, contrast, sharpness | +1, 0, 0, +1 |
| Automatic exposure, gain, white balance | Enabled, enabled, enabled |
| XCLK and LED | 20 MHz, intensity 0 |
| Orientation | Vertical flip enabled |
| Memory | Confirmed PSRAM, two framebuffers, grab latest |

1. Start Serial at 115200, enable diagnostics, limit HTTP client tracing to warnings to avoid header disclosure and sample the button as boot baseline.
2. Configure LEDC channel and timer 0, pins and JPEG. Default fallback is one DRAM buffer with grab-when-empty. With PSRAM the driver is initialized at UXGA capacity for two buffers, then `set_framesize` requests VGA. Allocation capacity is different from delivered resolution.
3. On initialization error, log and return. Otherwise apply sensor settings, report success or advise checking `/status`, configure flash and subscribe to network changes. Camera values are reapplied from compiled code at boot. Changes via web controls should not be assumed persistent.
4. Start normal Station mode or the compile-time forced AP. Start HTTP services. Create button and network tasks. A failed camera or Wi-Fi initialization can prevent services starting. The sketch logs task creation failures. No explicit application brownout detector disable, custom voltage threshold, deep sleep policy or guaranteed automatic recovery from low supply was established. A reboot restarts setup.

The previous working QVGA produced 320×240 at saturation −2. VGA quadruples pixel count and allows the focused path to run. SVGA increased transfer size further. The owner chose VGA for detail and latency balance, without evidence that it improved dosa acceptance. The settings are verified working defaults. Do not run old QVGA restoration routines against the current device.

### 15.2 Runtime

`loop` checks the active-low button and waits for 50 ms of stable change via unsigned `millis` differences. Only a new press notifies the task. A held button does not repeatedly capture. Release enables the next press. `captureButtonJpegs` runs with a 4,096-byte stack at idle+5, matching HTTP priority. `ulTaskNotifyTake(pdFALSE, …)` consumes one notification at a time, waking after 250 ms for discovery maintenance. Notifications are volatile, not stored pictures.

`esp_camera_fb_get` obtains one exclusive buffer. Check format, pointer, dimensions, length >4 and JPEG start/end bytes. Return invalid frames promptly. A valid JPEG stays owned during discovery and upload and is returned afterward. `jpeg_upload::sendOnce` handles partial writes in up to 4,096-byte slices with readiness and interface checks. The HTTP client disables redirects, uses a 3,000 ms I/O budget and treats only 201 as success. HTTP 0 means no response. Serial reports capture and upload times separately. A successful capture log alone does not establish delivery.

CameraWebServer has its own HTTP tasks. Preview, button and still share the sensor. `maintainStationConnection` has a 6,144-byte stack at idle+1. Firmware contains no SigLIP runtime, meal database, persistent offline image spool or automatic replay of old presses. See [Section 21](#s21) for the build procedure.

<a id="s16"></a>
## 16. Wi-Fi and discovery

### 16.1 Evolution and recovery

Project records show an early working Station sketch and a Dec 8 compile-time offline AP option. A claim that AP necessarily preceded all Station work is unsupported. The initial push implementation used fixed server configuration. Signed discovery removed manual laptop IP maintenance. Persistent single-network storage, multi-network migration, bidirectional discovery and AP provisioning followed.

- Normal `USE_ACCESS_POINT=false` uses `WiFi.persistent(false)`, explicit retry logic, automatic reconnect disabled and Station sleep disabled. Load Preferences namespace `assistvision`, key `sta_wifi`. Version 2 supports five distinct networks, most recently successful first, with legacy version 1 support. Success can promote a record. Avoid unnecessary rewrites. Empty or invalid storage tries the compiled initial fallback. Each connection attempt has 12 seconds for a fresh connection and IP.
- Station worker checks about every 500 ms. Exhausted attempts start `AssistVision_CAM` at `192.168.4.1/24`. If AP startup fails, return to Station and wait five seconds. A successful fallback AP remains usable. `wifi_provisioning::run` has **no overall five-minute exit timer** in this snapshot. Its form body read has a five-second limit. Do not confuse these with a setup session timeout. A restored router does not guarantee an immediate automatic exit from an active setup loop.
- Join the camera AP, open `http://192.168.4.1/wifi/setup`. The normal fallback build serves GET and POST on port 80. Client/AP address, host and challenge checks constrain setup. A 16-byte random challenge is represented as hex. The form accepts scan, connect or remove actions, including manual network entry. Network name length is 1–32 bytes. Station credentials can be open, 8–63 characters or 64 hex digits. Full storage requires explicit removal before adding another network.
- Temporary AP+Station work pauses discovery. Validate the new connection before saving. Failed validation or storage leaves recovery through the AP. A successful response has about 1.5 s to reach the browser before Station takeover. Forced AP mode omits the normal provisioning callbacks.
- On lost Station association, attempt saved networks again. Network changes invalidate previous discovery state. On power loss, saved network records survive, volatile probes and unsent JPEGs do not. The laptop can recover already published files and expired jobs.

### 16.2 Protocol

| Exchange | Contract |
|---|---|
| Discovery request | On an eligible Station or AP interface send directed subnet broadcast UDP 45831. `AVQ1` + fresh 16-byte nonce + four-byte camera IPv4 + 32-byte HMAC-SHA256 over the preceding fields = 56 bytes. |
| Responder | [esp32_discovery.py](app/esp32_discovery.py) validates private source and signed IP, MAC, nonce freshness and capacity. Bind a private IPv4 or all interfaces, HTTP port 1–65535, shared token of at least 32 letters, digits, hyphen or underscore. Loopback-only HTTP disables discovery. |
| Reply | `AVR1` + same nonce + route-selected laptop IPv4 + two-byte big-endian HTTP port + 32-byte MAC = 58 bytes. The socket address must agree with the advertised address. Only successful replies publish the camera observation. |
| Retention | Up to 512 accepted nonces for 90 s. One current camera observation for 90 s, replaced on a valid new address, cleared at server restart. |
| Firmware acceptance | Validate nonce, MAC, source, interface and unique endpoint over 400 ms. Reject conflicts. Healthy checks about every 30 s. Failure backoff doubles from 1 s to 16 s. Probe again before upload when eligible. |
| Image transport | Apply the shared value as HTTP bearer for `/capture/esp32/upload`. Separate manual still and preview use fixed camera ports and private IPv4. No external DNS or internet connection is needed for these operations. |

The Windows hotspot initially used the Public profile and missed inbound discovery. The owner reported success after marking the trusted personal network Private. Existing documented rules are scoped to Private and local subnet. Check the chosen adapter, inbound UDP 45831, TCP Flask port, shared subnet and client isolation before changing firmware. AP mode can give the laptop a Wi-Fi link with no internet. The network must still permit peer traffic. See [DISCOVERY.md](firmware/DISCOVERY.md).

The browser's automatic stream POST validates observation freshness when connecting. A subsequent still uses the connected private IP without repeating that freshness test. The proxy accepts only 10/8, 172.16/12 and 192.168/16 address ranges, requests fixed paths, rejects upstream redirects and relays the preview as no-store octet-stream chunks of up to 64 KiB. Closing the response closes the upstream socket. Once the camera is in its normal fallback AP loop, a saved router coming back does not preempt it. Restart or complete setup to return to Station.

<a id="s17"></a>
## 17. Testing and experiment history

### 17.1 Geometry and experimental models

The archived paper, `results/n5k` and `results/synth` describe separate evaluations. The research pipeline backprojects depth or reconstructed points, fits a support plane, integrates height over cells and compares against known synthetic volume or a sensor-derived reference. A linear scale error compounds approximately cubically in volume. None of these E1–E7 results measures the deployed single-JPEG grams workflow.

| Study and purpose | Inputs, comparison and result | Interpretation and evidence |
|---|---|---|
| E1 · recover volume from a monocular view | Nutrition5k, RealSense D435 reference. DA-V1-S, DA-V2-S/B/L, DA-V2 Metric Indoor S/B/L, DepthPro, MiDaS DPT Hybrid and ZoeDepth NYU and NYU-KITTI. Raw, anchored and oracle alignments vary by family. Best deployable table-anchor ZoeDepth-NYU median absolute percentage error 44.1% on 498 dishes. DA-V2-L oracle 25.9%. DepthPro raw 97.9% on 198. | Oracle uses information unavailable during deployment. Reference depth has its own error. `results/n5k/summary.md` and model CSVs. |
| E2 · can a common density recover grams? | Five-fold fit of mass = density × volume. Sensor volume on 503 rows, MAE 139.3 g, median APE 68.2% versus mean-mass baseline 52.0%. | Volume alone cannot establish food mass. `paper/tables/n5k_e2.tex`. |
| E3 · dense vs sparse | Exact mesh scenes, 24 views. Dense median 5.0% across 22, 4.6% on 16 textured scenes with 13/16 within 10%. Sparse 91.3%, textureless on white ceramic 45.1% for four. | Texture, reconstruction and segmentation dominate. `results/synth/e3_summary.csv`. |
| E4 · sensitivity | 6/8/12/16/24 views gave reported median 91.6/71.4/3.3/1.6/4.2% on the ablation subset. OpenCV JPEG quality 10 yielded roughly 73–90% error versus 3.2% for lossless 800×600. | Do not transfer compression numbers to ESP32 quality codes. Check `views_s*.jsonl`, `sensor_s*.jsonl`, `scale.jsonl`, `repeat.jsonl` and `paper/sections/e4_text.tex`. |
| E5 · before and after turntable | 12 rendered pairs, two plate materials, dense 24 views. Median eaten-volume error 2.8%, 11/12 within 10%. | Paired synthetic differences only. `e5_meal.csv`. |
| E6 · head sweep | Same 12 pairs, 13-frame simulated wearable motion. Eaten-share median absolute error 10.7 percentage points fixed footprint and 3.4 region growing. Worst 106.1 and 37.5 points respectively. | Poor tails despite improved median. `e6_glasses.csv`. |
| E7 · per dish | 20 dishes in 12 synthetic pairs, centre frames, position matching. Median 10.8 points with exponent 1.5 versus 24.3 area only. 9/20 within 10 points. Ceramic 1.4 versus steel 13.9. | Evidence for a heuristic, not gram accuracy. `e7_items.json` and `paper/sections/e7.tex`. |

### 17.2 Recognition experiments

Recounted Top-1 and raw Top-3 hits and median times from prediction CSVs for validation B, E and held-out B. F1 values are from recorded metrics and comparison tables. Macro F1 averages class-specific harmonic means of precision and recall across evaluated labels. Predictions outside those nine categories can lower recall without adding a corresponding false positive to one of the nine. Inference times exclude unrelated network and dashboard work.

A second calculation from the prediction rows used `F1 = 2 × TP / (predicted count + actual count)` for each true class, followed by the arithmetic mean. This reproduced **87.8161%** for validation B, **89.0681%** for validation E and **90.9189%** for held-out B.

| Protocol | Top-1 | Raw Top-3 | App Top-3 | Macro F1 | Median CPU |
|---|---:|---:|---:|---:|---:|
| Validation A · original 26 views | 74.81% | 89.26% | 80.37% | 82.79% | 10.918 s |
| Validation B · enhanced descriptions, whole | **80.74%** (218/270) | **91.48%** (247/270) | 80.74% | **87.82%** | 0.334 s |
| Validation C · original text plus reference reranking | 81.48% | 91.48% | 81.48% | 88.32% | 0.335 s |
| Validation D · enhanced text plus references | 80.37% | 91.48% | 80.37% | 87.41% | 0.335 s |
| Validation E · selected original text, whole | **82.22%** (222/270) | 92.96% (251/270) | 82.22% | 89.07% | 0.334 s |
| Held-out A · original | 82.22% (370/450) | 90.89% | 85.11% | 88.77% | 7.618 s |
| Held-out B · frozen validation E | **86.22%** (388/450) | 94.00% (423/450) | 86.22% | **90.92%** | **0.329 s** |

[Held-out class breakdown](reports/khana_independent_test.md), correct out of 50 per class for original → whole image. Idli improved 24 → 39 and uttapam 40 → 48. Aloo gobi stayed 46 → 46, egg curry rose 41 → 43 and palak paneer 47 → 48. Chapati fell 48 → 44, dhokla 41 → 40, idiyappam 46 → 45 and poha 37 → 35. The aggregate gain did not apply to every class.

The requested earlier validation numbers belong to **enhanced prompts**. The held-out letter B refers to original prompts and whole images. The selected configuration in `siglip_4b/selected.json` and `siglip_task5/frozen.json` disables enhanced prompts and fusion. Held-out scoring alternated method order, reused cached text vectors and separately encoded each image. B improved Top-1 by four points and reduced median recognition time by about 23.18×. Of 450, 364 were accepted at 93.68% accuracy and 86 flagged. This benchmark predates current conditional focused checks and does not establish wearable accuracy.

- Validation A had eight idli-to-sambar errors. In six, the whole winner had already been idli. E improved idli from 10/30 to 23/30. Enhanced text averaged three normalized prompt embeddings per dish then normalized again. On all 26 views it scored 201 versus 202. Accompaniments, hidden eggs and folded preparations illustrate ambiguity.
- Nine-label-only prototypes scored 254/270 and neighbor matching 250/270. In the full 61-way problem, reranking only supported positions gave 220 and 213 with original whole text. These restricted diagnostics would overstate deployed performance. Validation threshold fitting sought maximum accepted accuracy with at least 80% coverage. E out-of-fold accepted 219/270 with 88.58% accuracy. Refitting on all validation rows accepted 216, 192 correct.
- Task 9 memory used five hash-ordered references each for idli and idiyappam. 24 correct suggestions on 60 enrolled-food queries included four missed idlis. The status report describes a separate live 0.925 cosine suggestion, cold 11.90 s and warm 0.85 s recognition. These small development checks do not quantify broad personalization.
  The same development run reported zero suggestions on 210 non-enrolled queries, zero incorrect suggestions overall and a median lookup time of 0.53 ms (P95 0.89 ms) for ten stored references. Puttu-specific retrieval accuracy was not established.
- No independent scale-pair result file was located. `experiments/evaluate_portion_review.py` expects `served_image,leftover_image,served_g,remaining_g` and outputs coverage, MAE in grams and percentage points plus per-pair results. It evaluates paired review, not single-photo serving mass.

### 17.3 Camera controls and optical experiments

All figures here are from archived files. `summary.csv` reports medians for times, size and optical metrics. Mode order is QVGA 320×240, VGA 640×480, SVGA 800×600 and XGA 1024×768.

The camera folders contain 30 JPEGs under `phase3b` and 151 under `phase3c` including warm-ups, controls, restoration and boot checks. The local meal tree has 985 JPEG files including bursts and inbox copies. These are file counts only. They must not be used as meal counts or independent accuracy denominators.

| Trial | Input and result | Decision |
|---|---|---|
| `phase3b/20261221-200023` | Phone-screen poha target, five samples per mode. 20/20 valid, 0/20 Top-1, one Top-3 hit at VGA, 18 reviews. Median HTTP 211/306/329/364 ms. Sharpness 232/278/296/330. | More detail cost transfer time. Display glare, resampling and screen content disqualify this as physical food accuracy. |
| `phase3c/raw-20261221-01` | Raw cabbage, 20 valid frames. Camera moved at XGA frame 3. | Exclude entire exploratory run per `exclude.txt`. |
| `raw-20261221-01-braced/resolution` | Stable repeat, 5/5 per mode. Sharpness 257/349/330/378. Median bytes 7,647/21,430/30,262/45,126. HTTP 207/300/332/357 ms. All 20 reviewed. | Cabbage is an optical control. Recognition accuracy marked NA. |
| `raw-20261221-01-braced/colour` | VGA brightness/saturation (+1,−2), (0,−2), (+1,−1), (+1,0). Five each. Mean-gray medians 164.83/147.84/162.25/162.49. Sharpness 456/456/500/504. All reviewed. | Use leaf-region and full-scene data together. Same physical scene, settings restored. No automatic food verdict. |
| Dec 25 controlled dosa | Five repetitions per configuration. All decoded. See Section 18. | Retain VGA baseline. Plate detection is the next task. |
| Permanent boot verification | Both saved boot folders have eight re-decoded 640×480 images each. Initial and final frame-size code 10. First reported five stills and three distinct MJPEG frames, median still 207.4 ms, range 190.9–307.3. | Power-cycle persistence and subsequent press confirmed by owner. No live controls used in this audit. |

### 17.4 Automated and hardware evidence

**New isolated run.** A temporary copy of first-party code, tracked data and required local split metadata ran offline with bytecode and pytest disk cache disabled. App tests used temporary resources. The initial incomplete copy omitted the historical rig sketch and Khana manifests, causing two missing-file failures with 135 passing. Restoring those inputs in the test copy, including the test digest, produced **137 passed, 16 subtests passed, one warning in 59.27 s**. `experiments/khana_final_test.py::test_rows` returns a list and pytest warns. This checks held-out manifest integrity, not a fresh model evaluation. The opt-in real-model path was disabled.

Separate scripts passed **2/2 geometry** and **6/6 volume**. Reprojection RMS was 2.17×10⁻⁵ px. Frontal and tilted cap errors were 0.08% and 0.09%, point-cloud error 0.84%. Other checks covered scale law, rank deficiency and statistical intervals. The plate routine was also replayed on saved files as detailed below.

**Historical only.** Status reports 137 Python tests, 16 subtests and four C++ host executables passing. Host assertions cover protocol, upload, saved credentials and setup form. The original documentation review did not repeat the build or physical checks. The subsequent release audit is recorded separately below. Earlier normal and forced AP builds used 1,266,687 and 1,253,859 flash bytes respectively. The Dec 25 VGA normal build used 1,266,871 program and 74,460 global RAM bytes. These are build statistics, not long-term heap evidence.

### 17.5 Release checks on the PR #5 implementation

The GitHub merge tree at `bc29b14` matched the camera tree at `c05782d`. In an isolated copy, 137 pytest tests and 16 subtests passed with the existing return-value warning. The separate geometry and volume scripts passed 2/2 and 6/6. The Flask smoke test initialized a disposable database, checked SQLite integrity and exercised ten URLs. The four C++ host executables passed with MSVC 2022. Arduino CLI 1.6.0 and ESP32 core 4.0.0 compiled the normal AI Thinker sketch using placeholder configuration, reporting 1,266,903 bytes of program storage and 74,460 bytes of global RAM. No device was flashed.

The optional external idli fixture was unavailable. An additional offline SigLIP check on controlled A sample 1 returned dosa at 0.376 without review, consistent with its recorded output. Transformers warned about out-of-range BOS and EOS configuration IDs. The inference completed, but one example cannot establish full model compatibility or recognition accuracy.

<a id="s18"></a>
## 18. Real dosa investigation

### 18.1 First portion, reported 55 g

The ignored `captures/phase3c/dosa-audit-20261225/replay.json` contains three QVGA replays. The accompanying `161-input.png` through `163-input.png` are 224×224 model inputs. They must not be used as substitutes for original full-resolution geometry. Status identifies the original route as browser still, with the button worker reproduced separately in isolation. A button-origin assertion for these three would be unsupported.

| Capture | Top scores from replay | Margin | Result and serving consequence |
|---|---|---:|---|
| 161 | Chapati 0.0674, dosa 0.0474 | 0.0200 | Pending Review. Both tests fail. Dosa ranked second. |
| 162 | Dosa 0.8107, appam 0.6524 | 0.1583 | Dosa accepted. 100 g serving, +45 g versus scale (+81.8%). |
| 163 | Appam 0.7202, ragi porridge 0.1621, dosa 0.1138 | 0.5581 | Incorrect appam accepted. 80 g serving, +25 g (+45.5%) and wrong nutrition source. |

All three failed plate detection per replay evidence. Correct identification in 162 still gave a poor quantity. A higher margin threshold alone would have to confront a particularly confident error in 163. Three views of one portion cannot estimate population accuracy.

### 18.2 Controlled portion, measured 45 g

`captures/phase3c/dosa-20261225-01/ground-truth.json` describes one dosa folded once on a white floral plate approximately 27 cm across. The owner identifies a patterned tablecloth. Discovery succeeded on retry. Five valid HTTP stills per condition, with warm-ups and restoration shots excluded from the 15. The settings change both resolution and saturation between A and B, so those effects are confounded.

| Mode | Raw Top-1 correct | Correct auto | Wrong appam auto | Review | Focused | Plate hits | Median JPEG bytes / HTTP ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| A · QVGA, saturation −2 | 2 | 2 | 2 | 1 | 0 | 0 | 13,038 / 245.32 |
| B · VGA, saturation 0 | 1 | 0 | 2 | 3 | 3 | 0 | 37,694 / 503.34 |
| C · SVGA, saturation 0 | 0 | 0 | 4 | 1 | 1 | 0 | 51,291 / 744.31 |
| **Total** | **3** | **2** | **8** | **5** | **4** | **0** | 15 valid images |

Dosa was within **Top-2 on 15/15**. One raw VGA winner still needed review. There were **zero successful image-derived weights**. Ten accepted decisions would use serving fallback, two at 100 g (+55 g or 122.2%) and eight at 80 g (+35 g or 77.8%). The latter use the wrong food as well. Five review cases do not supply confirmed intake. These are replay consequences, not 15 meals. `controlled/scene-summary.csv` distinguishes `correct` from `correct_auto`. `controlled/portions.csv` contains the per-frame diagnostic path.

Focused runs had median recognition **3,470.035 ms** versus **369.44 ms** without focus, about **9.39×**. Only four ran focus. The subsets differ in uncertainty and resolution. This is observed conditional cost, not a randomized timing comparison. All three returns to the then-current QVGA baseline were recorded. The controlled trial did not measure button uploads or sustained heap behavior.

### 18.3 Failure analysis

| Observation | Supported explanation | Uncertainty and test implication |
|---|---|---|
| `items_on_plate(image,1)` rechecked against all 15 original sample JPEGs and returned `no plate found` every time | The documented largest outer edge merged rim and background. Dilation and external-only contour retrieval can suppress inner rim evidence. No candidate passed the ellipse gates. | This establishes localization failure before mask extraction. It does not establish which single gate rejected every contour. Inspect edges and candidates on each frame. |
| Appam and dosa exchange rank | Whole-scene input includes patterned context, the square resize changes aspect and folded pale food lacks the familiar outline. Prompts are short. Plain dosa was absent from strict Khana evaluation. | These are plausible contributors. No causal attribution to saturation, checkpoint, cloth or fold alone. Test a plate-focused view using the same model and protect dissimilar foods. |
| Higher detail did not restore grams | No accepted rim means no normalized food pixels. Fallback depends on predicted identity and average serving. | A good ellipse may still produce a poor mask on a decorated plate. A good mask may still miss hidden folded area. Measure each stage separately. |
| Two physical portions, many frames | Variation within a scene demonstrates instability. | Keep all repeats from one portion together. Do not use these development frames as an independent final test. |

<a id="s19"></a>
## 19. Most recent verified status

**Phase 3C Phase 1 is complete.** The owner confirmed the physical button transaction after the initial VGA checks. The status report includes that confirmation.

| Evidence class | Result |
|---|---|
| Tracked source and historical build record | Permanent VGA sketch compiled and uploaded. Startup successful, two PSRAM buffers, automatic Wi-Fi and authenticated discovery. |
| Rechecked local evidence | `boot-vga-20261225-121040` and `boot-vga-20261225-121441` each preserve initial/final JSON and eight VGA frames. Still and MJPEG paths worked. |
| Later owner confirmation | Complete USB power cycle retained VGA. Physical press captured one actual 640×480 JPEG, **8,800 bytes**, one authenticated wireless upload, HTTP **201**, successful background processing and owner confirmation of the image. **Button verification completed.** |
| Evidence boundary | `button-vga-20261225-121532/preview.jpg` is a separate 10,028-byte VGA preview. Its `test.db` contained no jobs, captures or analyses at inspection. The specific 8,800-byte file was not located in the meal tree. The result rests on owner verification. The earlier test folder cannot independently prove the later upload. |
| Regression evidence | The release audit reproduced 137 Python tests, 16 subtests and four C++ host passes. Physical evidence comes from the earlier hardware verification. |

Do not repeat Phase 1 as a prerequisite. Do not infer consumption, weight accuracy, final battery performance or spectacle alignment from successful image transfer.

**Historical verification limits.** Owner reports cover three repeated AP captures and preview reconnection, automatic home and hotspot transitions, and normal AP setup. The older checklist separately left deliberate laptop/camera IP reassignment, a clean-NVS first save, controlled simultaneous network preference, the forced-AP binary, idle AP beyond five minutes, AP Flask restart, router restoration during preview, scan completeness, manual hidden-network entry, invalid credential recovery, physical slot removal, held presses during an upload and extended concurrency unverified. These are evidence boundaries, not additional mandatory work.

<a id="s20"></a>
## 20. Engineering problems and troubleshooting

### 20.1 Resolved or mitigated

| Symptom | Investigation and cause | Implemented response and boundary |
|---|---|---|
| Environment could not hold planned captures, Git ownership errors | August notebook isolated capacity, permissions and ownership | Earlier workspace moved and access corrected. Paths and machine permissions are local. |
| Printed marker mismatch | Synthetic generator and detection differed by a pixel | `make_aruco.py` reports actual rendering and `test_geometry.py` checks centre convention. Physical print still governs scale. |
| Texture mask larger than food | Drawn plates exposed three-pixel expansion from the 7×7 window | `plate_items.food_mask` erodes after opening. Fine features may be lost. |
| Slow 26-view pass, idli classified as accompaniment | Validation view maxima favored local curry | Whole-image default and conditional review, `food_recognition.py`. Difficult views remain slow. |
| Fresh frames unavailable or repeated webcam photos | Browser permissions, insecure LAN context and stalled video | `capture.html` checks availability and advancing frames, releases tracks. Use localhost or HTTPS. |
| Preview left connections behind on navigation | Repeated visits, timeout diagnostics and simulated camera EOF | Disconnect on pagehide, close upstream response, remember address, reconnect. Five-second timeout still applies. |
| Wrong or missing food discarded useful photos | Upload and model failure tests | Store images before analysis, expose Pending Review and retry. Missing model still prevents classification. |
| Legacy database lacked source and nullable nutrients | Migration and missing-value tests | Backup, rebuild, backfill and provenance snapshots in `meal_catalog.py` and factory. Historical inferred values remain estimates. |
| Press reached inbox but never appeared on dashboard | Early receiver stopped at file save | Persistent job, recovery journals, worker and auto-refresh. Flask must be running for transfer. |
| Interrupted registration or processing | Simulated DB contention, lease expiry and restarts | Atomic publication, journal recovery, renewed claims and guarded settlement in `esp32_queue.py`. Cannot recover a photo that never arrived. |
| Recognized apple had no weight | Plate analysis unavailable for two real captures | Serving fallback and startup reconciliation yielded 150 g estimates. No assertion of scale accuracy. |
| Fixed resident configuration and duplicate cards | Migration, reopens, repeated confirmations and date checks | Sole-resident assignment, unique capture link and merged timeline. Multiple profiles still cause a hold. |
| Laptop address changed across LANs | Fixed URL unsuitable across networks | Signed discovery in `server_discovery.cpp` and `esp32_discovery.py`. Deliberate same-subnet DHCP changes not separately demonstrated. |
| Hotspot discovery failed | Trusted hotspot was classified Public in Windows | Private-profile local-subnet rules worked. Avoid broadening exposure to public networks. |
| No router or saved network available | Station attempts exhausted | Fallback AP, setup page and signed AP uploads verified. No general offline device spool. |
| Browser still and button confused in experiments | Source metadata and replay comparison | Check `esp32-cam` versus `esp32-button`. Identical JPEGs alone cannot establish the transport. |

### 20.2 Open limitations and diagnostics

| Problem | Evidence and likely cause | Current handling |
|---|---|---|
| Missing plate or implausible grams | `plate_view` failure across 15 frames, background clutter, uncertain scale and thickness | Use Section 18 replay, compare masks and measured data. Average serving then optional correction. |
| Confident appam error | Scores clear both gates on some dosa photos | Check raw ranks, source and crop decisions. Preserve ability to correct high-confidence results. |
| Delayed result | Cold load or nine more forwards in a focused batch | Compare warm and conditional latency separately. Avoid re-posting during processing. |
| 401, 403 or 503 | Mismatched shared value, disallowed source or missing configuration | Check local pairing and LAN bind. Do not print secrets. A server-side change alone can break pairing. |
| 409, 502 or 504 | Duplicate phase, stale discovery, invalid upstream response or timeout | Inspect endpoint and phase, reconnect preview, verify power and network. Check inbox before a second press. |
| Unassigned jobs | Zero or multiple residents at registration | Dashboard warning and preserved file. No automatic retrospective assignment guaranteed. |
| Missing INDB, stale totals or extreme quantities | Optional CSV absent, cached catalog or serving energy ratio | Verify hash and source, restart after replacing local data, inspect selected quantities. |
| Multiple test meals | Distinct still IDs intentionally auto-record | Use isolated data, keep accounting behavior deferred. |
| Loose button leads and unknown power stability | Intermittent connections reported. No completed wearable power test. | Secure existing hardware in integration and validate the assembled system. |
| Missing test assets on clone | Ignored Khana split files and external models | Run the portable subset first. Restore authorized offline assets for historical comparisons. |

<a id="s21"></a>
## 21. Installation and reproduction on Windows

### 21.1 Separate development environment

These are instructions for another installation. No package install, firmware upload or production startup was performed during the audit. Use a fresh destination, Python 3.13.5 or a compatible installation, Git, PowerShell, a browser and sufficient local storage for the model and images. The board is optional for dashboard, file and regression work. Use the documented AI Thinker kit and programmer for a physical build.

```powershell
git clone --branch main https://github.com/mohsin-ghub/AssistVision.git AssistVision
Set-Location .\AssistVision
git status -sb
git rev-parse HEAD
py -3.13 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements-app.txt -r requirements-food.txt
& .\.venv\Scripts\python.exe -m pip install pytest
& .\.venv\Scripts\python.exe -c "import cv2, flask, torch, transformers; print(cv2.__version__, hasattr(cv2.aruco, 'ArucoDetector'))"
```

Use an accessible authorized remote. Compare HEAD with Section 22. The local environment uses `opencv-contrib-python` 5.1.0. The runtime manifests request `opencv-python-headless>=4.8`. They share the `cv2` namespace. Avoid overlapping installations. For research tests inspect `requirements.txt` in a separate environment. The startup scripts run pip on launch. Prefer a direct Python invocation once dependencies are cached.

### 21.2 Model, catalog and safe test data

With internet access once, acquire the checkpoint via the same loader in a new environment. To use the measured revision, the first command downloads the named snapshot. The app itself requests the model ID without pinning a revision. Confirm that the offline loader actually resolves the intended snapshot.

```powershell
& .\.venv\Scripts\python.exe -c "from huggingface_hub import snapshot_download; snapshot_download('google/siglip-base-patch16-224', revision='7fd15f0689c79d79e38b1c2e2e2370a7bf2761ed')"
& .\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0,'src'); import food_id; print(food_id.embedding_key())"
$env:HF_HUB_OFFLINE = '1'
& .\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0,'src'); import food_id; print(food_id.embedding_key())"
```

For an offline transfer, preserve the model cache's refs, snapshots, tokenizer, processor and blob targets. A downloaded commit directory alone may lack the default branch reference. Do the online loader check before disconnecting. No Khana images are required to run normal recognition.

For expanded lookup obtain the authorized [prepared nutrition CSV](https://huggingface.co/datasets/mohsin-hub/svlm-preprocessed-datasets-v2/blob/main/nutrition/output/nutrition_database.csv) separately. Place it in `data/nutrition_database.csv` or set `INDB_CSV`. Expected SHA-256 is `9c4e7b6ae8c905a33613a99fe6997db96a86c823428c12662755434e57b400d8`. Export redistribution terms were unresolved in project records. Keep it local.

```powershell
$trial = Join-Path $env:TEMP ("AssistVision-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $trial
$env:CARE_DB = Join-Path $trial 'test.db'
$env:MEALS_ROOT = Join-Path $trial 'meals'
$env:FOOD_RECOGNIZER = 'whole'
$env:ANALYSE = 'thread'
& .\.venv\Scripts\python.exe app\app.py
```

Open [localhost](http://127.0.0.1:5000/). First DB access initializes SQLite. Open the root once and edit the default profile for a single-resident test. No seed or resident ID flag is required. Avoid `--seed` on existing records. Use Ctrl+C to stop. The test paths persist in that PowerShell session. In a new shell, omitting both overrides returns to project defaults. Always set both overrides together for experiments.

### 21.3 Pair and build a new board only

```powershell
$sketch = '.\firmware\AssistVision_Firmware'
if (-not (Test-Path "$sketch\secrets.h")) {
    Copy-Item "$sketch\secrets.example.h" "$sketch\secrets.h"
}
& .\.venv\Scripts\python.exe firmware\configure_esp32_upload.py
```

Edit the **local copy only**. Replace `apPassword` with a private 8–63 printable ASCII value and set `ssid` and `password` for the intended initial Station network. These are field names only. The helper creates ignored `upload_config.h` exclusively if absent. Flask reads the same definition unless an environment override takes precedence. A new generated value will not match an already paired board. Use an authorized existing matching configuration for that case. Do not put credentials in Git or logs.

1. In Arduino IDE install Espressif ESP32 board support matching the recorded 4.0.0 core, select AI Thinker ESP32-CAM, connect the MB carrier by USB and choose the detected serial port. Confirm the USB serial interface is available.
2. Open `firmware/AssistVision_Firmware/AssistVision_Firmware.ino` with its adjacent source files. Keep the sketch-specific `partitions.csv` with app0 size `0x3c0000`. The board header calls for at least 3 MB application space. Keep normal automatic mode.
3. Verify in the IDE. Equivalent compile command with the installed CLI and target is below. The CLI version recorded in builds is 1.6.0.
4. For a new board, use IDE Upload, then open Serial Monitor at 115200. Follow the actual programmer's boot/reset instructions if required. No additional programming jumper sequence is verified here. Existing Phase 1 hardware does not require reflashing.
5. On a trusted LAN, restart Flask using the second command in the same isolated session. If saved networks fail, join the camera AP and use `/wifi/setup` or operate directly over its local network. Ensure Flask and the camera share the network. Open Capture, select ESP32-CAM, connect and inspect the preview. With one resident ready, a press should yield one 201 and eventually a served card or review item.

```powershell
arduino-cli compile --fqbn esp32:esp32:esp32cam .\firmware\AssistVision_Firmware
& .\.venv\Scripts\python.exe app\app.py --host 0.0.0.0 --port 5000
```

### 21.4 Test commands

Run in an isolated working copy. Node is needed for the browser simulation. The first pytest selection avoids collecting the held-out evaluator. The broad suite additionally expects local `pilot_v1` reference, validation and test JSONL files plus the original `siglip_task5/test_manifest.sha256`. The helper can create a stamp if missing. Do not substitute a newly generated stamp for provenance.

```powershell
$env:HF_HUB_OFFLINE = '1'
$env:FOOD_ID_REAL = '0'
& .\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q app src experiments\test_khana_recognition.py
& .\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q app src experiments
& .\.venv\Scripts\python.exe -B src\test_geometry.py
& .\.venv\Scripts\python.exe -B src\test_volume.py
```

The following host builds are derived from the includes and implementation units. They require a C++ compiler such as g++ with C++17 support. They were not executed in this audit. Use a fresh temporary output folder.

```powershell
$out = Join-Path $env:TEMP ("AssistVision-host-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $out
$t = '.\firmware\tests'
$f = '.\firmware\AssistVision_Firmware'
g++ -std=c++17 "$t\discovery_protocol_test.cpp" -o "$out\discovery.exe"
g++ -std=c++17 "$t\jpeg_upload_test.cpp" -o "$out\jpeg.exe"
g++ -std=c++17 -I "$t\fakes" "$t\wifi_credentials_test.cpp" "$f\wifi_credentials.cpp" -o "$out\credentials.exe"
g++ -std=c++17 -I "$t\fakes" "$t\wifi_setup_form_test.cpp" "$f\wifi_credentials.cpp" "$f\wifi_setup_form.cpp" -o "$out\form.exe"
& "$out\discovery.exe"
& "$out\jpeg.exe"
& "$out\credentials.exe"
& "$out\form.exe"
```

For historical reproduction read `reports/khana_siglip_baseline.md`, `khana_recognition_experiment.md` and `khana_independent_test.md` first. In a separate research copy, preparation takes an archive path, then the dependency order is `prepare_khana.py` → `evaluate_khana_siglip.py` → `khana_features.py` → `khana_compare.py` → `khana_final_test.py`. These scripts write outputs. The frozen evaluator verifies source, model, environment and catalog fingerprints. Current code and Transformers differ from the historic baseline. Preserve existing outputs and use the recorded environment for exact comparisons.

<a id="s22"></a>
## 22. Git and version control status

| Item | Audit finding |
|---|---|
| Repository | [mohsin-ghub/AssistVision](https://github.com/mohsin-ghub/AssistVision) |
| Default branch | GitHub and `origin/HEAD` identify `main`. Use it as the integration baseline. |
| Audited camera commit | `c05782d2ed4ec1d5838f621d48635f2002887b71` on `feature/camera-optimization`, Dec 26, “camera quality changes” |
| GitHub merge | [PR #5](https://github.com/mohsin-ghub/AssistVision/pull/5) merged the camera commit into `main` at `bc29b148e0a6162d4932f4885c711c800b608228`. The feature and merge trees matched before the documentation update. |
| Change from previous main | Relative to `a32058b`, the camera merge changed `PROJECT_STATUS.md` and `firmware/AssistVision_Firmware/AssistVision_Firmware.ino` with 39 insertions and 17 deletions. No backend, frontend, AI, weight or accounting changes. |
| History through PR #5 | 16 reachable commits and no tags at inspection. The local reflog starts with the clone of `84922ba` and includes fast-forwards and Wi-Fi merge resolution. The ledger in Appendix F stops at the first main revision containing VGA. |
| Release audit | The initial checkout contained one untracked handover document and no tracked modifications. Fetching exposed the existing PR #5 merge. Use `git rev-parse HEAD` to identify the installed documentation revision. |

A main checkout supplies the implementation. GitHub alone cannot reproduce a paired board, model cache, complete nutrition catalog, historical database or measurements. Ignored material includes `secrets.h`, `upload_config.h`, backups, `captures/` including scripts, `data/khana_local/`, optional nutrition CSV, `data/meals/`, SQLite and generated research intermediates. Recreate configuration privately. For the next task transfer only approved experiment inputs and reports, never an operational DB as a substitute for test data.

Historical sketch checks confirmed a fixed upload URL at `84922ba`, `discoverUploadUrl` replacing it by `5c38bb0`, the saved-network and provisioning loop present at `a32058b` and VGA replacing QVGA at `c05782d`. The project records report work in stages that do not always map one-to-one to commits.

<a id="s23"></a>
## 23. Feature status matrix

“Verified” concerns the stated behavior and evidence only. A successful software test does not certify real-world accuracy.

| Capability | Status | Evidence or boundary |
|---|---|---|
| Local web startup, profiles, contacts, history, exports and reports | Completed and verified | `app/test_app.py`, templates, isolated Flask checks |
| Goals, nutrient totals, unknown values, local alerts | Completed and verified | `src/test_intake.py`, `meal_catalog.py`, app tests. No external alert delivery implied. |
| Manual meals, custom foods, INDB, attached images and edits | Completed and verified | Task 7 checks, catalog audit and editor tests |
| Multiple foods, draft, explicit zero, empty flags and correction | Completed and verified | Task 7B/9, `test_task9.py` |
| Webcam, JPEG upload and Capture result display | Completed and verified | Migration Chrome report, `test_app.py` |
| Historical burst and rig protocols | Implemented but awaiting verification | Client simulations exist. Physical historical rigs not established. Outside final critical path. |
| Cached SigLIP CPU execution and uncertainty routing | Completed and verified | Khana reports and historical offline Flask checks |
| Food identity on wearable-like meals | Partially working | Dosa errors and reviews in Section 18 |
| Personalized reference storage and retrieval | Completed and verified | Task 9 isolated references and resident isolation tests. Limited generalization evidence. |
| Mat, marker, ellipse and mask algorithms | Partially working | Synthetic checks and special cases work. Ordinary controlled plate failed. |
| Photo mass and paired comparison | Partially working | Geometry and review tests. Independent measured error missing. |
| Automatic serving fallback and optional overrides | Completed and verified | Task 8.4, apples, editor tests and dosa replay. Wider serving validation pending. |
| Worker, journal, lease, retry, restart and original preservation | Completed and verified | `test_esp32_upload.py` and Task 8 reports |
| Zero or multiple resident hold | Completed and verified | Queue tests. Assignment helper exists without a public assignment route. |
| Automatic identity of multiple separate foods | Partially working | Conditional rice pairing and cluster classification. Explicit editing available. |
| Unified dashboard, Pending Review and auto-refresh | Completed and verified | Isolated Chrome and owner tests |
| Normal Station, AP fallback, saved home and hotspot, provisioning | Completed and verified | Task 7 Extension owner summary |
| Authenticated discovery, automatic camera IP, HTTP, MJPEG, push | Completed and verified | Both modes previously verified. Current VGA boot evidence and owner update. |
| Five-slot limits, removal, clean-NVS first save, forced AP build on device | Implemented but awaiting verification | Host tests and build reports. Controlled physical edge cases deferred. |
| VGA boot, PSRAM, two buffers, power cycle and physical press | Completed and verified | Section 19. No repeat needed. |
| Long-duration concurrency and interrupted wireless operation | Unable to verify | No sustained hardware log located |
| Full-consumption policy change | Intentionally deferred | Owner decision. Preserve present behavior. |
| Independent weighed validation | Pending | Repeated photos are insufficient |
| Battery, frame mounting and wearable acceptance | Pending | Hardware notes and owner brief |
| Final documentation reconciliation and approved synchronization | Pending | Reconcile documentation again when final wearable results exist. |

<a id="s24"></a>
## 24. Mandatory remaining tasks only

The following is the execution order. The first four are software and validation preparation. Do not turn the earlier deferred networking checklist into new prototype requirements.

| Order | Required outcome and reason | Files, dependency and action | Completion evidence and physical involvement |
|---|---|---|---|
| 1 | **Phase 2. Improve plate detection and food segmentation.** Current fit fails on every controlled frame. | Start from `src/plate_items.py`, `src/test_plate_items.py` and saved `controlled/` images. Inspect edge merging, rim candidates and mask leakage. Preserve marker paths and rejection of non-plates. | Compare before/after overlay and failure reason per frame, including negatives and existing tests. Demonstrate valid rim and useful food mask independent of predicted label. No fresh hardware needed initially. |
| 2 | Improve real-food identity with existing SigLIP. Appam can clear both gates. | After localization, compare whole and plate-focused inputs in `food_id.py`, `food_recognition.py` and `app.py`. Keep current baseline scores and review behavior for comparison. | Record raw ranking, wrong acceptance and review separately on saved and then independent foods. No model replacement required. |
| 3 | Improve usable image-derived mass. Currently positive areas can still be unreliable. | Use validated masks in `photo_weights`, `served_weights` and `plate_items.py`. Check scale assumptions, food coefficients and failure criteria before falling back. | Report photo coverage and gram errors separately from fallback. Saved shots first, measured servings needed to validate. |
| 4 | Validate food-specific fallback and optional edits. Defaults can exceed the measured serving. | `foods.csv`, `meal_catalog.py`, `portion_review.py`, `app.py` and `manual_meal.js`. Exercise missing fits, missing coefficients, ambiguous lookup, corrections and drafts on both routes. | Show correct basis, no forced correction when an estimate exists, recalculated nutrition and no duplicate meal. Software first, confirm representative servings in step 5. |
| 5 | Establish independent validity. Two dosa portions cannot describe general performance. | Separate development and evaluation portions. Record actual food, tared weight, plate size, presentation, conditions and capture source. Use `reports/evaluation_protocol.md` and relevant evaluators. | Physical food and measured weights required. Report independent counts, per-food Top-1/Top-3, review, accepted accuracy, coverage, bias and MAE. Keep repeat frames grouped. |
| 6 | Address latency **only if observed to block practical use**. | Time typical and focused decisions, queue wait and display in the established pipeline. Change only the measured bottleneck if necessary. | Compare user-visible delay and recognition regressions. Stop if already practical. Confirm on intended laptop. |
| 7 | Complete battery integration. USB is the verified supply. | Check actual planned LiPo, protected TP4056 and MT3608 against `hardware/glasses/README.md` and component specifications. | Physical work. Document stable power through startup, Wi-Fi, capture and upload and acceptable operating behavior before wearing. |
| 8 | Mount on spectacles. Camera alignment and loose leads remain unresolved. | Use the actual AI Thinker dimensions and planned frame. Review CAD for concepts only. Secure existing button, wiring and power. | Physical fit, unobstructed lens, repeatable plate framing and accessible button. Depends on known power and mechanical layout. |
| 9 | Verify the final wearable from press to dashboard. | Use assembled hardware with existing discovery and software. Compare to measured food and confirm optional correction behavior. | Record one capture per press, delivery, background result, correct resident, photo, weight source and nutrition. This tests the new assembly, without reopening Phase 1. |
| 10 | Finish evidence and repository synchronization after approval. | Reconcile this context, status, reports, source and intended branch with final test evidence. Keep private assets excluded. | Approved review and synchronization, reproducible clean setup and evidence index. Publish final wearable evidence only after review. |

<a id="s25"></a>
## 25. Continuation guide

### 25.1 First session for the next developer or agent

**Stop point:** permanent VGA plus the owner-confirmed physical button transaction. Start from an up-to-date `main` containing PR #5. The original feature branch is no longer required. Read Sections 18–19, then `src/plate_items.py`, `src/marker_portion.py`, `app/app.py` around `photo_weights`, `src/test_plate_items.py` and `app/test_task9.py`. Read the previous recognition comparisons before changing any confidence rule.

The immediate task is **Phase 2 — Plate Detection and Food Segmentation Improvement**. Use the original saved samples, not thumbnails or 224-pixel model inputs. This read-only baseline command does not launch Flask or contact the board.

```powershell
@'
from pathlib import Path
import sys
sys.path.insert(0, "src")
import cv2
import plate_items

root = Path("captures/phase3c/dosa-20261225-01/controlled")
samples = sorted(root.glob("*/*/sample-*.jpg"))
assert len(samples) == 15, "Restore the controlled experiment folder first"
for path in samples:
    image = cv2.imread(str(path))
    try:
        print(path.relative_to(root), plate_items.items_on_plate(image, 1))
    except (ValueError, cv2.error) as error:
        print(path.relative_to(root), str(error))
'@ | & .\.venv\Scripts\python.exe -B -
```

Expect 15 failures at localization on this snapshot. In later authorized development, examine the blurred gray frame, Canny edges, dilated components, fitted ellipse and food mask in order. Record a rejection reason before relaxing any threshold. Compare negative examples and decorated plates. Do not count a table boundary as a successful plate fit. Keep marker geometry, single press, authenticated discovery, offline CPU operation, serving fallback, optional edits and existing route accounting intact.

### 25.2 Definition of completion

The finished prototype must demonstrate the planned battery-powered mounted camera, one intentional photo reaching the correct local workflow, usable image-first estimates with transparent serving fallback, independently reported food and weight performance, optional correction and consistent stored history. Pass the appropriate isolated regressions, document remaining limits and obtain approval for repository synchronization. No numerical acceptance threshold was supplied. Record actual metrics and the evaluator's decision without inventing a completion percentage.

<a id="appendices"></a>
## Appendices

<a id="labels"></a>
### A. Complete recognition labels and verified reference values

In file order. Nutrients are per 100 g. A dash means the area coefficient is missing. These 61 names form the ordinary automatic recognition vocabulary.

| Food | Serving g | g/cm² | kcal | Protein g | Carbs g | Fat g |
| --- | --- | --- | --- | --- | --- | --- |
| idli | 80 | 0.8 | 145 | 4.5 | 30 | 0.5 |
| dosa | 100 | 0.25 | 168 | 3.9 | 29 | 4 |
| sambar | 150 | 1.8 | 65 | 3 | 9 | 2 |
| chapati | 40 | 0.2 | 297 | 9.8 | 46 | 7.5 |
| dal | 150 | 1.8 | 116 | 7 | 17 | 2.5 |
| upma | 150 | 1.3 | 150 | 3.5 | 22 | 5 |
| pongal | 150 | 1.3 | 140 | 4.5 | 20 | 4.5 |
| curd rice | 150 | 1.4 | 125 | 3.5 | 19 | 3.8 |
| rasam | 150 | 1.8 | 30 | 1 | 5 | 0.8 |
| idiyappam | 100 | 0.6 | 140 | 2.5 | 31 | 0.5 |
| biryani | 250 | 1.5 | 170 | 7 | 22 | 6 |
| poha | 150 | 1 | 140 | 2.8 | 25 | 3.5 |
| paratha | 80 | 0.35 | 300 | 7 | 42 | 11 |
| khichdi | 200 | 1.5 | 120 | 4.5 | 19 | 3 |
| chole | 150 | 1.6 | 160 | 8 | 20 | 5.5 |
| palak paneer | 150 | 1.6 | 145 | 7 | 6 | 10.5 |
| aloo gobi | 150 | 1.2 | 95 | 2.5 | 11 | 4.8 |
| pulao | 200 | 1.4 | 150 | 3 | 25 | 4.2 |
| raita | 100 | 1.6 | 65 | 3 | 6 | 3.2 |
| kheer | 150 | 1.8 | 150 | 4.5 | 22 | 5 |
| vada | 100 | 0.9 | 300 | 9 | 30 | 16 |
| uttapam | 120 | 0.5 | 160 | 4.5 | 25 | 4.5 |
| puri | 60 | 0.3 | 330 | 6.5 | 40 | 16 |
| dhokla | 100 | 0.9 | 160 | 6 | 25 | 4 |
| samosa | 100 | 1 | 260 | 5 | 30 | 13.5 |
| rajma | 150 | 1.6 | 140 | 7 | 19 | 4 |
| coconut chutney | 40 | 1.2 | 200 | 3 | 8 | 17.5 |
| avial | 120 | 1.3 | 110 | 2.5 | 9 | 7.2 |
| thoran | 100 | 1 | 110 | 2.5 | 8 | 7.6 |
| lemon rice | 200 | 1.4 | 165 | 3 | 28 | 4.6 |
| pesarattu | 100 | 0.3 | 150 | 8 | 21 | 3.8 |
| appam | 80 | 0.35 | 120 | 2.5 | 24 | 1.5 |
| kootu | 150 | 1.6 | 95 | 4.5 | 11 | 3.6 |
| fried rice | 200 | 1.4 | 170 | 4 | 28 | 4.6 |
| omelette | 100 | 0.6 | 155 | 10.5 | 1.5 | 12 |
| porridge | 200 | 1.8 | 70 | 2.5 | 12 | 1.5 |
| rice | 150 | 1.4 | 130 | 2.7 | 28 | 0.3 |
| curd | 100 | 1.8 | 60 | 3.2 | 4.5 | 3.3 |
| milk | 200 | 2 | 62 | 3.2 | 4.8 | 3.3 |
| chicken curry | 150 | 1.6 | 165 | 14 | 4 | 10.5 |
| fish curry | 150 | 1.6 | 135 | 13 | 3 | 7.8 |
| egg curry | 150 | 1.6 | 150 | 8.5 | 5 | 10.7 |
| mixed vegetable curry | 150 | 1.4 | 90 | 2.5 | 9 | 5 |
| beans poriyal | 100 | 1 | 95 | 2.5 | 8 | 6 |
| cabbage poriyal | 100 | 1 | 85 | 2 | 7 | 5.6 |
| keerai | 100 | 1.2 | 70 | 3 | 5 | 4.4 |
| pickle | 15 | 1.2 | 180 | 1.5 | 6 | 17 |
| papad | 15 | 0.15 | 370 | 25 | 60 | 3.3 |
| bread | 30 | 0.4 | 265 | 9 | 49 | 3.2 |
| banana | 120 | 1.5 | 89 | 1.1 | 23 | 0.3 |
| apple | 150 | 1.5 | 52 | 0.3 | 14 | 0.2 |
| dragon fruit | 100 | — | 58 | 1.4 | 13.2 | 0.4 |
| salad | 80 | 0.5 | 25 | 1.2 | 4.5 | 0.2 |
| soup | 200 | 1.8 | 45 | 1.8 | 6.5 | 1.4 |
| noodles | 200 | 1.3 | 140 | 4.5 | 22 | 4 |
| pasta | 200 | 1.3 | 160 | 5.5 | 28 | 3 |
| pizza | 120 | 0.8 | 265 | 11 | 33 | 10 |
| sandwich | 150 | 0.9 | 230 | 9 | 30 | 8.5 |
| ragi porridge | 200 | 1.8 | 85 | 2.5 | 16 | 1.2 |
| kurma | 150 | 1.5 | 130 | 3 | 10 | 8.8 |
| wheat upma | 150 | 1.3 | 145 | 4 | 23 | 4 |

### B. Configuration reference

| Option | Default or role |
|---|---|
| `CARE_DB`, `MEALS_ROOT` | `app/care.db` and `data/meals`. Override together for tests. |
| `FOODS_CSV`, `INDB_CSV` | `data/foods.csv` and optional `data/nutrition_database.csv` |
| `ANALYSE` | `thread`, `sync` or `off`. Button processing uses its own worker. |
| `FOOD_RECOGNIZER` | `whole` default or `legacy` only |
| `FOOD_MEMORY_LIMIT` | 5, minimum 1 |
| `LOG_FOOD_RECOGNITION` | `1` enables diagnostics |
| `ESP32_UPLOAD_TOKEN` | Environment overrides ignored header, even an empty override. Keep value private. |
| `GLASSES_HOST`, `--glasses` | Historical host `assistvision-glasses.local`, separate from current ESP32 discovery |
| `--host`, `--port` | 127.0.0.1 and 5000. Trusted LAN bind needed for signed discovery. |
| `--seed` | Optional demo generator, unsuitable for live data |
| `NO_FOOD_ID=1` | Launcher skips installing food dependencies. This alone does not turn off analysis. |
| `FOOD_ID_REAL=1` | Opt-in test path for real model |
| `HF_HUB_OFFLINE=1` | Disable Hugging Face network access after caching |
| `LEGACY_PORTION` | Factory config false, not an environment selector in this code |
| Firmware constants | `USE_ACCESS_POINT=false`, GPIO13, 50 ms debounce, 12 s Station attempt, 3 s upload I/O, UDP 45831. See Sections 15–16. |

<a id="api"></a>
### C. API reference

Each row is a Flask decorator from `app/app.py`. GET/POST pairs declared on one rule share a row. Framework-provided HEAD, OPTIONS and `/static/<path:filename>` are implicit. “Editor” uses repeated `food_id`, `served_weight`, `remaining_weight`, `grams` (consumed), `portion_basis` and optional `meal_item_id`, `served_at`, `label`, `photos`, `save_draft`, `remember_food` and `use_image_portion`. Successful editor POSTs return a JSON location. IDs in angle brackets are path variables.

| Method | Path | Handler and line | Inputs → result |
| --- | --- | --- | --- |
| GET | `/` | `home` L475 | Redirect to first or default profile dashboard |
| GET | `/records` | `records` L479 | Meal filters resident, source, q, from, to, page → history HTML |
| GET | `/records/data` | `records_data` L483 | Same filters → refreshed history fragment |
| GET | `/api/records` | `api_records` L487 | Same filters → records context JSON |
| GET | `/records/meals.csv` | `records_meals_csv` L491 | Same filters → filtered meals CSV download |
| GET | `/records/captures.csv` | `records_captures_csv` L509 | All indexed phases → captures CSV download |
| GET | `/residents/new` | `resident_new` L540 | Blank profile HTML |
| POST | `/residents` | `residents_create` L544 | Profile fields from Section 13 → dashboard redirect, missing name 400 |
| GET | `/r/<int:rid>/edit` | `resident_edit` L555 | Profile and contacts HTML |
| POST | `/r/<int:rid>/edit` | `resident_edit_save` L562 | Profile fields → update and redirect |
| POST | `/r/<int:rid>/contacts` | `resident_contact_add` L573 | name, role family or doctor, optional reach → edit redirect |
| POST | `/r/<int:rid>/contacts/<int:cid>/delete` | `resident_contact_delete` L584 | Remove contact scoped to resident → edit redirect |
| POST | `/r/<int:rid>/delete` | `resident_delete` L591 | Delete profile and linked meal data → home |
| POST | `/demo` | `load_demo` L606 | Load demo data when no meals, otherwise 409 |
| GET | `/r/<int:rid>` | `dashboard` L619 | Optional day YYYY-MM-DD → dashboard |
| GET | `/r/<int:rid>/data` | `dashboard_data_route` L714 | Optional day → HTML fragment and X-Pending-Review-Count |
| GET | `/r/<int:rid>/pending-review` | `pending_review` L736 | Optional return day → all-date review list |
| POST | `/r/<int:rid>/meals` | `add_meal` L743 | served_g, left_g, optional served_at and label → simple weight meal and redirect |
| POST | `/api/custom-foods` | `add_custom_food` L750 | Custom food fields from Section 13 → 201 food JSON, duplicate 409, invalid 400 |
| GET | `/r/<int:rid>/report` | `report` L767 | Seven-day report HTML |
| POST | `/api/meals` | `api_meal` L773 | JSON resident_id plus served_g/left_g or served_ml/left_ml, optional when, source, label, items with name, protein_g and eaten_pct → 201 intake and alert, invalid 400 or unusable volume 422 |
| GET | `/api/residents/<int:rid>/summary` | `api_summary` L805 | Resident, meals, daily series, trends, alerts and protein JSON |
| GET | `/capture` | `capture` L1587 | Optional resident_id and leftovers_for → capture page |
| GET | `/capture/table` | `capture_table` L1602 | Saved capture table HTML |
| GET | `/api/captures` | `api_captures` L1606 | Grouped phases, analysis and record state JSON |
| POST | `/api/meals/micronutrient-preview` | `micronutrient_preview` L1622 | Editor food and quantity rows → item and total micronutrient JSON or 400 |
| GET | `/capture/m/<meal_id>/portion-estimate` | `capture_portion_estimate` L1631 | food_id query → rounded grams and method or null grams |
| GET, POST | `/r/<int:rid>/meals/new` | `manual_meal` L1701 | Editor with day and food defaults → new meal |
| GET, POST | `/r/<int:rid>/meals/<int:entry_id>/edit` | `manual_meal` L1702 | Editor for existing resident entry → same meal updated |
| GET, POST | `/capture/m/<meal_id>/manual` | `manual_meal` L1703 | Editor for capture, optional food or draft → linked save or 409 if unassigned button |
| GET | `/capture/m/<meal_id>` | `capture_detail` L1924 | Optional processing or retry → progress or detail HTML |
| GET, POST | `/r/<int:rid>/food-memory` | `resident_food_memory` L1961 | GET references, POST capture_id removes scoped reference and redirects |
| POST | `/capture/m/<meal_id>/confirm-food` | `capture_confirm_food` L1974 | food ID or name, optional estimate=yes with 1–6 legacy names → editor redirect or analysis, 409 if no confirmation due |
| POST | `/capture/m/<meal_id>/record` | `capture_record` L2015 | Default redirects to editor, legacy recording accepts resident, weights or percentage and items |
| POST | `/capture/m/<meal_id>/analyse` | `capture_analyse` L2090 | Reanalyse or requeue eligible failed button job → redirect, conflict 409 |
| POST | `/capture/m/<meal_id>/unrecord` | `capture_unrecord` L2102 | Remove linked intake and memory, preserve photo → detail redirect |
| POST | `/capture/m/<meal_id>/delete` | `capture_delete` L2112 | Delete capture group, linked records and associated button job → capture redirect |
| POST | `/capture/m/<meal_id>/empty/<phase>` | `capture_empty` L2134 | empty=yes sets served or cleared flag, other value clears → detail redirect |
| POST | `/capture/settings` | `capture_settings` L2154 | JSON or form glasses host → runtime host JSON or 400 |
| GET | `/capture/glasses/status` | `glasses_status` L2162 | Historical device status JSON or 502 |
| GET | `/capture/glasses/frame` | `glasses_frame` L2169 | Historical device preview JPEG or 502 |
| POST | `/capture/glasses/burst` | `glasses_burst` L2177 | Burst target → trigger and store historical burst, 201 or 409/502 |
| POST | `/capture/upload` | `capture_upload` L2203 | Multipart target and frames, source=upload or webcam → 201 or 400/409 |
| GET | `/capture/esp32/discovery` | `esp32_discovery_status` L2216 | No-store JSON ip and fresh, 200 even if stale |
| POST | `/capture/esp32/stream` | `esp32_stream` L2257 | JSON ip and optional automatic=true → stream bytes, stale 409, upstream 502/504 |
| POST | `/capture/esp32/still` | `esp32_still` L2276 | JSON ip plus target → fetch still using connected IP, 201 or 400/409/502/504 |
| POST | `/capture/esp32/upload` | `esp32_upload` L2299 | Authenticated raw JPEG → 201 receipt, see Section 11 for errors |
| GET | `/capture/meals/<meal_id>/<phase>/<name>` | `meal_frame` L2378 | Phase and file name → stored frame or 404 |

#### C.1 Active camera server

| Port and method | Path | Purpose |
|---|---|---|
| 80 GET | `/`, `/status` | Embedded camera UI and sensor JSON |
| 80 GET | `/capture`, `/bmp` | Single JPEG or bitmap |
| 81 GET | `/stream` | Multipart MJPEG |
| 80 GET | `/control` | Runtime variable/value control, changes settings |
| 80 GET | `/xclk`, `/reg`, `/greg`, `/pll`, `/resolution` | Low-level clock, register write/read, PLL and sensor window handlers. Some GETs mutate hardware. Avoid during verification. |
| 80 GET and POST | `/wifi/setup` | Normal fallback AP client form with challenge, scan, connect or remove. URL-encoded body 1–399 bytes. |

The older glasses server exposes `/status`, `/capture`, `/trigger`, `/frame` and `/camera`. The earlier rig exposes `/status`, `/weight`, `/tare`, `/calibrate`, `/rotate`, `/home`, `/capture` and `/camera`. Neither API should be assumed present on the active single-photo camera.

The older glasses server uses POST for `/trigger` and `/camera` and GET for status, capture and frame. The rig uses GET for status, weight and capture, and POST for tare, calibration, rotation, home and camera changes. The historical rig README records Arduino CLI 1.3.1 with core 3.3.12, 1,042,155 program bytes and 60,484 global bytes.

<a id="files"></a>
### D. First-party file index

Directory headings supply the path prefix. Each row identifies what enters the module, what it produces and where its result goes. Tests are listed separately. Framework entry points and critical branches are described in the corresponding numbered sections.

#### D.1 Runtime Python

| Path | Main symbols and responsibility |
|---|---|
| `app/app.py` | `create_app`, `initialize_db`, `record_meal`, `dashboard_data`, `analysis_tools`, `analyse_locked`, `process_button_upload`, `manual_meal`, `seed` and Appendix C handlers. Orchestrates requests, SQLite, photos, recognition and rendering. |
| `app/esp32_queue.py` | `journal_upload`, `register`, `recover_registrations`, `assign`, `clear_resident`, `claim`, `renew`, `keep_lease`, `finish` and `retry` turn published JPEG paths into durable SQLite work. |
| `app/esp32_discovery.py` | `authenticate`, `reply_to_peer`, `DiscoveryResponder` and `CameraObservation` turn signed UDP datagrams into a listener reply and expiring address for the UI. |
| `app/meal_catalog.py` | `legacy_catalog`, `indb_catalog`, `custom_catalog`, `custom_food`, `number`, `portion`, `total` and `micronutrient_totals` map files, rows and quantities to sourced nutrients. `backup_database` and `migrate_meal_items` handle earlier schemas. |
| `app/portion_review.py` | `saved_quantity` restores portions or derives historical shares. `quantities` validates repeated editor fields, previous values and optional comparison results. |
| `app/food_memory.py` | `unit`, `similarity`, `remember` and `suggest` handle NumPy vector normalization and scoped SQLite reference matching. |
| `src/food_id.py` | `_load`, `_image`, `crops`, `image_embeddings`, `_text_embeddings`, `embedding_key`, `scores`, `score_summary`, `identify` and `classify_regions` provide model features, diagnostics, legacy labels and region names. |
| `src/food_recognition.py` | `identify_whole` consumes a photo and names via food_id, returns ranked dictionaries and review boolean. |
| `src/plate_items.py` | `top_down`, `plate_view`, `view`, `food_mask`, `items_on_plate`, `items_eaten`, `plate_eaten` and `review_pair` use OpenCV and marker helpers to produce areas or comparison states. |
| `src/marker_portion.py` | `marker_corners` and `food_footprints` map a single reference and background to calibrated regions and image crops. |
| `src/apple_portion.py` | `grams_from_marker` converts a calibrated side silhouette to estimated grams. |
| `src/intake.py` | `Meal`, `meal_intake`, `photo_intake`, `daily_totals`, `trend_g_per_day`, `low_intake_alert`, `protein_eaten`, `most_left` and `protein_gap_alert` map timestamped measurements and items to summaries. |
| `src/glasses_client.py` | `GlassesError`, `status`, `preview`, `wait_burst`, `take_burst`, `check_meal_phase`, `save_meal_phase` and CLI. Historical HTTP burst pull. Phase validation and disk layout remain shared by Flask. |

#### D.2 Browser files under `app/`

| File | Inputs and rendered behavior |
|---|---|
| `templates/base.html` | Shared navigation, stylesheet and page blocks |
| `templates/home.html` | Earlier home markup. Current home redirects. |
| `templates/dashboard.html` | Resident/date controls, pending count and fragment refresh |
| `templates/_dashboard_data.html` | Goals, combined entries, alert and contact rows from day context |
| `templates/records.html` | History filters and refresh script |
| `templates/_records.html` | Tiles, meal and capture tables, pagination, alerts and CSV links |
| `templates/report.html` | Weekly summary and printable view |
| `templates/_chart.html` | SVG served/eaten bars from daily rows |
| `templates/resident_form.html` | Profile fields, contact actions and delete controls |
| `templates/capture.html` | Inline JS including `newMealId`, `startWebcam`, `nextWebcamFrame`, `detectedEsp32`, `stopEsp32`, `refreshCaptures` and `pollResult`. Converts streams or files to capture requests and thumbnails. |
| `templates/_captures.html` | Saved phase groups and links for Capture reloads |
| `templates/capture_detail.html` | Images, review flags, results, actions and embedded editor |
| `templates/analysis_progress.html` | Processing state during asynchronous reanalysis |
| `templates/pending_review.html` | Filtered pending captures and detail links |
| `templates/_capture_food_picker.html` | Earlier confirmation form targeting confirm-food. Active detail uses shared editor. |
| `templates/manual_meal.html` | Standalone editor wrapper with navigation and script |
| `templates/_meal_editor.html` | Catalog data, repeated rows, estimates, draft, confirmation, memory and custom-food forms |
| `templates/_item_nutrition_details.html` | Item and total nutrient disclosure |
| `templates/food_memory.html` | Resident references with links and removal |
| `static/manual_meal.js` | `addRow`, `filter`, `estimatePortion`, `previewWeight`, `recalculate`, `previewMicronutrients` and `submit` coordinate local editing, server previews and JSON saves |
| `static/care.css` | Cards, tables, controls, charts, mobile breakpoints at 760 px and print rules |

#### D.3 Embedded files

In `firmware/AssistVision_Firmware/` unless stated otherwise.

| Source | Interface and role |
|---|---|
| `AssistVision_Firmware.ino` | `setup`, `loop`, `startStation`, `startAccessPoint`, `connectStationNetwork`, `maintainStationConnection`, `captureButtonJpegs` and `uploadButtonJpeg`. Boot, GPIO, camera, task and network orchestration. |
| `board_config.h`, `camera_pins.h` | Board preprocessor selection and GPIO constants passed into camera config |
| `camera_index.h` | Embedded CameraWebServer browser assets served by `app_httpd.cpp` |
| `app_httpd.cpp` | `startCameraServer`, image, status, control and streaming handlers. Sensor/framebuffer to HTTP bytes. Registers optional setup callbacks. |
| `discovery_protocol.h` | `Network`, `Endpoint`, `Responses` and interface choice. Packet sizes, directed broadcast and authenticated response validation independent of Arduino hardware. |
| `server_discovery.h`, `server_discovery.cpp` | `DiscoveryPause`, `discoveryNetworkChanged` and `discoverUploadUrl` bridge network events, PSA authentication and sockets to an upload URL and selected interface. |
| `jpeg_upload.h` | `sendOnce` takes callbacks for readiness, open, write and status, returning the one HTTP outcome. |
| `wifi_credentials.h`, `wifi_credentials.cpp` | `Credentials`, `Networks`, `load`, `validate`, `connectSaved`, `connectAndSave` and `remove` manage versioned Preferences records. |
| `wifi_setup_form.h`, `wifi_setup_form.cpp` | `Form`, `parseForm` and `submit` validate URL-encoded fields and return action outcomes to provisioning. |
| `wifi_provisioning.h`, `wifi_provisioning.cpp` | `active`, `run`, `page`, `submit` and `handleForm` manage AP access, scans, HTML and Station transition. |
| `partitions.csv` | Flash offsets for NVS, OTA data, application, fr and coredump. Does not demonstrate an OTA update workflow. |
| `secrets.example.h` | Template for ignored `secrets.h`. `upload_config.h` is separate and ignored. |
| `LICENSE-APACHE-2.0.txt` | License accompanying adapted Espressif implementation |
| `firmware/configure_esp32_upload.py` | `main` creates shared local config if absent. Optional fixed private IPv4 and port support legacy firmware. |
| `firmware/DISCOVERY.md` | Setup, firewall, packet format, troubleshooting and historical physical checklist |
| `firmware/backup/assistvision_camera_test/` | Ignored earlier `assistvision_camera_test.ino`, `app_httpd.cpp`, `board_config.h`, `camera_index.h`, `camera_pins.h`, `partitions.csv` and `ci.yml` preserve camera test, handlers, assets, board configuration and build metadata. Not active. |
| `firmware/backup/migration-station/` | Local configuration backup. Contents excluded. |

#### D.4 Research code and historical hardware

| Path | Experiment, inputs and outputs |
|---|---|
| `src/calibrate.py` | `GlassesCamera`, `capture` and `solve` turn calibration views into camera intrinsics and distortion via OpenCV. |
| `src/make_aruco.py` | `build_sheet` converts metric layout and print resolution into printable markers and true rendered dimensions. |
| `src/rig_client.py` | `Rig`, `scan`, `meal`, `bench_scale` and `bench_turntable` drive the historical rig HTTP API and write captures or bench observations. |
| `src/depth_metrics.py` | `depth_errors`, median/least-squares scale alignment, `align_disparity_affine` and `plane_depth` compare depth predictions with reference geometry. |
| `src/mono_depth.py` | `MonoDepth` adapts external monocular models to depth or disparity arrays for benchmark drivers. |
| `src/volume.py` | `backproject`, plane fitting and RANSAC, `heightmap`, `fill_holes`, `volume_from_points` and `volume_from_depth` integrate metric geometry. |
| `src/stats.py` | `bootstrap_ci`, `wilson_ci`, `paired_wilcoxon`, `holm` and `bland_altman` quantify uncertainty and agreement. |
| `hardware/firmware/assistvision_rig/assistvision_rig.ino` | Camera, scale and rotation HTTP handlers. `config.h` supplies rig constants, `hx711.h` class HX711 reads the converter, `stepper.h` class Stepper28BYJ controls motion, `secrets.example.h` is a configuration template. |
| `hardware/firmware/assistvision_glasses/assistvision_glasses.ino` | `cameraInit`, `captureBurst`, `handleTrigger` and `handleFrame` implement prior buffered camera API. `config.h` selects board and burst settings. `secrets.example.h` is a separate template. |
| `hardware/glasses/cad/glasses_mount.py` | CadQuery `hook`, `camera_pod_local`, `lid_local` and `battery_pod` generate parts, assembly poses, STEP, STL and `out/parts.json`. |
| `hardware/glasses/render/render_glasses.py` | Blender scene and material helpers turn the proposed frame and pods into presentation renders. |
| `hardware/glasses/tutorial/tutorial.html` | Historical assembly tutorial. Review against the actual board before use. |
| `hardware/README.md`, `hardware/glasses/README.md` | Rig BOM and bench plan, earlier wearable and prototype parts. Their burst instructions predate the current firmware. |

#### D.5 Experiments under `experiments/`

| File | Main operation |
|---|---|
| `prepare_khana.py` | `HashingReader`, `Candidate`, `inspect_image`, `scan_archive` and duplicate grouping generate pilot splits, manifests and exclusions. |
| `evaluate_khana_siglip.py` | `read_inputs`, `observed_identify`, `predict`, `batch_probe` and `results` capture baseline predictions, timing and provenance. |
| `food_descriptions.txt` | Additional descriptions for experimental enhanced prompts only |
| `khana_features.py` | `records`, `picture` and `encode` verify hashes, decode images and cache normalized feature archives. |
| `khana_recognition.py` | `bank`, `references`, `evidence`, `rerank`, `ranking`, `decision` and `recognize` implement the comparison scorer and offline CLI. |
| `khana_compare.py` | `choose` and `thresholds` use stratified five-fold validation, evaluate variants and write selection, confusion and prediction files. |
| `khana_final_test.py` | `frozen_config`, `test_rows`, `compare` and `save_results` verify fingerprints and disjoint splits, resume paired predictions and report metrics. |
| `evaluate_portion_review.py` | `evaluate` reads weighed pairs and returns comparison coverage and error JSON. |
| `hw_analysis.py` | `scale_report`, `turntable_report` and `scans_report` reduce rig bench logs. |
| `n5k_mono_benchmark.py` | `load_masses`, `gt_geometry` and `evaluate_depth` turn RGB/depth and metadata into E1 per-model CSVs. |
| `n5k_analyze.py` | `summarise`, `paired_tests`, `mass_cv`, `figures` and `latex_table` aggregate E1/E2 results. |
| `synth/make_suite.py` | Generates fixed-seed scene specs and `leftovers` variants. |
| `synth/make_glasses_suite.py` | `poses` adapts the scene suite to a simulated head-mounted path. |
| `synth/render_scene.py` | Blender `height_fn` and `food_mesh` build textured geometry, rendered views and exact ground truth. |
| `synth/reconstruct.py` | `prepare_images`, `run_sfm`, `triangulate`, `metric_scale`, `densify_openmvs`, `plate_plane` and `food_volume` reconstruct a scan. |
| `synth/run_suite.py` | `scenes` and `grid` orchestrate reconstruction variants and JSONL run records. |
| `synth/mono_synth.py` | `read_exr`, `masks`, `mat_plane_pnp` and `evaluate` compare monocular inference with known renders. |
| `synth/analyze.py` | `load` and `ci_str` turn E3/E4 logs into statistics and figures. |
| `synth/analyze_meal.py` | `runs` pairs served and cleared reconstructions for E5. |
| `synth/analyze_glasses.py` | `glasses_runs` and `share` compare wearable paths in E6. |
| `synth/analyze_items.py` | `truth`, `boot_median` and `summary` compare centre-frame dish assignments for E7. |

`data/synth_glasses/render_all.sh` invokes Blender, `worker.sh` claims a scene for parallel rendering and `recon_loop.sh` processes completed renders. There are 34 synthetic and 24 glasses spec directories. The generated image and reconstruction intermediates are not all tracked.

#### D.6 Test inventory

| File | Test boundary |
|---|---|
| `app/test_app.py` | Flask endpoints, summaries, profiles, captures, simulated camera, catalog, migration and records |
| `app/test_task9.py` | Review and memory, serving edits, dashboard integration, proxy validation, repeat visits, timeouts and retention |
| `app/test_esp32_upload.py` | HTTP input, file publication, recovery, assignments, lease races, worker outputs and retries |
| `app/test_esp32_discovery.py` and `app/test_capture_esp32_ui.cjs` | Signed packets, replay, expiry and browser navigation via Node and simulated DOM/network |
| `src/test_food_id.py` | Mocked crops, ranking, cap, fallback, color conversion and optional model path |
| `src/test_geometry.py` and `src/test_volume.py` | Standalone synthetic scripts. Run directly to execute their checks. |
| `src/test_glasses_client.py` and `src/test_rig_client.py` | Simulated historical device protocols, file and firmware contract checks |
| `src/test_intake.py` | Weight, volume, trend and alert arithmetic |
| `src/test_plate_items.py` | Drawn masks, left item, clean plate, marker spacing and rejection of empty images and rectangles |
| `experiments/test_khana_recognition.py` | `RecognitionTests` for unsupported labels, group scoring, fallback, ties and uncertainty |
| `firmware/tests/discovery_protocol_test.cpp` | Interface, broadcast, packet and ambiguity assertions |
| `firmware/tests/jpeg_upload_test.cpp` | Partial writes and single-POST handling under failures |
| `firmware/tests/wifi_credentials_test.cpp` | Record validation, migration, five slots, order and storage failure handling |
| `firmware/tests/wifi_setup_form_test.cpp` | AP password and form parsing, challenge and submission outcomes |
| `firmware/tests/fakes/Preferences.h` | In-memory Preferences substitute for host credential and setup assertions |

### E. Experiment and report locator

| Path | What to recover |
|---|---|
| `reports/siglip_audit.md`, `food_recognition_improvement_plan.md` | Original model, legacy pipeline, constraints and proposals |
| `reports/indian_food_dataset_research.md`, `dataset_comparison.csv`, `food_catalog_mapping.csv`, `dataset_selection_plan.md` | Candidate sources, overlap, label mapping, licensing questions and intended pilot |
| `reports/evaluation_protocol.md`, `wearable_camera_data_collection_plan.md` | Historical evaluation and collection plans, separate from executed work |
| `reports/khana_siglip_baseline.md`, `khana_recognition_experiment.md`, `khana_independent_test.md`, `khana_flask_integration.md` | Baseline, variants, frozen test and application evidence |
| `data/khana_local/pilot_v1/` | `summary.json`, `manifest.jsonl`, reference/validation/test lists, `excluded.jsonl` and images |
| `data/khana_local/siglip_baseline_v1/` | Predictions, confusion matrix, batch probe, provenance and metrics |
| `data/khana_local/siglip_4b/` | A–E predictions and confusion CSVs, ablations, restricted comparisons, selected config, reference/validation features and runtime checks |
| `data/khana_local/siglip_task5/` | A/B predictions, confusion, `frozen.json`, `metrics.json`, manifest stamp and 450 pair JSON files |
| `captures/phase3b/benchmark.py` | `switch`, `metrics`, `capture`, `sheet` and `analyse` control temporary settings, capture isolated images and report optical and recognition data. `20261221-200023/` contains attempts, catalog, predictions, regions, summaries and restoration. |
| `captures/phase3c/real.py` | `discover`, `check`, `colour` and `analyse` run physical scene comparisons. See `scenes.csv`, `comparison.md`, `raw-20261221-01/exclude.txt` and `raw-20261221-01-braced/leaf.csv`. |
| `captures/phase3c/dosa-audit-20261225/` | Three PNG model views and `replay.json` with full scores, image measurements and view diagnostics |
| `captures/phase3c/dosa-20261225-01/run.py` | Local controlled sequence runner. Uses `scene.json` and known configuration plans. May change live camera settings. |
| `captures/phase3c/dosa-20261225-01/weights.py` | Offline portion and fallback diagnostics with `ground-truth.json`. See `controlled/recognition.csv`, `portions.csv`, `scene-summary.csv`, per-mode plan/status/restore files, `final.json` and parent `phase3c/controlled-scenes.csv`. |
| `captures/phase3c/verify_vga.py` | `verify_status`, `verify_jpeg` and `stream_frame` check boot evidence without control writes. Two `boot-vga-*` folders. |
| `captures/phase3c/verify_button_vga.py` | `receiver` and bounded temporary Flask verification. See the distinction in Section 19 for `button-vga-20261225-121532`. |
| `results/n5k/` | `gt.csv`, 11 model CSVs, hardware text records and summary CSV/JSON/Markdown |
| `results/n5k/hw_dav2-metric.txt`, `results/n5k/hw_dav2l-zoe.txt`, `results/n5k/hw_depthpro.txt` | Hardware context for research timing. The DA-V2-L/Zoe record specifies an eight-thread CPU VM. `gt.csv` has 507 data rows, standard model CSVs 503 and DepthPro 200. Valid evaluation denominators differ after filtering. |
| `results/synth/` | Main, sparse, scale, sensor, repeat, views, meal and glasses JSONL logs, summary JSON and E3/E5/E6/E7 tables |
| `paper/main.tex`, `sections/`, `tables/`, `refs.bib` | Historical paper, design tradeoffs, E1–E7, limitations, numerical fragments and bibliography. `tier1-camera-geometry.html` is learning material. |
| `paper/figs/src/` | `architecture.dot` and `architecture_glasses.dot` model older systems. `care_flow.dot`, `care_flow_glasses.dot` and `scan_flow.dot` describe historic flows. `wiring.py` draws the earlier wiring illustration via Matplotlib. Rendered PDFs in `paper/figs/` are historical. |

### F. Git timeline and audit trail

[Section 2](#s2) contains the chronological milestone and merge tables. The following compact ledger includes every commit and parent through PR #5, including both sides of the Wi-Fi merge. A root has no parent.

| Commit | Parents | Date | Recorded subject |
| --- | --- | --- | --- |
| 84922ba | — | 2026-12-10 | Initial AssistVision project snapshot |
| bb331bf | 84922ba | 2026-12-10 | Fix webcam capture and verify AssistVision migration |
| c19bd94 | bb331bf | 2026-12-10 | Register physical ESP32 uploads in a persistent queue |
| f9a11a5 | c19bd94 | 2026-12-10 | Process physical ESP32 uploads for recognition and review |
| 17f9963 | f9a11a5 | 2026-12-10 | Complete Task 8.4 dashboard integration and serving weight fallback |
| c7c8827 | 17f9963 | 2026-12-11 | automatic recognition and meal confirmation |
| ae4dd44 | bb331bf c7c8827 | 2026-12-11 | Merge pull request #1 from mohsin-ghub/feature/automatic-food-recognition |
| 5c38bb0 | ae4dd44 | 2026-12-11 | auto ip address identificatio |
| 09ec2d8 | ae4dd44 5c38bb0 | 2026-12-12 | Merge pull request #2 from mohsin-ghub/feature/portable-networking |
| be24144 | 5c38bb0 | 2026-12-12 | Implement persistent Wi-Fi credentials and bidirectional camera discovery |
| 43b32a8 | 09ec2d8 be24144 | 2026-12-12 | Merge pull request #3 from mohsin-ghub/feature/wifi-provisioning |
| 09526b8 | 09ec2d8 | 2026-12-12 | Complete portable networking with automatic AP fallback and Wi-Fi provisioning |
| 4171f20 | 09526b8 43b32a8 | 2026-12-12 | Merge main into Wi-Fi setup resolution |
| a32058b | 43b32a8 4171f20 | 2026-12-12 | Merge pull request #4 from mohsin-ghub/feature/wifi-setup |
| c05782d | a32058b | 2026-12-26 | camera quality changes |
| bc29b14 | a32058b c05782d | 2026-12-26 | Merge pull request #5 from mohsin-ghub/feature/camera-optimization |

### G. Technical glossary

| Term | Meaning here |
|---|---|
| AP / Station | Camera hosts its own local network / camera joins an existing network. |
| DHCP | Automatic address assignment. A new lease can change an IP. |
| HMAC and nonce | A shared-key message check and a fresh request value linking one reply to its probe. |
| MJPEG | A sequence of separately compressed JPEG images in one HTTP response. |
| PSRAM / NVS | External working memory for frames / persistent flash storage for settings. |
| Lease | Time-limited worker ownership that permits recovery after interruption. |
| Embedding and cosine | Numeric representation and directional similarity between two representations. |
| Zero-shot | Score candidate text without fitting a new classifier to project labels. |
| Margin and abstention | Lead over the runner-up and decision to ask for review. |
| Coverage | Fraction receiving a result under a stated acceptance rule. Always specify the denominator. |
| MAE / APE | Mean absolute error in the original unit / absolute error divided by positive ground truth, expressed as a percentage. |
| Percentage point | Arithmetic difference between percentages. Distinct from relative percent change. |
| ArUco and homography | Coded visual marker and a transformation between planes. |
| Lab and morphology | Color representation separating lightness and chromatic axes, and neighborhood operations that clean binary masks. |
| SfM / MVS | Structure from motion estimates cameras and sparse geometry. Multi-view stereo uses overlapping views for denser geometry. |
| Ground truth | Independently supplied reference, such as a scale reading or known synthetic mesh volume. A fallback is never ground truth. |

### H. Unrecoverable information and final coverage review

Exact dates and individual author history before the standalone snapshot, original 31/32 predictions, complete raw research scenes, independent clinical outcomes, physical serial transcripts for every owner report and a validated per-food mass calibration corpus were unavailable. Runtime presence does not prove public redistribution rights. This audit deliberately excludes credentials and resident details.

| Area inspected | Evidence inspected | Coverage | Missing information and reason |
|---|---|---|---|
| Scope and chronology | Owner instructions, root notes, README, status, research paper and local history | Current decisions and historical alternatives identified | Original upstream history absent locally |
| Application and UI | Runtime modules, decorators, templates, scripts, CSS and tests | Endpoint and source inventories with workflows and failure paths | No new live browser or hardware session during documentation |
| Storage | Read-only SQLite schema, migration code, queue, phase structure | Tables, constraints, logical joins and recovery recorded | Operational rows intentionally excluded |
| AI and catalog | Cache config, tensor shapes, CSVs, manifests, predictions and reports | Model, preprocessing, thresholds, 61 labels and 1,006 INDB codes checked | No new inference benchmark or evidence of fine-tuning |
| Geometry and nutrition | Portion helpers, editor, intake calculations and saved JPEG replay | Formulas, failures, route differences and policy documented | Independent weighed validation absent |
| Earlier experiments | Depth and synthetic outputs, E1–E7 tables, diagram sources | Research results isolated from deployed metrics | Full raw datasets and render environment absent |
| Embedded and LAN | Active and legacy sketches, helpers, tests, guides and local boot files | Boot, pins, settings, AP, Station, discovery, upload and recovery described | Exact programmer details and endurance evidence incomplete |
| Latest milestone | Two boot folders, isolated preview/DB, owner confirmation | Phase 1 completed including power cycle and physical press | Specific 8,800-byte transaction retained as owner evidence |
| Regression | Isolated pytest, geometry, volume, plate replay and C++ tests | Software checks distinguished from physical results | Physical checks were already complete |
| Reproduction and Git | Manifests, setup scripts, ignores, branch graph, reflog, diffs and GitHub PR metadata | Setup, local assets and implementation history through PR #5 | Later release commits can be inspected with Git |
| Completion | Owner priorities and actual implementation | Ordered mandatory work and Phase 2 entry point | Final wearable measurements await assembly and validation |

**Handover conclusion.** The local evidence supports continuing directly with the plate and mask failure. The transport milestone is complete. The central unanswered question is how often a correct food name and a trustworthy image-derived quantity can be delivered together on independent meals.
