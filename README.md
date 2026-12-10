# Vision Assist — metric food volume estimation from multi-view images

Estimating the mass of served food from images, with metric scale recovered from
multi-view reconstruction and validated against gravimetric ground truth.

> **Status: in progress.** Hardware rig designed and firmware compiled; physical
> measurements pending. Target: arXiv preprint and a workshop submission.
> Paper: `paper/main.pdf` (built from `paper/main.tex`).

## Quick start (app)

Run `run_app.bat` on Windows or `./run_app.sh` on macOS/Linux. On first start,
the dashboard creates a default profile if one does not exist. Pass `--seed`
to create one fictional demo resident with 14 days of sample meals. App data
lives in `app/care.db` and `data/meals/`; open the Records page at `/records`.

To restart an existing Windows setup from PowerShell, run this from the
repository root:

```powershell
& .\.venv\Scripts\python.exe app\app.py
```

Flask and SigLIP run in the same Python environment. If the Capture page
reports a missing SentencePiece library, stop Flask, install the food
requirements into the environment above, then restart:

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements-food.txt
```

Open the saved capture and select **Analyse again** to retry it.

**Results so far (no physical-rig numbers yet).** Synthetic = Blender scenes with exact
mesh volume; Nutrition5k = volume relative to RealSense sensor depth (not true food volume).

| Finding | Number | Source |
|---|---|---|
| Dense 24-view MVS, 16 textured-food scenes | 4.6 % median abs. error [2.0, 6.1], 13/16 within 10 % | Synthetic |
| Sparse SfM only, 22 scenes | 91.3 % median error | Synthetic |
| Textureless food on white ceramic, 4 scenes | 45.1 % median error | Synthetic |
| Views per scan: 6 / 8 / 12 / 16 / 24 | 91.6 / 71.4 / 3.3 / 1.6 / 4.2 % | Synthetic, 60 runs |
| OpenCV JPEG quality 10 (any resolution) | 73–90 % error; 800×600 lossless is 3.2 % | Synthetic, 72 runs |
| Best deployable monocular model (ZoeDepth-NYU, table-scale anchor) | 44.1 % median volume error | Nutrition5k, 498 dishes |
| Relative models, table anchor (5 models) | 88.4–99.4 % | Nutrition5k |
| Oracle upper bound (DA-V2-L) | 25.9 % | Nutrition5k |
| Sensor-depth volume → grams vs predicting the mean mass | 68.2 % vs 52.0 % median error | Nutrition5k |

Reproduce: `experiments/n5k_mono_benchmark.py` + `experiments/n5k_analyze.py` (Nutrition5k),
`experiments/synth/run_suite.py --exp {main,sparse,views,sensor,scale,repeat}` +
`experiments/synth/analyze.py` (synthetic). Timings are CPU timings on 8-vCPU cloud VMs.

## The problem

Nutrition estimation from images needs portion size in grams, and portion size
needs volume. A single image cannot supply it: perspective projection discards
scale, so a small plate held close and a large plate held far away are pixel-wise
identical. Metric scale must be injected from outside the image.

This project injects it two ways and compares them:

1. **Multi-view path.** Photographs orbiting the plate → COLMAP structure-from-motion
   and dense MVS → point cloud scaled by a printed ArUco marker of known size →
   volume by integrating above the fitted table plane.
2. **Single-view path.** Off-the-shelf monocular depth on one frame → back-projection
   → the same volume integral.

Every plate is weighed on a kitchen scale, so both paths are scored against real
grams rather than against each other.

## Contribution

A small multi-view food dataset with **gravimetric ground truth** and metric scale,
plus a benchmark of how single-view depth estimation degrades relative to multi-view
reconstruction — including on specular metal serveware common in Indian homes, which
is a known-hard case for classical MVS.

## Layout

```
src/         calibration, marker generation, reconstruction, evaluation
captures/    raw images, by camera and session (git-ignored)
data/        printable assets, ground-truth logs, dataset manifests
results/     error tables, figures
paper/       manuscript
NOTES.md     lab notebook -- every run, every number
STUDY.md     the learning path this project is built on
```

## Setup

```bash
pip install -r requirements.txt
```

Generate and print the scale reference (print at **100% / actual size**, never
"fit to page"):

```bash
python src/make_aruco.py --marker-mm 50 --out data/aruco_sheet.png
```

Calibrate a camera:

```bash
python src/calibrate.py capture --out captures/laptop
python src/calibrate.py solve --images captures/laptop --squares 25.0 --preview
```

## Meal-intake monitoring for older adults

The companion app (`app/`) records a meal with one **Capture & analyse** press:
it identifies the food, estimates grams and nutrition, then adds a detailed entry
to the dashboard. A leftovers photo is optional and updates that same entry.
Quantity is measured with the printed marker mat when available, estimated from
the outline of an assumed 25 cm plate otherwise. When an image estimate is
unavailable, the app uses the food's typical catalog serving when available.
Nutrition is calculated from the editable,
approximate per-100-g values in `data/foods.csv`. The dashboard also shows a meal
log, progress toward daily calorie, protein, carb and fat goals (set them under
**Profile & goals**), low-intake alerts and a printable weekly report. Meals saved
by older versions get calories, carbs and fat filled in from `data/foods.csv`.

    python app/app.py --seed      # one fictional demo resident on http://localhost:5000
    python app/app.py --seed --glasses 192.168.1.42   # glasses IP from the serial monitor

**Live camera feed:** open http://localhost:5000/capture (the "Capture" link at the top).
It shows the camera glasses' live view (pulled from the glasses' `/capture` endpoint
through the app) or, on the second tab, this computer's webcam. Press **Capture & analyse**
once when the meal is served; the 13-frame burst is saved to
`data/meals/<meal id>/served/`, analysed, and recorded automatically. The meal id uses
local time, so multiple entries can be captured in one day. Use **Add leftovers photo
(optional)** after the meal to update intake on the same entry. The "Saved captures" table
lists each burst; each entry has a page with its photos and nutrition. The webcam only works
when the page is opened as `http://localhost:5000` (or over HTTPS); browsers block
cameras on plain-HTTP LAN addresses. The glasses address can also be changed on the page.

**Automatic food identification:** the cached SigLIP model downloads about 800 MB
on first use and runs offline afterwards. Quantity is measured with the printed marker
mat when present; otherwise it is estimated from the plate outline assuming a 25 cm plate.
If an image estimate fails, the app uses a typical catalog serving and labels it accordingly. Pending Review is used for
captures whose food needs confirmation or whose records are incomplete. Nutrition is estimated from
per-100 g values in the editable, approximate `data/foods.csv` catalog. In a test of 32
single-dish photos, 31 were correct top-1; thali and other multi-item photos are less
reliable, and a carer can correct the result with **Undo record**.

### Estimate food weight without a plate

1. Print the [ArUco sheet](data/aruco_sheet.png) at 210 mm image width on A4.
   Verify that the black square marked **ID 3** is 50 mm wide, then cut it out
   with a small white border.
2. Lay the marker flat beside the food on a clean, plain surface that contrasts
   with the food. Keep portions separate, keep the marker clear of the food,
   and keep the other markers out of the photo.
3. Photograph straight down with the entire marker and all food visible. Upload
   the photo in Capture. Low-confidence food labels and incomplete estimates
   go to Pending Review.

The app converts visible area to grams using each food's `g_per_cm2` value.
It can estimate separate portions when it recognizes every food and can distinguish
their outlines. Hidden food, stacked portions and varying thickness affect the
result. Use the same setup in both photos to estimate the remaining share of one
food. Foods without a conversion or a usable outline use a typical serving if
the catalog provides one.

### Alternative side view for a whole apple

1. Print the [ArUco sheet](data/aruco_sheet.png) at 210 mm image width on A4.
   Verify that the black square marked **ID 2** is 50 mm wide, then cut it out
   with a white border.
2. Put one whole apple against a plain, light background. Stand the marker upright
   just beside the apple, at the same distance from the camera as the apple's center.
   Keep the other markers out of the photo.
3. Photograph both from the side, facing the marker squarely, with the entire apple
   visible and a gap between the apple and the marker. Upload the photo in Capture.

The app estimates volume from the apple's silhouette and uses a published mean
apple density of 0.808 g/cm³. Shape, density and placement affect the estimate.
Use a scale when you need measured grams. [Apple density study](https://doi.org/10.1080/10942912.2013.831444)

Foods with an empty `g_per_cm2` field use the typical serving unless you enter a measured weight. Dragon
fruit's nutrition uses a 100 g reference portion for raw edible flesh
from the [Brazilian Food Composition Table](https://tbca.net.br/base-dados-en/int_statistical_composition.php?cod_produto=BRC0225C).

Prototype only: alerts are recorded, not sent; no clinical or user study has been run.
E5 (`experiments/synth/run_suite.py --exp meal`, `analyze_meal.py`) measures eaten volume
on 12 synthetic partly eaten plates.

## Camera glasses (current capture design)

The prototype uses an ESP32-CAM kit with its included camera, the required
ESP32-CAM-MB programmer, a protected USB Type-C TP4056 charger, an MT3608
boost converter, a flat 3.7 V 400–600 mAh LiPo, a 6 × 6 mm button, thin wires,
heat-shrink and foam tape. See the [prototype build guide](hardware/glasses/README.md#esp32-cam-prototype).
The [paper design](paper/main.tex) specifies the Seeed XIAO ESP32S3 Sense and its clip-on CAD.
The carer presses once at serving while turning across the plate for a 13-frame burst.
An optional second burst after the meal captures leftovers and updates the existing
entry. The host stores each phase with the same meal id (`src/glasses_client.py`,
`python src/test_glasses_client.py`); quantity and nutrition are estimated by the app.

### Which dish was left, and the protein gap

The optional leftovers photo also estimates how much of each identified food remains
(`src/plate_items.py`): food pixels are split by colour and position and each dish's
eaten share is `1 - (A_left / A_served)^1.5`. The app updates the same meal's eaten
percentages, remaining grams and nutrition totals. `/api/meals` also accepts an optional
`items` list (`name`, `protein_g` per portion, `eaten_pct`). The app adds up protein per
day and, after 3 days under
1.0 g/kg body weight (PROT-AGE), alerts family and doctor with the dish most
often left, or says the menu itself is short when nearly everything was eaten.
E7 (`python experiments/synth/analyze_items.py`, `python src/test_plate_items.py`)
tests the split on the E6 renders. No extra hardware.

Status: firmware compiles; nothing has been printed, flashed or worn yet.

## Hardware capture rig (earlier design)

`hardware/` holds an ESP32-S3 + OV2640 rig: stepper turntable, HX711 load cell
under the plate, printed ArUco mat. One scan returns N views plus the plate's
weighed mass. Firmware, wiring, BOM, power budget and the bench-test protocol
are in [`hardware/README.md`](hardware/README.md); the host client is
`src/rig_client.py` (tested against a fake firmware: `python src/test_rig_client.py`).

```bash
python src/rig_client.py scan --views 24 --out captures/rig/plate_001 --label "rice, steel thali"
```

## Experiments

Every number in the paper comes from one of four evidence sources, labelled as such:
**Nutrition5k** (public real RGB-D), **synthetic** (Blender renders with exact
mesh volume), **VM** (CPU timings on the dev VM, not the ESP32) and
**physical** (rig bench tests -- empty until the rig is built and measured).

| ID | What | Command |
|---|---|---|
| E1/E2 | 11 monocular depth models vs RealSense depth and weighed mass, Nutrition5k depth test split (507 dishes); raw / anchor / oracle protocols | `python experiments/n5k_mono_benchmark.py --models all` then `python experiments/n5k_analyze.py` |
| E3 | Dense MVS (COLMAP + OpenMVS) vs sparse SfM vs monocular depth on exact-volume scenes | `bash data/synth/render_all.sh`, `python experiments/synth/run_suite.py --exp main`, `python experiments/synth/mono_synth.py` |
| E4 | Ablations: views, resolution x JPEG, marker-scale error, plate material, run-to-run repeat | `python experiments/synth/run_suite.py --exp views\|sensor\|scale\|sparse\|repeat`, then `python experiments/synth/analyze.py` |
| HW | Load-cell linearity/repeatability/drift, turntable error, scan time | `python src/rig_client.py bench-scale ...`, `python experiments/hw_analysis.py` |

Unit tests: `python src/test_volume.py`, `python src/test_geometry.py`, `python src/test_rig_client.py`.

The manuscript is `paper/main.tex` (`cd paper && latexmk -pdf main.tex`).

## Compute

Everything runs on CPU. Dense MVS uses the OpenMVS Docker image
(`openmvs/openmvs-ubuntu`), monocular models load through Hugging Face
`transformers`; Depth Pro (~30 s/image on CPU) is run on a fixed random subset
of 200 dishes.

## Data and licences

Public benchmark evaluation uses [Nutrition5k](https://github.com/google-research-datasets/Nutrition5k)
(CC-BY-4.0). Captured data in this repository contains food on tables only — no
human subjects and no identifiable bystanders.


## Repository provenance

AssistVision continues from the work of the original project contributors in
[Blazikener/AssistVision](https://github.com/Blazikener/AssistVision/tree/94137ac30baf65afc8c4f11fb01d2195f8262795).
The original repository records the commit history and contributors for that
snapshot. Espressif's copyright notice remains in the adapted CameraWebServer
code under `firmware/AssistVision_Firmware/`, alongside the Apache 2.0 license
for that code.
