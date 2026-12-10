"""Whole-image SigLIP recognition with a focused check for uncertain photos."""
import numpy as np

import food_id

MIN_SCORE = 0.10
MIN_MARGIN = 0.05
MIN_FOCUSED_SCORE = 0.30
MIN_FOCUSED_MARGIN = 0.10


def identify_whole(image, names, *, on_embedding=None, diagnostics=None):
    if not names:
        raise ValueError("food list is empty")
    options = {"on_embedding": on_embedding} if on_embedding is not None else {}
    photo = food_id._image(image)
    scores = food_id.scores([photo], names, **options)[0]
    if diagnostics is not None:
        diagnostics.append(food_id.score_summary("whole", scores, names))
    ranked = np.argsort(-scores, kind="stable")
    first = ranked[0]
    margin = float(scores[first] - scores[ranked[1]]) if len(ranked) > 1 else float(scores[first])
    review = float(scores[first]) < MIN_SCORE or margin < MIN_MARGIN
    # A portrait capture often includes the table above and below the plate.
    # Compare a central food crop and the whole frame before accepting a mixed dish.
    w, h = photo.size
    mixed_dish_suspected = False
    if (review or scores[first] < 0.5) and w >= 224 and h >= 1.5 * w and "rice" in names:
        sides = [s for s in ("dal", "kootu", "sambar", "rasam", "mixed vegetable curry", "fish curry", "chicken curry") if s in names]
        if sides:
            candidates = [*names, *("white rice with " + s for s in sides)]
            focused = photo.crop((0, round(h * 0.26), w, round(h * 0.83)))
            full, crop = food_id.scores([photo, focused], candidates)
            if diagnostics is not None:
                diagnostics.extend((food_id.score_summary("mixed_whole", full, candidates),
                                    food_id.score_summary("mixed_crop", crop, candidates)))
            best, second = np.argsort(-crop, kind="stable")[:2]
            if best >= len(names) and crop[best] >= .70 and full[best] >= .60 and crop[best] - crop[second] >= .08:
                return [{"name": name, "score": None} for name in ("rice", sides[best - len(names)])], False
            if full[len(names):].max() > scores[first]:
                review = mixed_dish_suspected = True
    if review and not mixed_dish_suspected and min(w, h) >= 448:
        views = food_id.crops(photo, windows=((0.5, 0.25),))[1:]
        focused_scores = food_id.scores(views, names).max(axis=0)
        if diagnostics is not None:
            diagnostics.append(food_id.score_summary("focused", focused_scores, names))
        focused_rank = np.argsort(-focused_scores, kind="stable")
        best = focused_rank[0]
        runner_up = focused_scores[focused_rank[1]] if len(names) > 1 else 0
        if focused_scores[best] >= MIN_FOCUSED_SCORE and focused_scores[best] - runner_up >= MIN_FOCUSED_MARGIN:
            if best == first:
                return [{"name": names[best], "score": round(float(focused_scores[best]), 3)}], False
            # A strong crop can reorder suggestions, but disagreement still needs review.
            scores = np.maximum(scores, focused_scores)
            ranked = np.argsort(-scores, kind="stable")
    # A single view always keeps its top label under the existing fallback rule.
    if not review:
        ranked = [index for index in ranked if index == first or scores[index] >= food_id.THRESHOLD]
    return [{"name": names[index], "score": round(float(scores[index]), 3)}
            for index in ranked[:3]], review
