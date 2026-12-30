# AssistVision project status

## 25 December 2026 · Phase 3C · VGA firmware uploaded and initial live checks passed

- The owner selected VGA as a starting point for detail and latency. The single controlled dosa scene did not establish a recognition advantage. The active sketch now requests VGA on each boot with JPEG quality 10, OV3660 brightness +1, saturation and contrast 0, sharpness +1, and automatic exposure, gain and white balance. XCLK stays at 20 MHz and the LED defaults to zero. PSRAM retains two larger buffers for runtime resolution controls. The DRAM path requests one VGA buffer. Serial startup reports the camera setup result and buffer mode.
- Reviewed the firmware diff. Automatic Wi-Fi and AP fallback, discovery, uploads, button task and camera handlers are unchanged. Arduino CLI 1.6.0 with ESP32 core 4.0.0 compiled the normal AI Thinker target using a temporary copy with placeholder credentials. Flash used 1,266,871 bytes and globals used 74,460 bytes. Across two pytest invocations 137 tests and 16 subtests passed with the existing test_rows return-value warning. Four C++ host tests passed.
- The owner uploaded the sketch and reported successful PSRAM initialization with two buffers and Station connection. With Flask stopped, `captures/phase3c/verify_vga.py` authenticated camera discovery and verified the target settings before and after capture. All five HTTP stills and three distinct MJPEG preview frames decoded at 640×480. Median HTTP still latency was 207.4 ms (190.9–307.3 ms). Local evidence is in `captures/phase3c/boot-vga-20261225-121040/`. No sensor controls were written.
- After the owner reported a full USB disconnect and reconnect, authenticated discovery found the camera again in Station mode. All named settings matched across both runs, before and after capture. Five more stills and three distinct preview frames decoded at 640×480. Median HTTP still latency was 192.3 ms (182.4–201.2 ms). Evidence is in `captures/phase3c/boot-vga-20261225-121441/`. A separate isolated Flask test also discovered the camera and decoded a 640×480 frame through its automatic preview route.
- **Phase 3C Phase 1 complete.** After the initial checks, the owner confirmed one physical button press produced one 640×480 JPEG (8,800 bytes), one authenticated wireless upload, HTTP 201 and successful background processing. The isolated preview artifact is separate from the owner-confirmed upload. Browser rendering, AP operation on this build and long-term memory stability were outside this check. Do not use the previous QVGA benchmark restoration routine for VGA boot checks.
- **Next development task — Phase 2, plate detection and food segmentation.** Begin offline with the existing controlled dosa photographs. Preserve image-first estimation, automatic standard-serving fallback, optional corrections and current route-specific consumption behavior. See the [project handover](COMPLETE_PROJECT_CONTEXT.md#s25).

## 25 December 2026 · Task 3, Phase 3C · First controlled dosa comparison

- The December 21 screen and raw cabbage experiments did not establish supported-food recognition accuracy. The stable cabbage runs verified restoration of the original QVGA settings. No permanent firmware change was selected.
- The December 25 dosa investigation reproduced one review, one correct acceptance and one incorrect appam acceptance across three QVGA views of one reported 55 g portion. Plate detection failed on all three. The 100 g dosa result came from the catalog serving. The saved records identify the still route. An isolated button-worker replay reproduced the decisions, but the original physical-button transfer remains unverified.
- Authenticated discovery succeeded on retry. One folded 45 g dosa on a roughly 27 cm floral plate produced 15 valid HTTP stills. Five repeats per configuration measure variation within one scene. QVGA at saturation −2 produced 2 correct automatic decisions, 2 incorrect appam acceptances and 1 review. VGA at saturation 0 produced 0, 2 and 3 respectively. SVGA at saturation 0 produced 0, 4 and 1. Dosa appeared in the top two throughout.
- Plate detection failed on all frames. The largest external contour joined the plate to the patterned background. Offline replay would use a 100 g serving for both accepted dosa predictions and 80 g for eight appam errors. No image-derived weights were available. All three restorations and final baseline status verified. Physical uploads, heap stability and Dashboard timing were not measured. No firmware selection yet. Next isolate background with a plain matte surface, then test independent portions. Local evidence is in `captures/phase3c/dosa-20261225-01/controlled/`.
- **Known limitation deferred by project owner.** The still-capture workflow can record a serving as fully consumed and include it in daily nutrients. Repeated test shots can count as separate meals. The button worker can keep a served estimate unconfirmed. Preserve these policies and optional per-meal corrections for now. Keep benchmark captures outside production meal storage.

## Task 7 Extension — Portable Networking complete

- **Essential functionality physically verified by the project owner.** The normal firmware operated automatically in Station and AP modes and fell back to `AssistVision_CAM` when saved networks were unavailable. The owner added home Wi-Fi through `/wifi/setup` without reflashing. The camera saved both home Wi-Fi and mobile hotspot credentials and switched automatically between the two saved networks.
- Bidirectional authenticated discovery, automatic camera address detection, live preview, manual still capture, physical-button JPEG uploads, and Dashboard integration worked in Station and AP modes. The owner completed three repeated AP-mode captures and successfully reconnected the preview.
- Testing encountered intermittent loose jumper connections and a temporary network connectivity failure. Hardware integration will address jumper connection stability.
- **Latest automated verification.** The full offline suite passed 137 tests and 16 subtests with the existing experiment warning. All four C++ host tests passed.
- **Deferred and unverified on hardware.** Deliberate laptop and ESP32 IP changes, the initial `secrets.h` credential save on a clean NVS installation, preferred-network selection on a controlled boot with both networks available, and a hardware run of the separate forced AP build. AP checks still deferred include leaving the AP idle beyond five minutes, restoring a saved network during an active AP preview, and stopping and restarting Flask while in AP mode. Provisioning checks still deferred include scan coverage, manual entry of an SSID absent from the scan, rejection of incorrect credentials with a subsequent successful AP upload, and the five-network capacity and removal workflow. A controlled interrupted-upload recovery check, extended simultaneous streaming and uploads, and held-button behavior during uploads also remain deferred.

**Next task** — Task 3 — Camera Quality and Recognition Accuracy Optimization.

## 11 December 2026 · Unified Dashboard meals complete

- The Dashboard lists served estimates and confirmed meals together, newest first, under **Today's Meals** or **Meals** for a historical date. Each card shows its consumption status, photo when available, weight, and nutrition. Confirming a capture keeps its card and changes its action from **Review entry** to **Edit entry**. Standalone meals can also be edited in place.
- Pending Review still holds captures that need identification or quantities. The unified list uses the same confirmed meal rows for daily totals as before. An isolated Chrome check confirmed that automatic refresh replaces a served estimate with exactly one confirmed card.
- The offline suite passed 131 tests and 16 subtests with one existing experiment warning. Dashboard regressions cover chronologically mixed entries, confirmation and repeat submissions, date filtering, standalone edits, accurate confirmed intake, and visibility after reopening the same database in a new Flask app.
- The 11 December totals reconcile to eight distinct saved meal items: 8,257.04 kcal, 777.91 g fat, 76.24 g protein, and 241.94 g carbohydrates before rounding. Two confirmed servings account for 6,875.86 kcal and 729.82 g fat. INDB ASC247 contributed 2,327.95 kcal and 243.49 g fat at 353.5 g. ASC248 contributed 4,547.90 kcal and 486.32 g fat at 697.8 g. AssistVision derives the serving weights from the source's per-serving and per-100-g energy values, rounds weight to 0.1 g, and scales the per-100-g nutrients. The outliers are present in the published serving values. The audit found one saved item per meal and left the source data and live records intact. [ASC247 source](https://www.anuvaad.org.in/nutrition-fact/fried-fish-indian-style-tali-hui-machli/) · [ASC248 source](https://www.anuvaad.org.in/nutrition-fact/fried-fish-and-chips-english-style-tali-hui-machli-aur-chips/)

## Task 7 Extension · Phase 1 · Automatic Flask server discovery

- Implemented authenticated UDP discovery on `feature/portable-networking`. The Station firmware discovers the current Flask IPv4 address and HTTP port on UDP 45831. The normal Flask command starts the responder with the HTTP listener. The existing upload token authenticates discovery with a fresh HMAC-SHA256 challenge and still authenticates the one JPEG POST per button press.
- The firmware checks the reply's signed address against its UDP source, rejects ambiguous results, and probes again before each upload. It backs off while Flask is unavailable and leaves failed photos out of subsequent uploads. Camera settings and the Task 8 recognition and confirmation pipeline are preserved.
- The full offline suite passed 129 tests and 16 subtests with one existing experiment warning. The host C++ test passed response validation and ambiguity checks. A same-host Windows LAN broadcast reached Flask started with a dynamically allocated HTTP port. The signed reply advertised that port, unauthenticated upload returned HTTP 401, and authenticated upload returned HTTP 201 and queued one original JPEG for resident 42 in a temporary database.
- The AI Thinker target `esp32:esp32:esp32cam` compiled with Arduino CLI 1.6.0 and ESP32 core 4.0.0 using build-only placeholder credentials. The build used 1,251,827 bytes of program storage (39%) and 74,428 bytes of global RAM (22%). The firmware uses the core's PSA HMAC API.
- **Physical discovery verified on home Wi-Fi and mobile hotspot.** The project owner confirmed that the ESP32-CAM successfully discovered and authenticated the Flask server in Station mode on both networks.
- Mobile hotspot discovery initially failed because Windows classified the hotspot connection as Public. Changing the trusted personal hotspot connection to Private resolved discovery. The existing Windows Firewall rules apply only to the Private profile and restrict remote addresses to the local subnet.
- **Explicit laptop IP-change verification deferred at the project owner's request.** The step to change the laptop's DHCP address on the same subnet and confirm rediscovery and an HTTP 201 upload with the same firmware and configuration remains unverified. The [discovery guide](firmware/DISCOVERY.md) documents one-time firmware upload, Windows Firewall settings, the wire format, and physical verification.

## Task 7E.2 Phase 2A — Persistent Wi-Fi Credential Storage

- **Implemented on `feature/wifi-provisioning`.** Station startup reads one versioned record from the ESP32 Preferences `assistvision` namespace. The record stores the network name and password together. Missing, incomplete, unreadable, or invalid records use the initial `secrets.h` fallback. The fallback is saved only after Station mode receives an IP address. A valid saved record is used without rewriting it, and a failed connection leaves the stored record alone. Station mode uses RAM-only Wi-Fi driver configuration to avoid implicit credential writes. The module's clear function removes only its own record and has no runtime caller in this phase.
- Station boot diagnostics report the credential source, storage outcome, connected SSID, and IP address without printing passwords or authentication tokens. Phase 2A originally supported one saved Wi-Fi network. Later networking phases are described below. The existing AP mode remains available through the compile-time setting.
- **Automated verification.** The full offline Python suite passed 131 tests and 16 subtests with the existing experiment warning. The Wi-Fi credential and discovery protocol C++ host tests passed. The credential tests exercise validation limits, missing and malformed records, failed reads and writes, read-only loads, open networks, and removal of only the credential record.
- **Firmware compilation.** Arduino CLI 1.6.0 with ESP32 core 4.0.0 compiled both modes for the AI Thinker `esp32:esp32:esp32cam` board using temporary sketches and build-only placeholders. Station used 1,254,511 bytes of flash (39%) and 74,428 bytes of global RAM (22%). AP used 1,055,783 bytes of flash (33%) and 60,708 bytes of global RAM (18%). No firmware was uploaded.
- **Physically verified by the project owner.** Saved Wi-Fi credentials survived power loss and remained intact while Wi-Fi was temporarily unavailable. Station diagnostics reported the connected SSID.

## Task 7E.2 Phase 2B — Multiple Wi-Fi Credential Storage

- **Implemented on `feature/wifi-setup`.** The ESP32 Preferences module stores up to five unique SSIDs in one versioned NVS record. It can read the Phase 2A record directly and rewrites it in the new format after connecting with the existing credentials. A failed migration write leaves the previous record available. The module can add, update, and remove individual networks. Additions and password updates require a successful connection with the supplied credentials. A full list rejects a new SSID without eviction.
- **Station selection.** A background task tries saved networks in most-recently-connected order, with a 12-second connection window per candidate. After an unsuccessful pass it waits five seconds before trying again. It leaves a healthy connection alone and resumes selection after a disconnect. The initial `secrets.h` fallback is used when there are no usable saved networks and is written only after a successful connection. When a list is readable but invalid, the fallback can connect without replacing it. Serial reports the connection and storage outcome, the associated SSID, and the IP address without printing passwords or authentication tokens.
- **Automated verification.** The full offline suite passed 134 tests and 16 subtests with the existing experiment warning. The credential and discovery C++ host tests passed. Credential coverage includes legacy migration, multiple saved networks, capacity, duplicate prevention, validation before an update, failed reads and writes, individual removal, and connection order and promotion.
- **Firmware compilation.** Arduino CLI 1.6.0 and ESP32 core 4.0.0 compiled the AI Thinker `esp32:esp32:esp32cam` target with build-only placeholders. Station used 1,255,647 bytes of flash (39%) and 74,428 bytes of global RAM (22%). AP used 1,055,783 bytes of flash (33%) and 60,708 bytes of global RAM (18%). The Station worker also reserves a 6,144-byte runtime stack. No firmware was uploaded.
- **Physically verified by the project owner.** Phase 2B connected using existing credentials after the firmware upgrade and after a power cycle.
- **Physically verified by the project owner.** Both home Wi-Fi and mobile hotspot credentials persisted, and the camera switched automatically between those two saved networks. The clean-NVS initial fallback save remains deferred.

## Task 7E.2 Phase 2C — Unified camera AP and Wi-Fi provisioning

- **Implemented on `feature/wifi-setup`.** The normal build attempts saved networks in the existing bounded Station order. When that pass fails, or the initial fallback fails on a board without usable saved credentials, it starts the existing password-protected `AssistVision_CAM` AP using `apPassword` in the local Git-ignored `secrets.h`. The camera stays in offline AP mode until a restart or a successful user-initiated Wi-Fi setup. A saved network becoming available does not interrupt the AP session.
- The camera UI remains at `http://192.168.4.1`, with Wi-Fi setup at `http://192.168.4.1/wifi/setup` on the same CameraWebServer listener. Setup retains compatible network scans, manual SSID entry, validation before save, and explicit removal at the five-network limit. It checks that the client is on the camera AP and keeps credentials out of responses and logs. Station is enabled temporarily for a user-requested scan or validation. Failed validation or saving returns to AP-only operation. A validated and saved connection can take over in Station mode, where authenticated discovery and physical uploads resume. The compile-time forced AP option remains available for camera testing.
- **Automated verification.** The full offline suite passed 134 tests and 16 subtests with the existing experiment warning. All three C++ host tests passed, covering AP password validation, provisioning and credential storage, and the discovery protocol.
- **Firmware compilation.** Arduino CLI 1.6.0 and ESP32 core 4.0.0 built both configurations for `esp32:esp32:esp32cam` using build-only placeholders. The normal build used 1,265,399 bytes of flash (40%) and 74,500 bytes of global RAM (22%). The forced AP build used 1,138,455 bytes of flash (36%) and 72,924 bytes of global RAM (22%). No firmware was uploaded.
- **Physical verification.** The project owner confirmed automatic AP fallback and successful home Wi-Fi provisioning through `/wifi/setup` without reflashing. See the Task 7 Extension completion summary for deferred checks.

## Task 7E.2 · Automatic physical-button JPEG uploads in AP mode

- **Implemented on `feature/wifi-setup`.** Stable Station and camera AP modes both use the existing authenticated UDP exchange on port 45831 and one JPEG POST per button press. The camera uses the current interface address and mask to compute the broadcast destination and binds UDP and HTTP to that interface. It checks the interface, address, mask, and network generation between upload steps. Temporary AP+Station mode and explicit Wi-Fi transitions pause discovery and uploads.
- A button press opens at most one POST. It writes slices of the existing JPEG under the upload timeout and releases the frame after the attempt. It never retries a failed POST. A lost response can leave one accepted JPEG on Flask. The change adds no task, JPEG buffer, or queue. It uses small interface snapshots and a socket interface descriptor with the existing 4,096-byte button task stack. The forced AP build now also registers the Wi-Fi event handler to track AP link changes.
- The existing Flask responder learns `192.168.4.1` from authenticated AP broadcasts and uses its route to reply to the camera. The Capture endpoint and proxy accept that address, and manual IP entry remains available. Flask, camera proxy, recognition, and Dashboard application code stay on their existing paths. Use the existing Windows Private-profile, local-subnet firewall rules. [Discovery guide](firmware/DISCOVERY.md)
- **Automated verification.** The full offline suite passed 137 tests and 16 subtests with the existing experiment warning. All four C++ host tests passed. Coverage includes Station and AP selection and broadcast addresses, rejection of mixed mode and invalid device replies, interface changes, one-POST failure handling, credentials and provisioning, and Flask's AP-mode signed observation, automatic preview, and JPEG acceptance.
- **Firmware compilation.** Arduino CLI 1.6.0 and ESP32 core 4.0.0 built both `esp32:esp32:esp32cam` configurations with build-only placeholders. The normal build used 1,266,687 bytes of flash (40%) and 74,460 bytes of global RAM (22%). The forced AP build used 1,253,859 bytes of flash (39%) and 74,388 bytes of global RAM (22%). No firmware was uploaded.
- **Physical verification.** The project owner confirmed authenticated discovery, physical JPEG uploads, and Dashboard integration in Station and AP modes. See the Task 7 Extension completion summary for deferred checks.

## Capture page · Bidirectional ESP32-CAM IP discovery

- **Implemented.** Flask remembers one camera address in memory for 90 seconds. A probe updates the record only when its HMAC and signed source IP validate, its nonce passes the replay check, and the reply sends successfully. Accepted probes refresh the address or replace it if the IP changes. The responder retains accepted nonces for 90 seconds. Both the address and replay cache start empty after Flask restarts. The existing packet format has no timestamp, so replay rejection applies during the in-process nonce window.
- Capture defaults to Automatic discovery and checks the non-cached status endpoint when the ESP32-CAM is selected, every five seconds while waiting on the visible page, and immediately before connecting. Flask rechecks the address before opening an automatic preview. Capture reports a live preview after the first valid JPEG frame and uses that preview's address for associated stills. Manual IP entry remembers its own address and supports the existing AP address, `192.168.4.1`.
- **Automated verification.** The full offline suite passed 134 tests and 16 subtests with the existing experiment warning. Tests cover authentication and reply failures, nonce replay, refresh and expiry, address replacement, empty state on a new Flask instance, manual AP override, reconnect, and keeping preview and still requests on the same address. The Capture script ran with simulated browser and network fixtures.
- **Physically verified by the project owner.** Authenticated Flask discovery and automatic ESP32 IP detection on the Capture page worked. Live preview, manual image capture, physical button uploads, and Dashboard integration worked. Old camera IP observations expired correctly, and automatic discovery recovered after both ESP32 and Flask restarts.
- Deliberate laptop and ESP32 IP changes remain deferred. The Task 7 Extension completion summary records the later AP-mode verification with the normal firmware and the remaining hardware checks.

## 11 December 2026 · Task 8 complete · Automatic Food Recognition and Dashboard Integration

- The project owner reported passing the remaining physical ESP32-CAM tests in Station mode. Verification covered automatic recognition, Dashboard and Pending Review routing, meal weight confirmation, background processing with the browser closed, and restart behavior.
- Flask reads the resident table when it registers an ESP32 upload. If exactly one resident exists, the queue uses that resident's SQLite ID. Startup requires no `ESP32_RESIDENT_ID`, hardcoded ID, or seed flag. With zero or multiple residents, Flask preserves the original JPEG, leaves the job in `awaiting_assignment`, and explains the issue in the HTTP 201 receipt, Flask log, and Dashboard. Two isolated launches without the environment variable processed new uploads for resident 42.
- Remaining and consumed weights are optional. For each food, explicit confirmation uses an entered consumed weight when supplied, subtracts remaining weight from served weight when both are supplied, or counts the full served weight when both optional fields are blank. Direct consumed entry works without served weight, and explicit zero is valid. The editor and live preview reject negative, excessive, and inconsistent weights.
- The worker publishes estimated served nutrition or routes the capture to Pending Review. **Save served estimate** updates the draft without recording intake. **Confirm and save meal nutrition** records actual intake, and editing a linked capture preserves the meal ID. The recovered 5,112-byte and 5,432-byte captures were verified in Pending Review with their original JPEGs, served copies, and linked records preserved.
- The offline suite passed **118 tests and 16 subtests** with one existing experiment warning. It covers queue recovery, assignment, weight combinations, zero and invalid weights, multi-food editing, and ESP32 estimate-only saves. An isolated Chrome run verified the live nutrition preview.

### Pending work outside Task 8

- Task 3 — Camera Quality and Recognition Accuracy Optimization is next.
- The remaining Task 7 networking hardware checks are deferred as listed in the Task 7 Extension completion summary.
- Battery integration, deep sleep, and spectacle mounting remain pending.

## Task 8.4 · Estimated served nutrition for button captures

- The project owner confirmed that physical button uploads processed successfully both with the dashboard open and with all browser tabs closed. The two confident apple captures initially entered quantity review because the photos gave no usable weights.
- Confident button captures now use a supported photo portion estimate when available, then a valid standard serving from the food catalog or an exact food match in the nutrition database. The dashboard lists estimated served nutrition separately from confirmed intake. Missing servings and uncertain or unidentified food remain in Pending Review.
- The meal editor can correct the food or served weight and recalculate served nutrition. Intake is saved separately through explicit confirmation. Serving and photo estimates leave consumption unconfirmed.
- The two existing apple captures were updated in place to show 150 g and 78 kcal of estimated served nutrition each. Their capture IDs and original JPEGs were preserved. The original uncertain captures remain in Pending Review, and the live nutrition records were unchanged.
- The offline suite passed 117 tests and 16 subtests, with one existing experiment warning. An isolated Chrome run verified that the existing dashboard refresh shows served estimates automatically, correcting food and weight updates the same card, and confirming actual intake replaces it with one meal entry.

## Task 8.4 · Dashboard and hardware integration verification

- The Task 8.3 implementation was committed separately as `f9a11a5` on `feature/automatic-food-recognition`. Flask was started on port 5000 with `ESP32_RESIDENT_ID=1` and local model inference. The two previously queued physical JPEGs were processed automatically without opening Capture. Both ranked apple first at low scores of roughly 4.65×10⁻⁷ and 4.21×10⁻⁷ and appeared in resident 1’s Pending Review for food confirmation.
- The two original JPEGs match the bytes served from their capture entries. Each upload has exactly one served capture and one analysis. Both entries, including their analysis timestamps and image hashes, survived another Flask restart without being processed again. Neither produced a meal or nutrition record.
- Two additional live button uploads produced 6,451- and 5,779-byte JPEGs at 320×240. Each processed once for resident 1 and appeared in Pending Review as apple with quantities needed. Both image copies match their inbox originals. All four hardware uploads have one capture apiece and no linked nutrition entries.
- An isolated Chrome test verified the dashboard’s existing automatic refresh, background processing with the dashboard closed, the quantity-needed, food-confirmation and recognition-error states, the failed-photo thumbnail and retry control, and manual food and weight correction. The editor left consumption blank for an estimated serving. Nutrition appeared only after the review supplied quantities. Tests used a temporary database for all manual meal saves.
- The offline regression suite passed 113 tests and 16 subtests, with one existing experiment warning. The feature branch remains separate from `main`.

## Task 8.3 · Background recognition for physical ESP32-CAM captures

- The normal Flask launch runs a local worker that processes one assigned button upload at a time. HTTP 201 still acknowledges the saved original JPEG before inference. The worker renews its SQLite lease and publishes the result and queue state together. After an interruption, an expired lease can be reclaimed using the same capture ID.
- The worker uses the existing SigLIP recognizer, food catalog, and photo portion estimators. It saves confident identifications with any supported served-weight estimates, and sends uncertain photos and model suggestions to Pending Review. The original inbox file and an exact copy attached to the capture are retained.
- Button captures use the existing meal editor to confirm nutrition. At this phase, the editor required consumed weight, both served and remaining weights, or explicit use of an available before-and-after estimate. Task 8.4 added the standard serving fallback for served estimates, and final verification covered optional intake weights.
- Failed recognition leaves the capture and error available for review and retry. Jobs awaiting resident assignment remain outside the worker. The dashboard uses its existing refresh mechanism. Station mode, camera resolution, and recognition configuration are unchanged. Further physical testing is deferred to Task 8.4.
- The full offline regression suite passed 113 tests and 16 subtests, with one existing experiment warning. Two simulated button uploads using saved apple JPEGs also ran through the real cached SigLIP model. One entered quantity review and the other entered food confirmation. Both original JPEGs were preserved, and neither created a nutrition record.

## Task 8.2 · Physical ESP32-CAM upload registration and queue

- The existing physical-button endpoint still validates and atomically saves the original JPEG under `data/meals/.incoming/esp32/`. HTTP 201 retains the filename, UTC receipt time, and byte count. Each accepted upload gets a unique ID from its filename and a reserved capture ID for later use by the dashboard workflow. Separate button presses get separate IDs even if their JPEG bytes match.
- An additive SQLite table stores the upload and capture IDs, original image path, UTC receipt time, resident, status, error, and claim lease. This phase originally used `ESP32_RESIDENT_ID`. The current Task 8 implementation retrieves the sole resident from SQLite. A published JPEG with an incomplete database registration is reconciled from its local recovery journal on the next database access after restart or before a job claim. Older inbox files stay outside the queue.
- Claims are atomic across SQLite connections. Queued jobs and expired claims are eligible for a new lease, and an expired or replaced claimant cannot settle a job. Failed jobs retain their error and JPEG. This phase stops at registration and queue infrastructure. It creates no dashboard capture rows, runs no recognition, and records no nutrition.
- The offline regression suite passed 107 tests and 16 subtests, with one existing experiment warning. Queue coverage includes resident assignment and deletion, concurrent claims, lease expiry after restart, preserved failure details, and registration recovery after a SQLite write lock. Migration tests used temporary databases.
- Hardware smoke test for this phase is to start Flask on port 5000 with the intended resident configured, press the button twice, and confirm two HTTP 201 responses, two inbox JPEGs, and two queued jobs for that resident. Station mode and the existing camera configuration remain in use.
- Physical verification complete. Two 320×240 uploads of 2,984 and 3,122 bytes returned HTTP 201. Independent SQLite connections confirmed two distinct queued jobs and capture IDs assigned to resident 1. The original JPEGs decoded successfully.

## 10 December 2026 · Repository migration and camera verification

- The standalone project uses `mohsin-ghub/AssistVision` on `main`. The runtime database, captured JPEGs, and device configuration stay local and are excluded from Git.
- The Capture page explains the browser restriction on computer-camera access over LAN HTTP. On localhost, Chrome opened the physical laptop camera at 1280×720 and generated two 13-frame bursts from advancing video frames. The page now waits for fresh frames and releases the camera when leaving the page or switching sources.
- The project owner verified two physical ESP32-CAM button captures and uploads with HTTP 201 after starting Flask on port 5000. Both saved JPEGs decoded successfully at 320×240. The ESP32-CAM remains in Station mode.
- Saved apple JPEGs produced identical scores on repeat inference and matched the previous environment. One 320×240 capture ranked apple first and required confirmation because its score and margin fell below the existing thresholds. The model, preprocessing, thresholds, and recognition decisions are unchanged. Opt-in recognition logging records the raw top five, score margin, and result, and manual JPEG uploads are identified separately from webcam captures.
- The full Python regression suite passed 98 tests and 16 subtests. Extended simultaneous streaming and button upload testing and the higher-resolution still trial remain separate from the completed migration and button verification.

## 9 December 2026 · Task 7 Phase 2 · ESP32-CAM wireless JPEG upload

- The existing button task sends the validated JPEG directly from the camera buffer in one POST per debounced press. HTTP 201 confirms delivery. The task uses a 3-second network I/O timeout, performs no automatic retry or redirect, closes the connection, and returns the frame for reuse on every path that acquired one.
- Serial Monitor at 115200 baud reports capture bytes, resolution and duration, plus the upload result, HTTP code and transfer time. HTTP 0 means no HTTP response was received. Station mode and the existing manual capture and stream endpoints remain active.
- One-time setup from the repo root is `python firmware/configure_esp32_upload.py 192.168.1.8`. It creates the ignored `firmware/AssistVision_Firmware/upload_config.h` with a shared token and URL, without printing the token. Flask reads that file at startup, and the Arduino build reads it from the sketch directory. Re-running setup preserves an existing configuration. Edit only `ESP32_UPLOAD_URL` there and rebuild if the Flask address changes.
- Restart the Flask launch shell without the old `ESP32_UPLOAD_TOKEN` environment override and run `python app/app.py --host 192.168.1.8` using the project environment. Local HTTP is intended for the trusted home network. Received images go to `data/meals/.incoming/esp32/` by default.
- All 97 Python tests passed with one existing warning. The new regression verified configuration creation, persistence, and Flask authentication. Host C++ checks passed for the exact buffer and length, debounce and queued presses, HTTP 201, auth and server failures, cleanup, and an unconfigured build. Arduino CLI and the ESP32 core were unavailable for a target build.
- **Physical wireless verification complete.** The project owner confirmed HTTP 201 for two button presses with Flask running on port 5000. Both JPEGs were verified in the new project. Extended concurrent streaming, held-button behavior during uploads, and recovery after a failed upload remain separate follow-up checks.

## 9 December 2026 · Task 7 Phase 1 · Flask JPEG receiver

- `POST /capture/esp32/upload` accepts one raw `image/jpeg` body per request. It is disabled until `ESP32_UPLOAD_TOKEN` is set. Clients on loopback or a private IPv4 network must send `Authorization: Bearer <token>`. Success returns HTTP 201 with the filename, UTC receipt time and byte count. Errors return a short JSON message.
- The receiver enforces 4 MiB and 12 megapixel limits, checks JPEG markers and fully decodes the image with Pillow before publishing the original bytes via an atomic rename. Images are saved to `data/meals/.incoming/esp32/` by default, or `<MEALS_ROOT>/.incoming/esp32/` if the image root is configured. Filenames include the UTC timestamp and a UUID. No meal, analysis or dashboard records are created.
- Flask still binds to `127.0.0.1:5000` by default. For a trusted LAN, start Flask with `--host <Flask-PC-LAN-IPv4>` and allow inbound TCP 5000 from the local subnet. Send uploads to `http://<Flask-PC-LAN-IPv4>:5000/capture/esp32/upload` from a device on that network.
- All 96 automated tests passed with one existing warning, including 10 receiver cases. The receiver cases also passed under the pinned Flask 3.1.3 environment. A real loopback HTTP upload of an existing JPEG returned 201 and saved an exact copy to temporary storage without creating a database. The project owner confirmed dashboard access from a phone on the home Wi-Fi and a manual curl upload that returned HTTP 201 and saved 25,027 bytes.

## 9 December 2026 · Task 6 Phase 2 · Physical button-triggered JPEG capture

- Each debounced GPIO 13 press queues one capture on a dedicated FreeRTOS task. The 50 ms polling loop continues while the task waits for frames. Holds and releases submit no additional capture requests.
- The task uses the existing camera initialization and calls `esp_camera_fb_get()`. It checks the JPEG format, data, dimensions, and start and end markers in memory. Every acquired buffer is returned with `esp_camera_fb_return()` before Serial logging. Success reports bytes, resolution and elapsed milliseconds. Missing frames and invalid JPEGs report a failure, and the task continues to service subsequent presses.
- The camera driver's queue supplies separate frame buffers to concurrent callers. The button task holds its buffer only for validation and uses the same priority as the HTTP handlers when waiting for a frame. The `/capture` and `/stream` endpoints and Station mode remain active.
- Host C++ checks with mocked camera and FreeRTOS APIs passed for debounce and rollover, queued presses, JPEG metadata, missing and invalid frames, buffer return, recovery, and an unavailable capture task. The Python suite passed all 86 tests with one existing experiment warning. An ESP32 firmware build was unavailable because Arduino CLI and the ESP32 board core were absent.
- **Physical capture verified.** The project owner confirmed three successful button-triggered JPEG captures in Serial Monitor.
- **Concurrency and extended reliability pending.** Repeat with the MJPEG stream open and a manual JPEG request in flight. Confirm the stream keeps updating, the manual JPEG opens, and each button press logs its result across an extended run.

## 9 December 2026 · Task 6 Phase 1 · Physical push-button detection

- The custom [AssistVision sketch](firmware/AssistVision_Firmware/AssistVision_Firmware.ino) polls GPIO 13 with `INPUT_PULLUP`. Wire a normally open button between GPIO 13 and GND and leave the microSD slot empty. The sketch uses the startup reading as its baseline and prints `Button pressed` or `Button released` once per stable transition at 115200 baud after 50 ms of debounce using `millis()`.
- Station mode remains active. Button events only log to Serial. Camera streaming and manual JPEG capture still use the existing CameraWebServer handlers.
- Simulated input checks passed for startup with the button released and held, bounce on both edges, the 50 ms threshold, sustained holds, repeated presses, and timer rollover. Firmware compilation was unavailable on this machine because Arduino CLI and the ESP32 board core were absent.
- **Physically verified on the AI Thinker ESP32-CAM.** The project owner confirmed GPIO 13-to-GND wiring, press and release detection, debounce, sustained holds, repeated presses without duplicates, and existing manual camera capture.

## 9 December 2026 · ESP32-CAM repeat capture in Station mode

- Leaving Capture now aborts the MJPEG preview through the existing disconnect handler. The browser tab remembers the last working camera IP, and reopening Capture offers a fresh connection. Flask closes the camera response and socket when the preview response closes.
- Timeout messages distinguish preview connection from still capture. Flask logs the camera endpoint and whether it timed out sending the request, waiting for headers, or reading preview data or the JPEG. The socket timeout is still five seconds. Simulated stills succeeded with the preview running, so capture continues to use the live preview while hardware verification is pending.
- `python -m pytest -q` passed all 86 tests with one existing experiment warning. The new regressions verify two Capture visits with successful stills, camera-side EOF after each Flask preview closes, and separate diagnostics for preview and still connection timeouts. A Node simulation of the Capture script passed three visits, including preview cancellation on `pagehide`, reuse of the Station IP, and the reconnect prompt after back/forward-cache restoration.
- **Physical verification pending.** In Station mode, connect and capture, return to Dashboard with the preview still active, reopen Capture, and repeat at least twice without resetting the camera. Confirm each JPEG saves and use the browser Network panel to check that the previous `/capture/esp32/stream` request ends on exit. If a `504` recurs, record whether it was `/capture/esp32/stream` or `/capture/esp32/still` and the matching Flask log line.

## 8 December 2026 · Task 5 · Offline ESP32-CAM access point

- The AssistVision sketch defaults to its own password-protected Wi-Fi network, `AssistVision_CAM`, at `192.168.4.1/24`. The router-based Station mode is available by setting `USE_ACCESS_POINT` to `false` in [AssistVision_Firmware.ino](firmware/AssistVision_Firmware/AssistVision_Firmware.ino).
- The AP password lives in the ignored local `secrets.h`. At 115200 baud the Serial Monitor shows the active mode, network name, and IP. If AP startup fails, it reports the failing step and leaves the camera web server stopped.
- CameraWebServer's webpage, port 81 MJPEG stream, port 80 JPEG capture, and the existing camera settings are unchanged. Connect the Flask host to `AssistVision_CAM`, then enter `192.168.4.1` under **Camera glasses → ESP32-CAM (Wi-Fi)**. The existing proxy accepts this address.
- Both modes compiled with Arduino CLI 1.6.0 and ESP32 core 4.0.0 for `esp32:esp32:esp32cam`. AP uses 1,137,103 bytes of program storage and Station uses 1,136,163 bytes (36% each). Both use 72,852 bytes of global memory (22%). All 80 application tests passed, including simulated preview and JPEG capture at the AP address. AP upload and on-device verification remain pending.

## 8 December 2026 · AssistVision ESP32-CAM firmware

- Prepared [AssistVision_Firmware](firmware/AssistVision_Firmware/AssistVision_Firmware.ino) from the working Arduino sketch for AI Thinker ESP32-CAM with OV3660. The original backup was verified byte-for-byte after the copy.
- Kept the AI Thinker pin map, OV3660 tuning, JPEG settings, Wi-Fi station startup, and sketch-specific partition table. The copied CameraWebServer still serves `GET /capture` on port 80 and MJPEG `GET /stream` on port 81, as expected by the AssistVision Capture page.
- Moved Wi-Fi credentials to the local, ignored `secrets.h`. New copies can use [secrets.example.h](firmware/AssistVision_Firmware/secrets.example.h) as a template.
- Documented where future AP setup, push-button capture, and queued JPEG transfer can be added. The sketch still starts only the existing CameraWebServer workflow.
- Compiled successfully with Arduino CLI 1.6.0, ESP32 core 4.0.0, and board target `esp32:esp32:esp32cam`. The temporary compile used placeholder credentials and reported 1,135,991 bytes of program storage (36%) and 72,796 bytes of global memory (22%). Task 4 was subsequently uploaded and verified on the AI Thinker ESP32-CAM with OV3660.

## 8 December 2026 · ESP32-CAM Capture page testing

- **Camera glasses** opens with **ESP32-CAM (Wi-Fi)** selected. Enter the camera's Wi-Fi IPv4 address (default `192.168.1.5`) and choose **Connect**. **Disconnect** or switching cameras closes the preview. **AssistVision glasses (burst capture)** keeps the original firmware's host settings, snapshot preview, and multi-frame capture. **This computer's camera** lists local webcams.
- Flask relays CameraWebServer's MJPEG preview from port 81 at `/stream`. Capture requests use port 80 at `/capture` and store one JPEG per served or leftovers capture. The proxy uses private IPv4 literals and fixed endpoints, rejects redirects, and limits still responses to 4 MiB. The page reports invalid addresses, timeouts, and dropped connections and lets the user reconnect.
- ESP32-CAM photos enter the existing whole-image recognition, portion review, nutrition and dashboard workflow. Unidentified photos stay in **Pending Review** until foods and quantities are confirmed. The firmware, model, recognition thresholds, and nutrition catalog are unchanged.
- `python -m pytest app src -q` passed all 80 tests, including four ESP32-CAM regressions with mocked camera responses. A simulated browser check passed fragmented MJPEG playback, still submission, reconnecting and switching cameras. Physical verification remains pending with the ESP32-CAM on the same Wi-Fi network as the Flask host.

**6 December 2026 · Prototype hardware**

AssistVision focuses on meal intake and nutrition. The paper specifies the
Seeed XIAO ESP32S3 Sense. The physical build uses the [ESP32-CAM prototype parts and wiring](hardware/glasses/README.md#esp32-cam-prototype).
The ESP32-CAM capture path needs bench verification.

## 3 December 2026 update

**3 December 2026 · Whole-image SigLIP integrated into Flask**

Original repository branch `vision-assist-testing`, audited commit `4ef2ecf`.

- [SigLIP and repository audit](reports/siglip_audit.md)
- [Food recognition improvement plan](reports/food_recognition_improvement_plan.md)
- [Indian-food dataset research](reports/indian_food_dataset_research.md)
- [Dataset comparison](reports/dataset_comparison.csv) and [food catalog mapping](reports/food_catalog_mapping.csv)
- [Dataset selection plan](reports/dataset_selection_plan.md), [evaluation protocol](reports/evaluation_protocol.md) and [wearable capture plan](reports/wearable_camera_data_collection_plan.md)

## Verified today

| Area | Status |
|---|---|
| Desktop capture, storage and food analysis | The Flask app accepts browser JPEG bursts, saves them locally, runs SigLIP, calculates approximate nutrition from the catalog and writes linked SQLite records. |
| Model and offline operation | Cached SigLIP Base v1 completed local CPU inference with network calls blocked. The 203,155,970-parameter checkpoint file is 775.02 MiB. Keep the measured snapshot for future comparisons. |
| Laptop performance | The current 26-view recognition pass had a median warm latency of **8.215 s** on one stored frame across three warm runs. The model and processor took **5.781 s** to load. Observed peak process working set was **1,355.62 MiB**. |
| Food labels and nutrition | 61 unique catalog names. South Indian coverage includes idli, dosa, sambar, upma, appam and regional vegetable sides. Per-row nutrition and area-coefficient provenance is limited. |
| Testing | 65 existing automated checks across eight suites passed. Food-ID unit tests mock model scores. No suitable independently labeled set was found for model accuracy. The README’s 31/32 result remains unreproduced. |
| ESP32-S3 | Firmware and a host pull client exist. The app can trigger and fetch a burst from the browser path. Automatically analyzing bursts from a physical button press, along with real device and power testing, remains pending. |
| Mobile | Responsive browser UI is present and uses a laptop host. Standalone phone inference and app-private phone storage have no implementation or measured performance. |

## Decisions for the next phase

1. Keep SigLIP as the recognition model family. Build an independently labeled Indian-food benchmark and freeze evaluation criteria first.
2. Prioritize Indian-food prompt ensembles, an unknown/review state, and a smaller crop budget before adding trained adapters. Compare each change with the audited baseline.
3. Use frozen embeddings for local prototypes and a linear probe once labels are available. Test calibrated fusion only after the component scores can be compared on held-out data.
4. Benchmark a SigLIP image-encoder export on the intended phone. Package the model, compact derived vectors and nutrition catalog locally. Keep training photos on the development machine.
5. Evaluate SigLIP 2 as a separate candidate. Consider LoRA or partial fine-tuning only if the simpler experiments expose persistent failures and suitable local compute is available.

## Blockers and open inputs

- A consented, independently labeled Indian-food evaluation set is missing. It needs real target-camera captures, single dishes, mixed plates and unknowns, with splits grouped by session.
- The target phone and acceptable latency, memory and offline workflow have yet to be specified. The laptop can support CPU feature extraction, linear probes and initial export checks. Its current environment has no accelerated transformer training path.
- The warehouse of local captures contains repeated frames and app-generated outputs. It needs review for consent and human labeling before use as training or evaluation data.
- Phone-only storage and inference need a deployment design and device evidence.

## Task 2 dataset decision

- Khana is the preferred public classification candidate for noncommercial research. Its published chart gives 131,819 images across 80 labels, and archive metadata reports about 6.43 GiB. Review upstream image rights before use and avoid redistribution without permission.
- The Massive Indian Food Dataset is a conditional supplement for labels such as dosa and dal. RASOI is the preferred lead for annotated thalis, with IIIT Hyderabad's Indian Thali Dataset as a potential mask source. Access and data-license gaps are documented in the comparison.
- Proposed a 16-dish pilot and group-isolated train, validation and locked test partitions. Independently recorded and labeled wearable meal captures and unknown/non-food scenes remain necessary. No recognition accuracy estimate was produced.
- Next task is approval for manifest-first dataset acquisition and validation. Review release access, image rights, labels and duplicate groups before freezing splits or running a model baseline.

Task 2 created the six requested reports and updated this status file. Public research retrieved source metadata and verified catalog mappings. Application code, nutrition, portion estimation and live records were preserved. No image archives were acquired, reference embeddings generated, models trained, or Git changes committed or pushed.

## Khana data preparation

Prepared **2,340 images across 13 pilot foods** under the Git-ignored `data/khana_local/pilot_v1/`. Each available food has **100 reference, 30 validation and 50 test images**. The archive contains no plain dosa, plain rice or sambar. Dosa variants and mixed rice dishes were kept separate.

| AssistVision catalog key | Khana label | Archive files | Eligible after deduplication | Reference | Validation | Test |
|---|---|---:|---:|---:|---:|---:|
| idli | idli | 5,835 | 5,583 | 100 | 30 | 50 |
| idiyappam | idiyappam | 371 | 347 | 100 | 30 | 50 |
| uttapam | uttapam | 4,007 | 3,693 | 100 | 30 | 50 |
| poha | poha | 1,483 | 1,333 | 100 | 30 | 50 |
| chapati | chapati | 2,238 | 2,041 | 100 | 30 | 50 |
| dhokla | dhokla | 1,211 | 1,156 | 100 | 30 | 50 |
| aloo gobi | aloo gobi | 1,007 | 884 | 100 | 30 | 50 |
| palak paneer | palak paneer | 3,385 | 2,299 | 100 | 30 | 50 |
| egg curry | anda curry | 3,248 | 2,494 | 100 | 30 | 50 |
| vada | medu vada | 541 | 523 | 100 | 30 | 50 |
| pongal | pongal | 522 | 487 | 100 | 30 | 50 |
| biryani | biryani | 6,639 | 6,186 | 100 | 30 | 50 |
| khichdi | dal khichdi | 1,252 | 1,027 | 100 | 30 | 50 |
| dosa | plain dosa absent | 0 | 0 | 0 | 0 | 0 |
| rice | plain rice absent | 0 | 0 | 0 | 0 | 0 |
| sambar | sambar absent | 0 | 0 | 0 | 0 | 0 |
| **Total** | | **31,739** | **28,053** | **1,300** | **390** | **650** |

- The Downloads archive matched the published size of **6,904,199,066 bytes**. The full gzip stream passed integrity validation and contains **131,819 image members in 80 classes**. Its SHA-256 is `4d8955b1a270d168e479d96572d96c465dba4cc3cce58ae20f546b9b796bf7a3`. The workspace drive had **168.18 GiB free** before extraction.
- All **31,739** pilot candidates decoded. The filtering excluded **568 byte/pixel duplicate copies**, **2,984 perceptual duplicate copies** and **134 images in conflicting-label duplicate groups**, with **zero corrupt pilot files** found. The originals remain in the archive.
- The archive supplied class folders without split membership. The [preparation script](experiments/prepare_khana.py) used seed `assistvision-khana-pilot-v1-20261202` to select from the deduplicated pool. Retained images have disjoint group IDs, normalized pixel hashes and file hashes. The cross-split perceptual check also found zero matches under the recorded policy. Original meal/source IDs were unavailable, so the checks cover detectable content reuse rather than all related captures.
- The prepared folder uses **126,786,313 bytes (120.91 MiB)** in total, including **122,041,638 image bytes**. It contains the combined `manifest.jsonl`, split manifests, an exclusion log and `summary.json` with the exact counts and checks. These files and the images are excluded from Git.
- Vada, pongal, biryani and khichdi carry `subtype_review` in the manifests. Use the nine direct mappings for a strict catalog-label baseline, or report the four subtype classes separately as an archive-label result. Recipes and nutrition assumptions for those images were not independently verified. Independently labeled wearable sessions are still needed for a device accuracy claim.

The prepared splits are ready for baseline evaluation. SigLIP, the application, food catalog, portion estimation and user records were left untouched. No baseline run, embedding generation or training was started in this task.

## Task 4A — SigLIP validation baseline complete

- **270 of 270 validation images scored offline**, with 30 per direct class and all 61 catalog labels eligible. The resumed run appended the remaining 91 predictions. The first 179 rows were preserved byte-for-byte, and all 270 image hashes were unique and matched the manifest.
- **74.81% top-1 accuracy**, **80.37% app top-3**, **89.26% raw-score top-3**, and **82.79% macro F1**. Mean / median / P95 laptop inference was **11.17 s / 10.92 s / 14.20 s**. Idli (10/30), uttapam (19/30) and poha (21/30) had the lowest top-1 accuracy.
- The [baseline report](reports/khana_siglip_baseline.md) links the predictions, metrics, confusion matrix, provenance and batch probe in the Git-ignored `data/khana_local/siglip_baseline_v1/`. The [evaluator](experiments/evaluate_khana_siglip.py) accepts `--run siglip_baseline_v1 --check-progress` to validate the completed checkpoint without inference.
- **42 regression checks passed** across food identification, plate and portion estimation, and Flask. The reference and held-out test splits were unused. Recognition, nutrition, portion estimation and live user records were preserved. The next experiment is validation-only comparison of Indian-food prompts and crop selection.

## Task 4B — experimental whole-image recognition selected

The [validation comparison](reports/khana_recognition_experiment.md) selected whole-image SigLIP with the original prompts and 61 catalog candidates. It reached **222/270 top-1 (82.22%)**, **89.07% macro F1** and **0.334 s median CPU recognition**. Idli improved from 10 to 23 correct out of 30. Out-of-fold confidence calibration accepted 219 images and flagged 51 for confirmation. Accepted accuracy was 88.58%.

The experimental CLI is `experiments/khana_recognition.py`. The original Flask recognizer remains the default. The local experiment folder `data/khana_local/siglip_4b/` contains the 900 reference vectors and the comparisons of enhanced prompts, prototype and nearest-neighbor similarity, fusion and crop selection. All 65 existing checks and three focused tests passed. The held-out test split remains sealed.

## Task 5 — independent evaluation complete

The [independent test report](reports/khana_independent_test.md) compares both frozen recognizers on 450 held-out images. Original and whole-image top-1 accuracy were 82.22% and 86.22% (+4.00 pp). Median CPU inference was 7.618 s and 0.329 s. The whole-image recognizer requested confirmation on 86 images, with 93.68% accuracy across the 364 accepted predictions.

The ignored Task 5 folder contains predictions, confusion matrices, metrics and frozen configuration. All 65 existing regression checks and three focused checks passed. Flask integration proceeded in Task 6.

## Task 6 — Flask integration complete

Whole-image SigLIP is the default served-photo recognizer. The original 26-view method is available through `FOOD_RECOGNIZER=legacy`. The frozen score and margin thresholds send uncertain captures to a catalog confirmation screen before nutrition is recorded. The [integration report](reports/khana_flask_integration.md) covers startup, rollback, offline verification, latency and the manual-food audit.

Three real uploads were verified over local HTTP with a temporary database and external network access blocked. The warm Flask workflow ran in 0.580–1.942 s per image. All 69 automated checks passed, with the separate opt-in real-model fixture skipped.

Physical ESP32 and Android testing are pending.

## Task 7 — Local nutrition catalog and manual meals

- The dashboard’s **Add meal manually** opens a form for one or more foods with a consumed weight per item. Each row has case-insensitive partial-name search and can be removed. Capture detail offers manual entry for uncertain or failed recognition and lets users correct an already saved prediction in place. The existing automatic confirmation path still uses the original estimates for legacy catalog foods.
- The local catalog has **1,067 selectable source records** before custom foods. This includes **61 original entries** and **1,006 INDB recipes**. Nine names occur in both catalogs, giving **1,058 distinct case-insensitive display names**. The source label distinguishes matching names, and historical entries retain their original mapping. Rice puttu (Ari puttu) is searchable as `puttu` and uses the Anuvaad food code `OSR105`. The automatic recognizer still uses the existing 61 labels.
- The downloaded `data/nutrition_database.csv` is the 7 July 2026 preprocessed export of `Anuvaad_INDB_2024.11.xlsx`. It contains **83 columns** and unique food codes, food names and normalized names. The unprefixed nutrient columns describe quantities per 100 g and use the column-suffix units `kcal`, `kJ`, `g`, `mg` and `µg` (written `ug` in the CSV). The `unit_serving_*` columns cover 926 recipes and do not provide a separate serving-weight field. The app scales the per-100-g values using the user's consumed weight. The source has 485 ASC manual recipes, 373 BFP manual recipes and 148 open-source recipes. SHA-256 is `9c4e7b6ae8c905a33613a99fe6997db96a86c823428c12662755434e57b400d8`. [Nutrition files and preprocessing script](https://huggingface.co/datasets/mohsin-hub/svlm-preprocessed-datasets-v2/tree/main/nutrition) · [Anuvaad databank](https://www.anuvaad.org.in/indian-nutrient-databank/) · [Anuvaad methodology](https://www.anuvaad.org.in/methodology/)
- Anuvaad describes the databank as open access. Neither the Hugging Face nutrition folder nor the reviewed publisher pages state an explicit redistribution license for this export. The CSV stays in a Git-ignored local path. To install it in another checkout, download only `nutrition/output/nutrition_database.csv` into `data/nutrition_database.csv` or point `INDB_CSV` at a local copy. [Verified CSV](https://huggingface.co/datasets/mohsin-hub/svlm-preprocessed-datasets-v2/blob/main/nutrition/output/nutrition_database.csv)
- Custom foods are reusable in the same SQLite database. Enter a reference serving weight, any known nutrients and an optional source. Unknown amounts are stored as SQL NULL or JSON null, and totals with missing values are shown as incomplete. Each saved item keeps its nutrient values and source. New manual meals can link up to eight JPEG or PNG photos in the existing capture storage. PNG uploads are stored as JPEG. For older schemas, the first app request creates a timestamped SQLite backup alongside the database before migrating meal items. All verification uses temporary databases and photo directories.
- **71 automated checks passed**, including 32 Flask tests. The suites exercised SQLite migration and backup, historical records, corrections, custom food reuse, missing nutrition, per-item and meal calculations, and photo persistence. Flask received live loopback HTTP requests with external DNS blocked and the real INDB installed. Headless Chrome verified the dashboard entry point, mixed-case partial search, adding and removing foods, meal previews, saving, and custom food reuse.
- Cached whole-image SigLIP ran offline on a labeled Khana idli photo and accepted an incorrect aloo gobi prediction. The manual correction saved 80 g of idli as 116 kcal under the original meal ID and preserved the original photo. Multi-food logging uses manual selection.

### Manual verification

1. Start Flask and open the dashboard. Choose **Add meal manually**.
2. Search for `pUtTu`, choose **Rice puttu (Ari puttu) · INDB**, and enter 125 g. The item preview shows about 102.48 kcal. Add **Idli** at 80 g and confirm the meal total changes. Remove either item and confirm the total updates again.
3. Use **Add a custom food** with a unique name and a 50 g reference serving. Enter a known value, for example 40 kcal, and leave protein blank. Save the food and enter 25 g consumed. The preview shows 20 kcal and an unavailable protein value. Start another form and search for the saved food by name.
4. Save a meal with no photos. Save another with two JPEG or PNG photos and use **Open entry** on the dashboard to see both.
5. On a photographed meal, use **Record manually** if the capture is uncertain or unavailable, or **Edit foods and quantities** on a saved prediction. Select the correct food and weight, save, then check that the original photos are still linked.

## Task 7B — Multi-food capture confirmation

- **Food and nutrition** on capture detail now uses the dashboard’s repeatable meal editor. An uncertain capture starts with one blank row and offers the ranked predictions as alternatives for the same food. For a recorded capture, open **Edit foods and quantities** in the same section. Previously entered consumed weights and quantities derived from a recorded scale measurement can prefill. Camera estimates require a consumed weight for each row.
- Each row supports partial-name search across the existing local catalog and reusable custom foods. The form previews each item and the combined meal, including available micronutrients. It uses the same server-side scaling and missing-value rules for micronutrient previews and saving.
- **Confirm and save meal nutrition** updates the linked meal in one SQLite transaction, replacing its item rows. The original meal ID, resident, timestamp, and stored served and leftover frames are preserved. An unrecorded capture uses its original served timestamp when creating the meal. The earlier confirmation endpoint remains available for existing callers.
- The 1,067-entry catalog and 61-label whole-image SigLIP pipeline remain in place. Additional foods and consumed quantities are supplied by the user. Once confirmed, subsequent photos remain attached to the meal and manual consumed quantities take precedence.
- **72 automated checks passed**, including all 33 Flask checks. The focused regression covers one-food and three-food confirmation, individual portions, micronutrient conversion, repeated edits without duplicate records, and preservation of served and leftover frames, resident, and timestamp.
- Live Flask and headless Chrome verification used an existing Khana JPEG and temporary storage with external DNS blocked. Cached SigLIP accepted an incorrect prediction. The inline editor replaced it with 125 g of puttu and 60 g of banana, displayed **155.88 kcal** and the micronutrient preview, and saved again after changing banana to 50 g. SQLite kept the same meal ID, resident, and timestamp, and all three original JPEGs remained byte-for-byte identical. A second upload with stubbed uncertain scores verified that the three alternatives still produced a single starting row and could be confirmed as one food. Chrome also verified custom-food creation, row removal, and reuse from the dashboard.

### Manual verification

1. Run `.\.venv\Scripts\python.exe app\app.py`, open **Capture**, and capture a meal using the webcam or glasses. Open its entry. On an uncertain capture, the editor is visible immediately. On a recorded capture, open **Edit foods and quantities**.
2. Choose a recognition suggestion for a single-food meal, enter its consumed weight, and select **Confirm and save meal nutrition**.
3. On another capture, search `pUtTu` and choose **Rice puttu (Ari puttu)** at 125 g. Select **Add another food item** and choose the original **Banana** at 60 g. The preview should show **102.48 kcal** for puttu, **53.40 kcal** for banana, and **155.88 kcal** combined. Open the item and meal micronutrient details.
4. Add a third row, create or select a custom food, and check that its preview uses its own weight. Remove the row before saving. Open the saved meal and edit banana to 50 g. Check that the meal still has one dashboard entry and that its served and leftover photos are still visible.
5. Use **Add meal manually** on the dashboard and search for the saved custom food to confirm it is reusable there.

## Task 9 — Portion review and personalized food memory

### Portion audit and changes

- Capture analysis reads the center frame of each stored burst. The existing marker-mat path maps the plate plane into fixed-scale top-down coordinates with two ArUco markers. The fallback normalizes relative scale by warping a fitted rim ellipse to a circle. Segmentation compares Lab color and local texture against the bare rim. View normalization helps with moderate distance and pose changes. Steep views, clipped rims, shadows, changed plates, and food extending above the plate plane can still invalidate the result.
- Previously, served regions were clustered by color and position, classified in another image pass, and converted from projected area using catalog grams-per-square-centimeter coefficients or a typical serving. Those coefficients are area proxies. This live RGB path never measured food volume or density. Leftovers were matched to served clusters, with a whole-plate fallback, and converted with an area ratio raised to 1.5. The fallback could apply a common share to different items. Increased area was clamped, and an empty served plate could still create an intake entry using a typical serving. Manually corrected records were protected from automatic updates. Separate load-cell and reconstructed-volume routes used their own measurement data.
- Capture processing keeps recognition and saves before/after estimates for review. A comparison uses the same view method for both frames, checks visible rim variation, and marks failed fits, very little food, and greater leftover area as uncertain. For one food, a caregiver may combine a known served weight with the existing mound heuristic. The resulting grams are labeled as estimates. Whole-plate comparisons are never apportioned across foods.
- The shared editor records each food’s served, remaining, and consumed weights. A caregiver may use the difference between measured weights, enter zero for an untouched meal, enter actual intake when food was discarded, or include additional servings in the served weight. Drafts preserve served choices while waiting for leftovers. An empty served plate blocks intake, and an empty leftover plate leaves consumed quantity for review.
- Final nutrition uses consumed grams. Saving replaces the items under the same meal ID and preserves photo and capture metadata. Per-item remaining weights are stored separately from the meal-level uneaten amount, which can include discarded food. Missing nutrient values remain unavailable. The schema migration creates a SQLite backup first.
- Drawn-plate regression images exercised scale normalization and rejection of insufficient or increased food area. Kitchen-scale accuracy remains pending. The [portion evaluator](experiments/evaluate_portion_review.py) accepts a CSV with `served_image,leftover_image,served_g,remaining_g`. Collect plate-tared single-food pairs with unchanged, partial, or empty portions and varying viewpoints. Exclude discard trials from this CSV and run `python experiments/evaluate_portion_review.py PAIRS.csv` for coverage and mean absolute error in grams and percentage points.

### Personalized recognition

- The existing SigLIP checkpoint, preprocessing, prompt, thresholds, and 61 text labels remain in place. The original app cached the model and text vectors, and the development experiments already saved normalized image features. The app shares that image encoder and reuses the whole-image vector for both text scoring and memory lookup.
- SQLite stores references only after explicit confirmation and opt-in for a single-food photo. Each record holds the resident, canonical food ID and name, capture reference, confirmation time and source, image fingerprint, and encoder revision and preprocessing signature. A 768-element float32 vector uses **3,072 bytes**. A standalone SQLite file with ten references and metadata occupied **53,248 bytes**. Photos stay in their existing locations. Changing the food or deleting its capture removes the reference. The resident’s **Remembered foods** page offers explicit removal.
- The store keeps up to five distinct references per resident and food by default, configurable with `FOOD_MEMORY_LIMIT`. Duplicate fingerprints or within-food cosine similarity of at least 0.995 suppress repeat references. The strongest match per food is evaluated against cosine 0.88 and a margin of 0.04 over the next food when available. Personalized suggestions appear separately and require confirmation. Scores express similarity. Multi-food meals and entries without a served photo cannot add a reference.
- Development evaluation enrolled the first five reference images by SHA-256 for each of idli and idiyappam, then queried the 270 separate Khana whole-image validation features. The reference and query hashes were disjoint. Memory returned **24 correct suggestions among 60 queries for enrolled foods**, including four idli images missed by the original whole-image top prediction. It offered zero suggestions for the 210 queries from foods without references and produced no incorrect suggestions in this run. SQLite lookup with ten references took **0.53 ms median and 0.89 ms P95**. This is development evidence with limited coverage, and Puttu-specific validation remains pending. The sealed test split was unused.
- Live Flask and headless Chrome verified measured intake, a synthetic photo-pair estimate and its correction, and opting into memory for an Anuvaad idli entry. A different idli JPEG returned the personalized entry at **0.925 cosine** without saving another meal. With external DNS blocked, one cold recognition took **11.90 s**, one warm recognition with memory took **0.85 s**, and live memory lookup took **1.10 ms**. These are individual laptop smoke-test measurements.
- **76 automated checks passed**, including four Task 9 checks for database backup, portions and empty-plate review, normalized photo comparison, and offline memory with resident isolation, corrections, duplicate prevention, and restart persistence.

### Files changed in Task 9

- Flask workflow and persistence in `app/app.py`, `app/meal_catalog.py`, `app/portion_review.py`, `app/food_memory.py`, and `.gitignore`.
- Image comparison and embedding reuse in `src/plate_items.py`, `src/food_id.py`, and `src/food_recognition.py`.
- Capture and meal UI in `app/templates/capture.html`, `app/templates/capture_detail.html`, `app/templates/_meal_editor.html`, `app/templates/_dashboard_data.html`, `app/templates/dashboard.html`, `app/templates/food_memory.html`, `app/static/manual_meal.js`, and `app/static/care.css`.
- Verification and documentation in `app/test_app.py`, `app/test_task9.py`, `experiments/evaluate_portion_review.py`, and `PROJECT_STATUS.md`.

### Manual verification

1. Launch `.\.venv\Scripts\python.exe app\app.py`. In **Capture**, upload served JPEGs or use the camera. Open the entry, choose the foods and optional served weights, and select **Save served foods for later**.
2. Open **Add leftovers to this capture** and add photos. Review the estimate or uncertainty. For one food with a known served weight, select **Use the photo estimate** and leave remaining and consumed blank. To use measured weights, enter served and remaining. To account for discarded food, enter the amount eaten.
3. Try equal weights for zero intake. Use **Confirm no food remaining** for empty leftovers or **Confirm served plate was empty** on the served image. Reopen a saved meal to correct quantities and verify the original record and photos.
4. On a single-food capture, confirm the food and opt in to **Remember this food for this resident**. Upload a different picture of the same food and look for **Personalized suggestions**. Use **Remembered foods** on the dashboard to remove the reference.

## Automatic capture and deferred review

- The glasses and JPEG upload routes save the photo burst and its capture timestamp before starting recognition. The dashboard’s **Pending Review** button counts that resident’s pending captures across all dates. It opens a separate list that shows **Unidentified Food – Pending Review** while no meal is linked, including when analysis fails or is unavailable.
- Confident analysis uses the existing portion and nutrition workflow. The completed meal card takes the place of the pending card and links to the same capture. Manual review and corrections reuse the existing catalog, custom-food editor, portion estimate and food memory options. Saving corrections updates the linked meal in place.
- Pending captures contribute nothing to the daily nutrition totals. Older capture-linked meals with missing food or quantity data show **Food Details Incomplete – Pending Review** and are also excluded until completed.
- **73 tests passed** with `python -m pytest -q app src`. Upload tests cover confident, uncertain, failed and disabled analysis, original photo retention, deferred review, incomplete entries and correction of the same meal.
- A separate smoke test uploaded two real JPEGs through Flask with the cached SigLIP model. The plain-rice photo stayed pending until a manual correction, and the rice-and-sambar photo logged automatically. The running dashboard showed both pending and completed cards. Physical camera-glasses capture still needs a hardware check.
