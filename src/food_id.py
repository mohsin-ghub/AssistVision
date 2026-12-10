"""Food identification with the cached SigLIP image-text model."""
from __future__ import annotations

from threading import Lock
import hashlib

import numpy as np
from PIL import Image

MODEL = "google/siglip-base-patch16-224"
PROMPT = "a photo of {}, a type of food."
THRESHOLD = 0.85
MIN_CROP_FALLBACK_SCORE = 0.5
MAX_ITEMS = 6

class FoodIdUnavailable(RuntimeError):
    pass

_lock = Lock()
_text_lock = Lock()
_model = None
_processor = None
_text_cache = {}


def available() -> bool:
    try:
        import torch  # noqa: F401
        import transformers  # noqa: F401
    except Exception:
        return False
    return True


def _load():
    global _model, _processor
    if _model is None:
        with _lock:
            if _model is None:
                from transformers import AutoModel, AutoProcessor
                try:
                    processor = AutoProcessor.from_pretrained(MODEL, local_files_only=True)
                    model = AutoModel.from_pretrained(MODEL, local_files_only=True)
                except OSError:
                    processor = AutoProcessor.from_pretrained(MODEL)
                    model = AutoModel.from_pretrained(MODEL)
                model.eval()
                _processor, _model = processor, model
    return _model, _processor


def crops(img: Image.Image, *, windows=((0.5, 0.25), (0.33, 0.22))) -> list[Image.Image]:
    image = img.convert("RGB")
    width, height = image.size
    result = [image]
    for frac, step in windows:
        positions_x = [k * step for k in range(int((1 - frac + 1e-6) / step) + 1)]
        positions_y = [k * step for k in range(int((1 - frac + 1e-6) / step) + 1)]
        for y in positions_y:
            for x in positions_x:
                left, top = int(round(x * width)), int(round(y * height))
                right, bottom = int(round((x + frac) * width)), int(round((y + frac) * height))
                result.append(image.crop((left, top, min(width, right), min(height, bottom))))
    return result


def _pooled(features):
    pooled = getattr(features, "pooler_output", features)
    if pooled is None:
        pooled = features.last_hidden_state[:, 0]
    return pooled


def _text_embeddings(names):
    key = tuple(names)
    model, processor = _load()
    with _text_lock:
        if key not in _text_cache:
            text = processor(text=[PROMPT.format(name) for name in key], padding="max_length",
                             truncation=True, return_tensors="pt")
            import torch
            with torch.no_grad():
                features = _pooled(model.get_text_features(**text))
                _text_cache[key] = torch.nn.functional.normalize(features, dim=-1)
        return _text_cache[key]


def image_embeddings(images):
    model, processor = _load()
    import torch
    inputs = processor(images=[image if isinstance(image, Image.Image) else _image(image) for image in images],
                       return_tensors="pt")
    with torch.no_grad():
        return torch.nn.functional.normalize(_pooled(model.get_image_features(**inputs)), dim=-1)


def embedding_key():
    model, processor = _load()
    config = processor.image_processor.to_json_string()
    revision = getattr(model.config, "_commit_hash", None) or "local"
    return f"{MODEL}@{revision}:rgb-whole:{hashlib.sha256(config.encode()).hexdigest()}"


def scores(images: list[Image.Image], names, *, on_embedding=None) -> np.ndarray:
    names = tuple(names)
    if not images or not names:
        return np.empty((len(images), len(names)), dtype=np.float32)
    model, _ = _load()
    import torch
    with torch.no_grad():
        image_features = image_embeddings(images)
        if on_embedding is not None:
            on_embedding(image_features[0].cpu().numpy(), embedding_key())
        text_features = _text_embeddings(names)
        logits = image_features @ text_features.T
        if getattr(model, "logit_scale", None) is not None:
            logits = logits * model.logit_scale.exp()
        if getattr(model, "logit_bias", None) is not None:
            logits = logits + model.logit_bias
        return torch.sigmoid(logits).cpu().numpy()


def _image(img) -> Image.Image:
    if isinstance(img, Image.Image):
        return img.convert("RGB")
    array = np.asarray(img)
    if array.ndim == 2:
        return Image.fromarray(array).convert("RGB")
    return Image.fromarray(array[..., :3][:, :, ::-1].copy()).convert("RGB")


def score_summary(stage, values, names):
    ranked = np.argsort(-values, kind="stable")
    margin = values[ranked[0]] - values[ranked[1]] if len(ranked) > 1 else values[ranked[0]]
    return {
        "stage": stage,
        "top5": [{"name": names[i], "score": float(values[i])} for i in ranked[:5]],
        "margin": float(margin),
    }


def identify(img, names, threshold=THRESHOLD, max_items=MAX_ITEMS, *, diagnostics=None) -> list[dict]:
    names = list(names)
    if not names:
        return []
    image_scores = scores(crops(_image(img)), names)
    best = image_scores.max(axis=0)
    if diagnostics is not None:
        diagnostics.extend((score_summary("whole", image_scores[0], names),
                            score_summary("best_across_views", best, names)))
    whole_top = int(image_scores[0].argmax())
    crop_top = int(best.argmax())
    fallback = whole_top
    if image_scores[0, whole_top] < MIN_CROP_FALLBACK_SCORE <= best[crop_top]:
        fallback = crop_top
    candidates = {i for i, score in enumerate(best) if score >= threshold}
    candidates.add(fallback)
    ranked = sorted(candidates, key=lambda i: (-float(best[i]), i))
    if max_items <= 0:
        return []
    if len(ranked) > max_items:
        ranked = ranked[:max_items]
        if fallback not in ranked:
            ranked[-1] = fallback
            ranked.sort(key=lambda i: (-float(best[i]), i))
    return [{"name": names[i], "score": round(float(best[i]), 3)} for i in ranked]


def classify_regions(regions: list[Image.Image], names) -> list[str]:
    names = list(names)
    if not names:
        return []
    region_scores = scores([_image(region) for region in regions], names)
    return [names[int(row.argmax())] for row in region_scores]
