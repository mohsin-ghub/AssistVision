# Wearable food data collection plan

Task 2 design for AssistVision. No device capture or dataset collection was performed.

## Capture setup and roles

- Use the ESP32-CAM prototype and record the actual sensor identifier, firmware and board revision, JPEG dimensions and quality, power mode, time and burst ID. The current sketch defaults to a 13-frame burst at a nominal 350 ms interval. Bench-check lens orientation, focus distance and transfer quality before collecting evaluation sessions. [Prototype guide](../hardware/glasses/README.md#esp32-cam-prototype)
- Run the first pilot with a fixed mount and repeat the usable setup with the wearable mount. Use the local host and the firmware HTTP pull path. The existing CLI can arm and wait for a button press. Its saves can be directed to a separate study root outside the live meals tree. Work with a separate study manifest and leave the live SQLite database outside the collection path. Log whether frames were retrieved from the same burst and whether any are missing. [Host client](../src/glasses_client.py)
- Assign capture and ground truth independently. A recorder enters recipe and preparation notes at serving. A second annotator checks the list of visible foods and region boundaries without model predictions. Resolve disagreements into explicit labels such as confirmed, uncertain or occluded. Photograph food and the meal setup while minimizing bystanders and reading material. Document consent and collection permissions before any participant recording. Store consent information separately from images and labels.

## Coverage

| Scene family | What to record |
|---|---|
| Single dishes | Cover the final pilot taxonomy with differing preparations, servings, plate sizes and camera distances. Include close classes in comparable conditions, such as plain rice, curd rice and lemon rice. |
| Mixed plates/thali | Use independently prepared servings with one or more bowls, touching dishes, small sides, occlusion and items on reflective steel. Include dishes that dominate the frame and small visible portions such as chutney and sambar. |
| Served and cleared | Assign both phases to one meal and retain the link in the manifest. Log partial consumption or removal and any plate replacement. If evaluating portions, record optional tared scale measurements separately while keeping recognition labels independent. |
| Hard and unknown cases | Include empty plates, cutlery, water, packaging, phone screens, unfamiliar foods, partial frames, blur and glare. Mark known-but-poor-quality images separately from true unknown classes. |
| Lighting and motion | Include useful indoor lighting, side lighting, low light, perspective, naturally occurring hand or utensil occlusion, and slow realistic head motion. Record distance and orientation bands. |

## Pilot and locked sets

Use an initial **10–15-session setup pilot** to estimate frame retention, image size, achieved distances and annotation effort. These are planning targets. Then aim for a locked device evaluation of **5–10 independent meal sessions per selected dish**, plus **25–40 mixed-plate** and **25–40 unknown or non-food sessions**, resources permitting. Repeated frames are observations within a session. Count distinct servings, not frames, when reporting sample size. Keep any wearable images used for adaptation or tuning in distinct sessions from the device test set.

For each burst keep the raw JPEGs and phase metadata plus a separate manifest. Record the selected center and sharpness-ranked frame IDs after the test plan is frozen. For the annotated subset, use plate and dish bounding boxes or visible masks. The ground-truth labels reference the canonical food key, carry a stable region ID and mark overlap/occlusion independently of the recognition outcome.

## Collection verification

- Review focus, frame completeness, readable metadata, label agreement and raw JPEG visibility before sealing a batch. Log recoverable transfer errors and unusable frames; include their rates in the report.
- Keep all frames from the same preparation and camera burst in one split. Keep paired served/cleared sessions together. Assign the whole device test to evaluation-only storage with a versioned manifest and SHA-256 checksums.
- Keep raw footage on approved local storage. Blur or remove unrelated identifying material in any approved shareable derivative. Preserve originals for repeatable analysis under the collection permissions, and record retention and deletion rules before collection.
- Calculate storage from the pilot. As an illustrative planning case, 200 bursts × 13 frames × 0.25 MB per JPEG is about **650 MB** for images before backups. A paired served/cleared study can need up to twice the image volume if every meal has two bursts. Actual sizes depend on scene texture and camera configuration.

See the [evaluation protocol](evaluation_protocol.md) for partition rules and metrics.
