"""Experimental offline recognition. See khana_compare.py for validation and selection."""
import json
from pathlib import Path
import numpy as np
from khana_features import OUT, BASE, encode, records, baseline, food_id

DESCRIPTIONS = Path(__file__).with_name("food_descriptions.txt")


def unit(x):
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-12)


def standard(x):
    return (x-x.mean()) / max(x.std(), 1e-6)


def bank(enhanced=True):
    import torch
    from huggingface_hub import try_to_load_from_cache
    config=json.loads((OUT/"configuration.json").read_text())["baseline"]
    if (Path(try_to_load_from_cache(food_id.MODEL,"config.json")).parent.name != config["model_revision"]
        or baseline.digest(baseline.CATALOG.read_bytes()) != config["catalog_sha256"]
        or baseline.digest(baseline.SOURCE.read_bytes()) != config["recognizer_sha256"]):
        raise ValueError("Model, recognizer or catalog differs from the feature cache")
    model, proc = food_id._load()
    labels = json.loads((BASE/"provenance.json").read_text())["catalog_labels"]
    original = food_id._text_embeddings(labels)
    if not enhanced:
        return labels,original,None,model,proc
    descriptions = dict(line.split("|", 1) for line in DESCRIPTIONS.read_text(encoding="utf-8-sig").splitlines())
    assert set(descriptions) == set(labels)
    key = baseline.digest(DESCRIPTIONS.read_bytes() + (OUT/"configuration.json").read_bytes())
    cache = OUT / ("text_v1_" + key + ".npy")
    if not cache.exists():
        vectors = [original.numpy()]
        for template in ("a photo of {name}: {desc}.", "a plate of {desc}, called {name}."):
            texts = [template.format(name=n, desc=descriptions[n]) for n in labels]
            inputs = proc(text=texts, padding="max_length", truncation=True, return_tensors="pt")
            with torch.no_grad():
                vectors.append(unit(food_id._pooled(model.get_text_features(**inputs)).numpy()))
        with cache.with_suffix(".tmp").open("wb") as f:
            np.save(f, unit(np.mean(vectors, axis=0)))
        cache.with_suffix(".tmp").replace(cache)
    return labels, original, torch.from_numpy(np.load(cache)), model, proc


def probabilities(features, text, model):
    import torch
    with torch.no_grad():
        logits = torch.from_numpy(features) @ text.T
        return torch.sigmoid(logits*model.logit_scale.exp()+model.logit_bias).numpy()


def references(labels):
    rows = records("reference")
    keys = sorted({r["catalog_key"] for r in rows})
    groups = []
    for key in keys:
        vectors = [np.load(OUT/"reference"/key/(r["sha256"]+".npz"))["features"][0]
                   for r in rows if r["catalog_key"] == key]
        if len(vectors)!=100 or not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-5):
            raise ValueError(key)
        groups.append(vectors)
    array = np.array(groups)
    return np.array([labels.index(k) for k in keys]), unit(array.mean(axis=1)), array


def evidence(feature, prototypes, images):
    return {"prototype":feature @ prototypes.T,
            "neighbor":np.max(np.einsum("cnd,d->cn", images, feature), axis=1)}


def rerank(matrix, indices, visual, weight):
    # Rearrange complete class columns only within the reference-supported group.
    # Each position retains its original score, including competition with unsupported foods.
    if weight == 0:
        return matrix
    best = matrix.max(axis=0)[indices]
    text_logits = np.log(np.clip(best,1e-7,1-1e-7)/np.clip(1-best,1e-7,1))
    mix = (1-weight)*standard(text_logits) + weight*standard(visual)
    result = matrix.copy()
    result[:,indices[np.argsort(-mix,kind="stable")]] = matrix[:,indices[np.argsort(-best,kind="stable")]]
    return result


def ranking(matrix):
    best = matrix.max(axis=0)
    raw = np.argsort(-best, kind="stable")
    fallback = int(matrix[0].argmax())
    if matrix[0,fallback] < food_id.MIN_CROP_FALLBACK_SCORE <= best[raw[0]]:
        fallback = int(raw[0])
    eligible = [int(i) for i in raw if best[i]>=food_id.THRESHOLD or i==fallback][:food_id.MAX_ITEMS]
    if fallback not in eligible:
        eligible[-1]=fallback
        eligible.sort(key=lambda i:(-best[i],i))
    first = eligible[0]
    return first, raw[:3], eligible[:3], float(best[first]), float(best[first]-max(np.delete(best,first)))


def decision(score, margin, thresholds):
    return "confirmation_required" if score<thresholds[0] or margin<thresholds[1] else "identified"


def recognize(image, config, state):
    labels, original, enhanced, model, proc, ref = state
    views = [image] if config["crop"]=="whole" else food_id.crops(image)
    features = encode(views,model,proc)
    matrix = probabilities(features,enhanced if config["enhanced"] else original,model)
    if config["weight"]:
        indices, prototypes, images = ref
        visual = evidence(features[0],prototypes,images)[config["method"]]
        matrix = rerank(matrix,indices,visual,config["weight"])
    first, raw, shortlist, score, margin = ranking(matrix)
    return dict(food=labels[first],raw_top3=[labels[i] for i in raw],shortlist=[labels[i] for i in shortlist],
                score=score,margin=margin,status=decision(score,margin,config["thresholds"]))


def state(config):
    loaded = bank(config["enhanced"])
    return (*loaded,references(loaded[0]) if config["weight"] else None)


if __name__ == "__main__":
    import argparse
    import cv2
    parser=argparse.ArgumentParser()
    parser.add_argument("image",type=Path)
    args=parser.parse_args()
    baseline.offline()
    config=json.loads((OUT/"selected.json").read_text())
    image=cv2.imdecode(np.frombuffer(args.image.read_bytes(),np.uint8),cv2.IMREAD_COLOR)
    if image is None:
        parser.error("image could not be decoded")
    print(json.dumps(recognize(food_id._image(image),config,state(config)),indent=2))
