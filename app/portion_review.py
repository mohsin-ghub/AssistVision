"""Food-by-food quantities for confirmed meals."""
import math

from meal_catalog import number


def saved_quantity(item, portion):
    if portion:
        return portion
    grams, eaten_pct = item["grams"], item["eaten_pct"]
    if grams is None or eaten_pct is None:
        return None
    consumed = round(grams * eaten_pct / 100, 6)
    return {"served_g": grams, "remaining_g": round(grams - consumed, 6),
            "consumed_g": consumed, "method": item["quantity"] or "manual"}


def quantities(form, count, estimate, saved=None):
    fields = [form.getlist(key) or [""] * count for key in ("served_weight", "remaining_weight", "grams")]
    if any(len(values) != count for values in fields):
        raise ValueError("Enter quantities separately for each food.")
    bases = form.getlist("portion_basis") or [""] * count
    if len(bases) != count:
        raise ValueError("Enter quantities separately for each food.")
    image_estimate = form.get("use_image_portion") == "yes"
    if image_estimate and (count != 1 or estimate.get("status") != "estimated"):
        raise ValueError("An image estimate is available only for one food with a usable photo pair.")
    result = []
    for index, (raw_served, raw_left, raw_eaten) in enumerate(zip(*fields)):
        served = number(raw_served, "Served weight")
        left = number(raw_left, "Remaining weight")
        eaten = number(raw_eaten, "Consumed weight")
        previous = saved[index] if saved else None
        if previous and not image_estimate and left is None:
            if served is None and eaten is None:
                result.append(dict(previous))
                continue
            # Older records could include discarded food in addition to leftovers.
            old_left = previous["remaining_g"]
            if (old_left is not None and served is not None and eaten is not None
                    and (served, eaten) == (previous["served_g"], previous["consumed_g"])
                    and abs(served - old_left - eaten) > 1e-6):
                result.append(dict(previous))
                continue
        if served is not None and left is not None and left > served:
            raise ValueError("Remaining weight exceeds served weight. Include any additional servings.")
        method = "manual"
        if image_estimate:
            if served is None or left is not None or eaten is not None:
                raise ValueError("To use the image estimate, enter served weight and leave remaining and consumed weights blank.")
            estimated = served * (1 - estimate["remaining_pct"] / 100)
            eaten = min(served, math.floor(estimated * 1000 + 0.5) / 1000)
            left = served - eaten
            method = "image estimate"
        elif eaten is None:
            if served is None:
                raise ValueError("Enter a served or consumed weight for each food.")
            eaten = served if left is None else served - left
            if left is not None:
                method = "weighed difference"
        elif served is not None:
            if eaten > served:
                raise ValueError("Consumed weight exceeds served weight.")
            if left is not None and abs(served - left - eaten) > 1e-6:
                raise ValueError("Consumed weight must equal served weight minus remaining weight when all three are entered.")
        part = {"served_g": served, "remaining_g": left, "consumed_g": eaten, "method": method}
        if (method == "manual" and served == eaten and left in (None, 0)
                and bases[index] in ("mat", "plate", "overhead marker", "apple marker", "serving", "reference portion")):
            part["method"] = bases[index]
        if previous and all(part[key] == previous[key] for key in ("served_g", "remaining_g", "consumed_g")):
            part["method"] = previous["method"]
        result.append(part)
    return result
