(() => {
  const $ = id => document.getElementById(id);
  const foods = new Map(JSON.parse($("mealCatalog").textContent).map(food => [food.id, food]));
  const list = $("mealItems");
  const form = $("mealForm");
  const previewUrl = form.dataset.preview;
  const buttonCapture = form.hasAttribute("data-button-capture");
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

  function recalculate() {
    for (const checkbox of [estimate, remember].filter(Boolean)) {
      checkbox.disabled = list.children.length !== 1;
      if (checkbox.disabled) checkbox.checked = false;
    }
    const items = Array.from(list.children, row => {
      const selected = foods.get(row.querySelector(".food-choice").value);
      if (list.children.length > 1) row.clearPhotoEstimate();
      const rawWeight = row.querySelector("[name=grams]").valueAsNumber;
      let served = row.querySelector("[name=served_weight]")?.valueAsNumber ?? NaN;
      const left = row.querySelector("[name=remaining_weight]")?.valueAsNumber ?? NaN;
      if (!estimate?.checked && !Number.isFinite(served)) served = Number(row.dataset.savedServed);
      let weight = rawWeight;
      let description = "";
      if (estimate?.checked && served >= 0 && !Number.isFinite(left) && !Number.isFinite(weight)) {
        weight = Math.round(served * (1 - Number(estimate.dataset.remaining) / 100) * 1000) / 1000;
        description = "Estimated consumed ";
      } else if (!Number.isFinite(weight) && served >= left && left >= 0) {
        weight = served - left;
        description = "Consumed from measured weights ";
      } else if (!estimate?.checked && !Number.isFinite(weight) && row.dataset.savedConsumed !== undefined) {
        weight = Number(row.dataset.savedConsumed);
        description = "Saved consumed ";
      }
      const grams = selected && weight >= (previewUrl ? 0 : .001) ? weight : null;
      const values = Object.fromEntries(Object.keys(fields).map(key => [key,
        grams == null || selected[key] == null ? null : selected[key] * grams / selected.reference_g]));
      row.querySelector(".food-nutrition").textContent = grams == null ? "" :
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
    if (initial.grams != null && initial.item_id) row.dataset.savedConsumed = initial.grams;
    if (initial.served_g != null && initial.item_id) row.dataset.savedServed = initial.served_g;
    let selected = initial.id || "";
    const existing = foods.get(selected);
    grams.value = initial.grams ?? (previewUrl ? "" : existing?.serving_g ?? "");
    if (served) served.value = initial.served_g ?? "";
    if (remaining) remaining.value = initial.remaining_g ?? "";
    if (buttonCapture && basis && (initial.method === "serving" || photoWeightLabels.has(initial.method))) {
      basis.value = initial.method;
      portionSource.textContent = initial.method === "serving" ? "Estimated from the standard serving." : photoWeightLabels.get(initial.method);
    }
    if (!existing && initial.name) query.value = initial.name;

    let revision = 0;
    let followServed = Boolean(!buttonCapture && served && !itemId?.value && initial.grams == null);
    function syncConsumed() {
      if (!followServed) return;
      grams.value = estimate?.checked || served.value === "" ? "" :
        Math.max(0, Math.round((served.valueAsNumber - (remaining.valueAsNumber || 0)) * 1000) / 1000);
    }
    row.syncConsumed = syncConsumed;
    row.applyEstimate = ({grams: amount, method, label}) => {
      served.value = amount;
      basis.value = method;
      portionSource.textContent = label;
      syncConsumed();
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
      if (!served || !food || itemId?.value) return;
      followServed = !buttonCapture;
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
      if (input === grams) followServed = false;
      else syncConsumed();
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
    if (existing && followServed) {
      if (served.value === "") estimatePortion();
      else syncConsumed();
    }
    recalculate();
    if (focus) query.focus();
    return row;
  }

  const initial = JSON.parse($("initialFoods").textContent);
  if (initial.length) initial.forEach(item => addRow(item));
  else addRow();
  $("addFood").onclick = () => addRow({}, true);
  estimate?.addEventListener("change", () => {
    for (const row of list.children) row.syncConsumed();
    recalculate();
  });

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
