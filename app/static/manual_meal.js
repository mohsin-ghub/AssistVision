(() => {
  const $ = id => document.getElementById(id);
  const foods = new Map(JSON.parse($("mealCatalog").textContent).map(food => [food.id, food]));
  const list = $("mealItems");
  const form = $("mealForm");
  const previewUrl = form.dataset.preview;
  const buttonCapture = form.hasAttribute("data-button-capture");
  const clearedEmpty = form.hasAttribute("data-cleared-empty");
  const suggested = JSON.parse($("suggestedFoods").textContent)
    .map(name => foods.get("legacy:" + name.toLowerCase())).filter(Boolean);
  const personal = JSON.parse($("personalFoods").textContent).map(id => foods.get(id)).filter(Boolean);
  const estimate = form.elements.use_image_portion;
  const remember = form.elements.remember_food;
  const fields = {kcal: "kcal", protein_g: "g protein", carbs_g: "g carbs", fat_g: "g fat"};
  const format = new Intl.NumberFormat(undefined, {maximumFractionDigits: 2});
  const microFormat = new Intl.NumberFormat(undefined, {maximumSignificantDigits: 4});
  const nutrients = values => Object.entries(fields).map(([key, unit]) =>
    (values[key] == null ? "—" : format.format(values[key])) + " " + unit).join(" · ");

  const noPhotoWeight = "Photo weight unavailable. Enter a measured weight.";
  const typicalServing = food => {
    const grams = food?.serving_g ?? food?.estimated_serving_g;
    return grams > 0
      ? {grams, method: "serving", label: buttonCapture ? "Estimated from the standard serving." : "Typical serving from the food catalog."}
      : {grams: "", method: "", label: noPhotoWeight};
  };
  const photoWeightLabels = new Map([
    ["mat", "Estimated from the photo using the marker mat."],
    ["plate", "Estimated from the photo assuming a 25 cm plate."],
    ["overhead marker", "Estimated from the food's visible area using the 50 mm overhead marker."],
    ["apple marker", "Estimated from the apple silhouette using the 50 mm reference marker."],
  ]);

  let previewTimer;
  let previewVersion = 0;
  function showMicronutrients(details, values) {
    details.hidden = !values.length;
    details.querySelector("ul").replaceChildren(...values.map(({name, value, unit}) => {
      const line = document.createElement("li");
      line.textContent = name + " " + (value == null ? "—" : microFormat.format(value) + " " + unit);
      return line;
    }));
  }

  function previewMicronutrients(items) {
    if (!previewUrl) return;
    const version = ++previewVersion;
    clearTimeout(previewTimer);
    const total = $("mealMicros");
    const valid = items.filter(item => item.grams != null);
    total.hidden = true;
    for (const item of items) item.row.querySelector(".food-micros").hidden = true;
    if (!valid.length || items.length > 100) return;
    previewTimer = setTimeout(async () => {
      const body = new FormData();
      for (const item of valid) {
        body.append("food_id", item.foodId);
        body.append("grams", item.grams);
      }
      try {
        const response = await fetch(previewUrl, {method: "POST", body});
        if (!response.ok) return;
        const result = await response.json();
        if (version !== previewVersion) return;
        valid.forEach((item, index) => showMicronutrients(item.row.querySelector(".food-micros"), result.items[index]));
        if (valid.length === items.length) showMicronutrients(total, result.total);
      } catch (_) {
        // Keep the preview hidden if the local request fails.
      }
    }, 180);
  }

  function previewWeight(row) {
    const inputs = ["served_weight", "remaining_weight", "grams"].map(name => row.querySelector(`[name=${name}]`));
    if (inputs.some(input => !input.validity.valid)) {
      return {error: "Enter weights between 0 and 1,000,000 g."};
    }
    const [served, remaining, consumed] = inputs.map(input => input.value === "" ? null : input.valueAsNumber);
    if (served !== null && remaining !== null && remaining > served) {
      return {error: "Remaining weight exceeds served weight. Include any additional servings."};
    }
    if (estimate?.checked) {
      if (served === null || remaining !== null || consumed !== null) {
        return {error: "To use the image estimate, enter served weight and leave remaining and consumed weights blank."};
      }
      const estimated = served * (1 - Number(estimate.dataset.remaining) / 100);
      const grams = Math.min(served, Math.floor(estimated * 1000 + 0.5) / 1000);
      if (clearedEmpty && grams < served) return {error: "Clear the empty leftovers confirmation before entering remaining food."};
      return {grams, description: "Estimated consumed "};
    }
    const keepSaved = served === null && consumed === null || (row.dataset.savedWithDiscard &&
      served === Number(row.dataset.savedServed) && consumed === Number(row.dataset.savedConsumed));
    if (clearedEmpty && (remaining > 0 || (remaining === null && keepSaved && Number(row.dataset.savedRemaining) > 0))) {
      return {error: "Clear the empty leftovers confirmation before entering remaining food."};
    }
    if (consumed !== null) {
      if (served !== null && consumed > served) return {error: "Consumed weight exceeds served weight."};
      if (served !== null && remaining !== null && Math.abs(served - remaining - consumed) > 1e-6) {
        return {error: "Consumed weight must equal served weight minus remaining weight when all three are entered."};
      }
      return {grams: consumed};
    }
    if (served !== null) {
      return {grams: remaining === null ? served : served - remaining,
              description: remaining === null ? "Full serving on confirmation " : "Consumed from measured weights "};
    }
    if (remaining === null && row.dataset.savedConsumed !== undefined) {
      return {grams: Number(row.dataset.savedConsumed), description: "Saved consumed "};
    }
    return {error: "Enter a served or consumed weight for each food."};
  }

  function recalculate() {
    for (const checkbox of [estimate, remember].filter(Boolean)) {
      checkbox.disabled = list.children.length !== 1;
      if (checkbox.disabled) checkbox.checked = false;
    }
    const items = Array.from(list.children, row => {
      const selected = foods.get(row.querySelector(".food-choice").value);
      if (list.children.length > 1) row.clearPhotoEstimate();
      const {grams = null, description, error} = selected ? previewWeight(row) : {};
      const values = Object.fromEntries(Object.keys(fields).map(key => [key,
        grams == null || selected[key] == null ? null : selected[key] * grams / selected.reference_g]));
      row.querySelector(".food-nutrition").textContent = grams == null ? error || "" :
        (description ? description + format.format(grams) + " g · " : "") + nutrients(values);
      row.querySelector(".food-source").textContent = selected?.nutrition_source || "";
      row.querySelector(".remove-food").disabled = list.children.length === 1;
      return {row, foodId: selected?.id, grams, ...values};
    });
    const sum = key => items.every(item => item[key] != null)
      ? items.reduce((value, item) => value + item[key], 0) : null;
    const grams = sum("grams");
    $("mealTotal").textContent = "Meal total · " + (grams == null ? "—" : format.format(grams)) + " g · " +
      nutrients(Object.fromEntries(Object.keys(fields).map(key => [key, sum(key)])));
    previewMicronutrients(items);
  }

  function addRow(initial = {}, focus = false) {
    const row = $("foodRow").content.firstElementChild.cloneNode(true);
    const query = row.querySelector(".food-query");
    const choice = row.querySelector(".food-choice");
    const grams = row.querySelector("[name=grams]");
    const served = row.querySelector("[name=served_weight]");
    const remaining = row.querySelector("[name=remaining_weight]");
    const basis = row.querySelector("[name=portion_basis]");
    const portionSource = row.querySelector(".portion-source");
    const itemId = row.querySelector("[name=meal_item_id]");
    if (itemId) itemId.value = initial.item_id ?? "";
    if (initial.consumed_g != null && initial.item_id) row.dataset.savedConsumed = initial.consumed_g;
    if (initial.remaining_g != null && initial.item_id) row.dataset.savedRemaining = initial.remaining_g;
    let selected = initial.id || "";
    const existing = foods.get(selected);
    const savedWithDiscard = initial.served_g != null && initial.remaining_g != null && initial.consumed_g != null &&
      Math.abs(initial.served_g - initial.remaining_g - initial.consumed_g) > 1e-6;
    if (savedWithDiscard && initial.item_id) {
      row.dataset.savedWithDiscard = "yes";
      row.dataset.savedServed = initial.served_g;
    }
    const derived = initial.method === "weighed difference" || (initial.served_g != null &&
      initial.remaining_g == null && initial.served_g === initial.consumed_g);
    grams.value = derived ? "" : initial.grams ?? "";
    served.value = initial.served_g ?? "";
    remaining.value = savedWithDiscard ? "" : initial.remaining_g ?? "";
    const servedBasis = initial.served_basis ?? initial.method;
    if (buttonCapture && basis && (servedBasis === "serving" || photoWeightLabels.has(servedBasis))) {
      basis.value = servedBasis;
      portionSource.textContent = servedBasis === "serving" ? "Estimated from the standard serving." : photoWeightLabels.get(servedBasis);
    }
    if (!existing && initial.name) query.value = initial.name;

    let revision = 0;
    row.applyEstimate = ({grams: amount, method, label}) => {
      served.value = amount;
      basis.value = method;
      portionSource.textContent = label;
    };
    row.clearPhotoEstimate = () => {
      if (!buttonCapture && photoWeightLabels.has(basis?.value)) {
        revision++;
        row.applyEstimate(typicalServing(foods.get(selected)));
      }
    };
    async function estimatePortion() {
      const token = ++revision;
      const food = foods.get(selected);
      if (!form.dataset.estimate || !food || itemId?.value) return;
      remaining.value = "";
      if (!food.id.startsWith("legacy:") || list.children.length !== 1) {
        row.applyEstimate(typicalServing(food));
        recalculate();
        return;
      }
      row.applyEstimate({grams: "", method: "", label: "Estimating weight from the photo…"});
      recalculate();
      try {
        const response = await fetch(form.dataset.estimate + "?" + new URLSearchParams({food_id: food.id}));
        if (!response.ok) return;
        const portion = await response.json();
        const label = photoWeightLabels.get(portion.method);
        if (token !== revision || !row.isConnected || list.children.length !== 1 ||
            !Number.isFinite(portion.grams) || portion.grams <= 0 || !label) return;
        row.applyEstimate({...portion, label});
        recalculate();
      } catch (_) {
        // Use the catalog serving if the estimate request fails.
      } finally {
        if (token === revision && row.isConnected && !basis.value) {
          row.applyEstimate(typicalServing(food));
          recalculate();
        }
      }
    }
    row.estimateMissingWeight = () => {
      if (remaining?.value === "" && (basis?.value === "serving" || (served.value === "" && grams.value === ""))) {
        estimatePortion();
      }
    };

    function filter() {
      const term = query.value.trim().toLowerCase();
      const matchesTerm = food => food.name.toLowerCase().includes(term) || (food.alias || "").toLowerCase().includes(term);
      const alternatives = suggested.filter(matchesTerm);
      const personalized = personal.filter(food => matchesTerm(food) && !alternatives.includes(food));
      const highlighted = [...alternatives, ...personalized];
      const matches = [...foods.values()].filter(food => matchesTerm(food) && !highlighted.includes(food)).slice(0, 40);
      const current = foods.get(selected);
      if (current && !matches.includes(current) && !highlighted.includes(current)) matches.unshift(current);
      choice.replaceChildren(new Option(matches.length || highlighted.length ? "Choose a food" : "No matches", ""));
      for (const [label, groupFoods] of [["Recognition suggestions", alternatives], ["Personalized suggestions", personalized]]) {
        if (!groupFoods.length) continue;
        const group = document.createElement("optgroup");
        group.label = label;
        for (const food of groupFoods) group.append(new Option(food.name, food.id));
        choice.append(group);
      }
      for (const food of matches) {
        const origin = food.id.startsWith("indb:") ? " · INDB" : food.id.startsWith("custom:") ? " · Custom" : "";
        choice.add(new Option(food.name + origin, food.id));
      }
      choice.value = current ? selected : "";
    }
    query.addEventListener("input", filter);
    query.addEventListener("keydown", event => {
      if (event.key === "Enter") {
        event.preventDefault();
        choice.focus();
      }
    });
    choice.addEventListener("change", () => {
      revision++;
      if (previewUrl && !itemId?.value && selected && choice.value !== selected) {
        for (const input of [grams, served, remaining]) input.value = "";
        basis.value = "";
        portionSource.textContent = "";
      }
      selected = choice.value;
      recalculate();
      estimatePortion();
    });
    for (const input of [grams, served, remaining].filter(Boolean)) input.addEventListener("input", () => {
      revision++;
      if (basis && (!buttonCapture || input === served)) {
        basis.value = "";
        portionSource.textContent = "";
      }
      recalculate();
    });
    row.querySelector(".remove-food").addEventListener("click", () => {
      row.remove();
      recalculate();
      if (list.children.length === 1) list.firstElementChild.estimateMissingWeight();
      $("addFood").focus();
    });
    filter();
    list.append(row);
    if (existing && !buttonCapture && !itemId?.value && initial.grams == null && served.value === "") estimatePortion();
    recalculate();
    if (focus) query.focus();
    return row;
  }

  const initial = JSON.parse($("initialFoods").textContent);
  if (initial.length) initial.forEach(item => addRow(item));
  else addRow();
  $("addFood").onclick = () => addRow({}, true);
  estimate?.addEventListener("change", recalculate);

  const dialog = $("customDialog");
  const custom = $("customForm");
  $("openCustom").onclick = () => {
    $("customError").textContent = "";
    dialog.showModal();
  };
  $("cancelCustom").onclick = () => dialog.close();
  $("addMicro").onclick = () => {
    const row = $("microRow").content.firstElementChild.cloneNode(true);
    row.querySelector("button").onclick = () => row.remove();
    $("microRows").append(row);
    row.querySelector("input").focus();
  };

  async function submit(form, url, alert, submitter) {
    const body = submitter ? new FormData(form, submitter) : new FormData(form);
    const buttons = [...form.querySelectorAll("button[type=submit]")];
    buttons.forEach(button => button.disabled = true);
    alert.textContent = "";
    try {
      const response = await fetch(url, {method: "POST", body});
      if (!response.headers.get("content-type")?.includes("application/json")) {
        throw new Error("Could not save this entry. Check the inputs and try again.");
      }
      const result = await response.json();
      if (!response.ok) throw new Error(result.error);
      return result;
    } catch (error) {
      alert.textContent = error.message;
    } finally {
      buttons.forEach(button => button.disabled = false);
    }
  }

  custom.onsubmit = async event => {
    event.preventDefault();
    const food = await submit(custom, custom.action, $("customError"));
    if (!food) return;
    foods.set(food.id, food);
    const empty = [...list.children].find(row => !row.querySelector(".food-choice").value);
    const row = addRow({id: food.id});
    if (empty) empty.replaceWith(row);
    recalculate();
    custom.reset();
    $("microRows").replaceChildren();
    dialog.close();
    row.querySelector("[name=grams]").focus();
  };
  form.onsubmit = async event => {
    event.preventDefault();
    const result = await submit(form, form.action, $("mealError"), event.submitter);
    if (result) location.assign(result.location);
  };
})();
