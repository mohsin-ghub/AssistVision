# Whole-image SigLIP in Flask

3 December 2026 · `vision-assist-testing`

Flask defaults to one whole-image SigLIP pass with the original prompts, processor and in-memory text cache. A top score below **0.10** or a lead below **0.05** requires confirmation. The capture page shows three ranked suggestions for review. In the capture entry, the user can select a suggestion or another of the 61 catalog foods. Until that selection is submitted, a new capture has no associated nutrition intake record. The selected food then uses the existing portion and nutrient calculation. A previously recorded meal is retained while a reanalysis awaits confirmation.

## Existing food controls

| Feature | Before Task 6 |
|---|---|
| Manual selection after recognition failure | Partial. The capture detail page offered a free-text **Record manually** form for an unrecorded capture. |
| Search the nutrition database | No dedicated search. The manual form looked up exact catalog names case-insensitively. |
| Correct a recognition result | Partial. The user could overwrite names in the manual form for an unrecorded capture. A recorded capture had an **Undo record** action, followed by manual entry. |
| Add a food absent from the catalog | A free-text meal item could be saved with zero nutrient values. Adding a reusable catalog food with nutrition values was unavailable. |
| Store custom foods locally | SQLite stored the free-text meal item as part of that meal. A reusable local custom-food catalog was unavailable. |
| Apply portion and nutrition to a manual selection | Partial. Known names used catalog values and typical serving weights, or a supplied scale weight for a single item. The original manual form bypassed image-based portion estimation. |

The app uses the local 61-entry `data/foods.csv` or the CSV configured by `FOODS_CSV`. There is no integrated complete Indian nutrition database. The original recognizer always offered a fallback catalog label, so an unsupported food could be mapped to the wrong entry and automatically recorded. The new review rule gates low-scoring or close predictions. A confident unsupported prediction can still be accepted. Unknown-food detection remains unvalidated.

## Verification

I launched the Flask app on loopback against a temporary database and capture directory. The test blocked external socket connections and DNS and enabled Hugging Face offline mode. Three real validation JPEGs returned the same top label, rounded score and confirmation decision as the experimental recognizer. The ranked suggestions on the review case matched the experimental raw top three. Two uploads saved catalog-backed nutrition. The low-margin or low-score case produced no intake row until a catalog correction was submitted, after which the saved nutrients matched the corrected food. The production database checksum matched its pre-test value.

| Local image | Model-only, warm | Flask upload through analysis, warm |
|---|---:|---:|
| Idli, accepted | 0.746 s | 1.222 s |
| Poha, accepted | 0.642 s | 1.942 s |
| Idli candidate, confirmation required | 0.467 s | 0.580 s |

The confirmation POST took 0.060 s and saved the corrected chapati record. Warm upload time includes HTTP, JPEG storage, decoding, analysis and applicable nutrition writes. The three-image sample excludes camera capture and is separate from the Task 5 benchmark. Cached model and prompt warm-up took 62.510 s in this test session.

**69 automated checks passed and 0 failed** across the existing suites and the new confirmation regression. The opt-in real-model fixture was skipped in the automated suites. Real-model verification ran in the separate Flask smoke test above. Existing automated checks exercised webcam upload, served and cleared processing, the capture API, portion estimation, nutrition and the glasses protocol. Physical ESP32 and Android testing are pending.

## Start the application

From PowerShell, use the project environment and its cached SigLIP weights.

```powershell
Set-Location 'C:\Users\admin\Desktop\AssistVision'
$env:HF_HUB_OFFLINE = '1'
$env:FOOD_RECOGNIZER = 'whole'
& .\.venv\Scripts\python.exe app\app.py --port 5001
```

Open [Capture on localhost](http://127.0.0.1:5001/capture). To roll back, stop Flask, set `$env:FOOD_RECOGNIZER = 'legacy'`, and run the same launch command. Legacy mode restores the 26-view classifier and its original automatic acceptance behavior.

Task 6 changed `src/food_recognition.py`, `app/app.py`, `app/templates/capture.html`, `app/templates/capture_detail.html`, `app/test_app.py` and `PROJECT_STATUS.md`, and added this report. Adding a new reusable food with locally stored nutrition values remains pending.
