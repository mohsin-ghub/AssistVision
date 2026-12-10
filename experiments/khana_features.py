"""Offline SigLIP feature extraction for the Khana development experiment."""
import hashlib
import json
import time
from pathlib import Path

import cv2
import numpy as np

import evaluate_khana_siglip as baseline
from evaluate_khana_siglip import food_id

OUT = baseline.LOCAL / "siglip_4b"
BASE = baseline.LOCAL / "siglip_baseline_v1"


def records(split):
    if split not in ("reference", "validation"):
        raise ValueError(split)
    rows = [json.loads(line) for line in (baseline.DATASET / (split + ".jsonl")).read_text().splitlines()]
    return [r for r in rows if r["mapping_status"] == "direct"]


def picture(row, split):
    path = (baseline.DATASET / row["path"]).resolve()
    if row["split"] != split or not path.is_relative_to((baseline.DATASET / "images" / split).resolve()):
        raise ValueError(row["path"])
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != row["sha256"]:
        raise ValueError(path)
    return food_id._image(cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR))


def encode(images, model, processor):
    import torch
    with torch.no_grad():
        pixels = processor(images=images, return_tensors="pt")
        vec = food_id._pooled(model.get_image_features(**pixels))
        return torch.nn.functional.normalize(vec, dim=-1).numpy()


def main():
    baseline.offline()
    from huggingface_hub import try_to_load_from_cache
    model, processor = food_id._load()
    ref, val = records("reference"), records("validation")
    assert len(ref) == 900 and len(val) == 270
    for field in ("sha256", "group_id", "normalized_pixel_sha256"):
        assert not {r[field] for r in ref}.intersection(r[field] for r in val)
    meta = json.loads((BASE / "provenance.json").read_text())
    assert Path(try_to_load_from_cache(food_id.MODEL, "config.json")).parent.name == meta["model_revision"]
    assert baseline.digest(baseline.SOURCE.read_bytes()) == meta["recognizer_sha256"]
    OUT.mkdir(exist_ok=True)
    config = dict(baseline=meta, preprocessing=processor.image_processor.to_dict(), dimensions=768,
                  reference_manifest=baseline.digest((baseline.DATASET / "reference.jsonl").read_bytes()),
                  validation_manifest=baseline.digest((baseline.DATASET / "validation.jsonl").read_bytes()))
    serialized = json.dumps(config, sort_keys=True, indent=2, default=str)
    stamp = OUT / "configuration.json"
    if stamp.exists() and stamp.read_text() != serialized:
        raise ValueError("feature cache configuration mismatch")
    stamp.write_text(serialized)
    for split, rows, batch in (("reference", ref, 8), ("validation", val, 1)):
        folder = OUT / split
        folder.mkdir(exist_ok=True)
        def output(row):
            return folder / row["catalog_key"] / (row["sha256"] + ".npz")
        pending = [r for r in rows if not output(r).exists()]
        for start in range(0, len(pending), batch):
            group = pending[start:start+batch]
            images = [picture(r, split) for r in group]
            begin = time.perf_counter()
            views = food_id.crops(images[0]) if split == "validation" else images
            features = encode(views, model, processor)
            elapsed = time.perf_counter()-begin
            for i, row in enumerate(group):
                target = output(row)
                target.parent.mkdir(exist_ok=True)
                tmp = target.with_suffix(".tmp")
                with tmp.open("wb") as stream:
                    np.savez(stream, features=features if split=="validation" else features[i:i+1], seconds=elapsed/len(group))
                tmp.replace(target)
            if start % (batch*25) == 0:
                print(split, len(rows)-len(pending)+start+len(group), "/", len(rows), flush=True)

if __name__ == "__main__":
    main()
