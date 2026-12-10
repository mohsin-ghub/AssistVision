"""Prepare a frozen, local Khana pilot without changing the application.

Run with the existing app virtual environment:
    python experiments/prepare_khana.py PATH_TO_DATASET.TAR.GZ
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import shutil
import struct
import tarfile
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import cv2
import numpy as np
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / "data" / "khana_local"
SEED = "assistvision-khana-pilot-v1-20261202"
PILOT = {
    "idli": "idli", "idiyappam": "idiyappam", "uttapam": "uttapam",
    "poha": "poha", "chapati": "chapati", "dhokla": "dhokla",
    "aloo gobi": "aloo gobi", "palak paneer": "palak paneer",
    "egg curry": "anda curry", "vada": "medu vada", "pongal": "pongal",
    "biryani": "biryani", "khichdi": "dal khichdi",
    "dosa": "dosa", "rice": "plain rice", "sambar": "sambar",
}
REVIEW = {
    "vada": "Original label is medu vada. It covers only that subtype of the catalog's vada.",
    "pongal": "Archive label does not distinguish savory and sweet. Confirm the preparation before catalog use.",
    "biryani": "Archive label does not verify ingredients for each image. Keep variant and nutrition assumptions separate.",
    "khichdi": "Original label is dal khichdi. Confirm recipe compatibility with the generic catalog row.",
}
TARGETS = {"reference": 100, "validation": 30, "test": 50}
SPLIT_DIRS = {"train": "reference", "val": "validation", "validation": "validation", "test": "test"}
IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp"}
OUTPUT_TYPES = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}
MAX_IMAGE_BYTES = 20 * 1024**2
PHASH_DISTANCE = 6
DHASH_DISTANCE = 12
STRONG_PHASH_DISTANCE = 3


class HashingReader:
    def __init__(self, raw):
        self.raw = raw
        self.sha256 = hashlib.sha256()
        self.bytes_read = 0

    def read(self, size=-1):
        chunk = self.raw.read(size)
        self.sha256.update(chunk)
        self.bytes_read += len(chunk)
        return chunk


@dataclass
class Candidate:
    member: str
    source_label: str
    food: str
    source_split: str | None
    path: Path
    suffix: str
    file_hash: str
    pixel_hash: str
    views: tuple[tuple[int, int], ...]
    width: int
    height: int
    size: int
    pixel_quality: float


def bit_hash(bits):
    return int.from_bytes(np.packbits(bits.reshape(-1)).tobytes(), "big")


def visual_hashes(gray):
    low = np.asarray(gray.resize((32, 32), Image.Resampling.LANCZOS), dtype=np.float32)
    coeffs = cv2.dct(low)[:8, :8].reshape(-1)
    phash = bit_hash(coeffs > np.median(coeffs[1:]))
    diffs = np.asarray(gray.resize((9, 8), Image.Resampling.LANCZOS))
    return phash, bit_hash(diffs[:, 1:] > diffs[:, :-1])


def inspect_image(blob):
    with Image.open(io.BytesIO(blob)) as image:
        image_format = image.format
        image.verify()
    with Image.open(io.BytesIO(blob)) as image:
        if image_format not in OUTPUT_TYPES or getattr(image, "n_frames", 1) != 1:
            raise ValueError("unsupported_image_format")
        if min(image.size) < 128 or max(image.size) > 4096:
            raise ValueError("image_dimensions")
        rgb = ImageOps.exif_transpose(image).convert("RGB")
    width, height = rgb.size
    gray = rgb.convert("L")
    if np.asarray(gray.resize((64, 64), Image.Resampling.LANCZOS)).std() < 3:
        raise ValueError("nearly_blank_image")
    pixel_hash = hashlib.sha256(struct.pack(">II", width, height) + rgb.tobytes()).hexdigest()
    hash_views = (visual_hashes(gray), visual_hashes(ImageOps.mirror(gray)))
    sharpness = cv2.Laplacian(np.asarray(gray.resize((128, 128))), cv2.CV_32F).var()
    return OUTPUT_TYPES[image_format], pixel_hash, hash_views, width, height, float(sharpness)


def archive_parts(name):
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
        raise ValueError(f"unsafe archive member name: {name!r}")
    return path.parts


def scan_archive(archive, staging):
    by_upstream = {source: canonical for canonical, source in PILOT.items()}
    inventory, source_splits, file_counts = Counter(), Counter(), Counter()
    candidates, excluded, split_files = [], [], []
    paths = set()
    archive_bytes = archive.stat().st_size
    with archive.open("rb") as raw:
        reader = HashingReader(raw)
        with gzip.GzipFile(fileobj=reader) as compressed:
            with tarfile.open(fileobj=compressed, mode="r|", bufsize=1024**2) as tree:
                for member in tree:
                    parts = archive_parts(member.name)
                    if not member.isfile():
                        file_counts["non_regular"] += 1
                        continue
                    basename = parts[-1]
                    if basename.startswith(".") or "__MACOSX" in parts:
                        file_counts["system_metadata"] += 1
                        continue
                    stem = PurePosixPath(basename).stem.lower()
                    suffix = PurePosixPath(basename).suffix.lower()
                    if stem in {*SPLIT_DIRS, "splits", "split", "train_list", "test_list", "val_list"}:
                        split_files.append(member.name)
                    if len(parts) < 3 or (suffix and suffix not in IMAGE_TYPES):
                        file_counts["other_files"] += 1
                        continue
                    # The publisher omitted filename extensions. Pillow checks the file contents.
                    parents = parts[1:-1] if parts[0].casefold() in {"khana", "dataset"} else parts[:-1]
                    split = next((SPLIT_DIRS[x.casefold()] for x in parents if x.casefold() in SPLIT_DIRS), None)
                    label = next((x for x in parents if x.casefold() not in SPLIT_DIRS), "")
                    inventory[label] += 1
                    file_counts["image_members"] += 1
                    if label not in by_upstream:
                        continue
                    food = by_upstream[label]
                    source_splits[split or "unassigned"] += 1
                    if member.name in paths:
                        raise ValueError(f"repeated pilot archive member path: {member.name}")
                    paths.add(member.name)
                    if member.size > MAX_IMAGE_BYTES:
                        excluded.append(dict(member=member.name, food=food, reason="oversized_image"))
                        continue
                    with tree.extractfile(member) as stream:
                        blob = stream.read()
                    try:
                        suffix, pixel_hash, views, width, height, quality = inspect_image(blob)
                    except (OSError, SyntaxError, Image.DecompressionBombError, ValueError) as error:
                        reason = str(error) if type(error) is ValueError else "decode_error"
                        excluded.append(dict(member=member.name, food=food, reason=reason))
                        continue
                    target = staging / str(len(candidates))
                    target.write_bytes(blob)
                    candidates.append(Candidate(member.name, label, food, split, target, suffix,
                                                hashlib.sha256(blob).hexdigest(), pixel_hash,
                                                views, width, height, len(blob), quality))
                    if len(candidates) % 5000 == 0:
                        print(f"Decoded {len(candidates):,} pilot candidates", flush=True)
            while compressed.read(1024**2):
                pass  # Consume through the final gzip trailer and validate its CRC.
        if reader.bytes_read != archive_bytes:
            raise ValueError("archive size changed or the compressed stream was not fully read")
    if split_files:
        raise ValueError(f"archive has external split manifests requiring verification: {split_files}")
    if "unassigned" in source_splits and len(source_splits) > 1:
        raise ValueError(f"inconsistent upstream split folders: {dict(source_splits)}")
    return candidates, excluded, inventory, file_counts, source_splits, reader.sha256.hexdigest()


def hash_bands(value):
    widths = (10, 9, 9, 9, 9, 9, 9)
    shift = 0
    for index, width in enumerate(widths):
        yield index, (value >> shift) & ((1 << width) - 1)
        shift += width


def near_duplicates(candidates):
    """Index seven disjoint bands so every pHash distance <= six is considered."""
    buckets = defaultdict(list)
    for i, candidate in enumerate(candidates):
        keys = {band for p, _ in candidate.views for band in hash_bands(p)}
        previous = {j for key in keys for j in buckets[key]}
        for j in sorted(previous):
            if any((pa ^ pb).bit_count() <= PHASH_DISTANCE
                   and ((pa ^ pb).bit_count() <= STRONG_PHASH_DISTANCE
                        or (da ^ db).bit_count() <= DHASH_DISTANCE)
                   for pa, da in candidate.views for pb, db in candidates[j].views):
                yield i, j
        for key in keys:
            buckets[key].append(i)


def group_candidates(candidates):
    parents = list(range(len(candidates)))

    def find(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    def join(i, j):
        a, b = find(i), find(j)
        if a != b:
            parents[max(a, b)] = min(a, b)

    files, pixels = {}, {}
    for i, candidate in enumerate(candidates):
        join(i, files.setdefault(candidate.file_hash, i))
        join(i, pixels.setdefault(candidate.pixel_hash, i))
    near_edges = 0
    for i, j in near_duplicates(candidates):
        join(i, j)
        near_edges += 1
    groups = defaultdict(list)
    for i, candidate in enumerate(candidates):
        groups[find(i)].append(candidate)
    print(f"Grouped {len(candidates):,} decoded images using {near_edges:,} perceptual matches", flush=True)
    return groups.values(), near_edges


def deduplicate(groups, excluded):
    split_priority = {"test": 0, "validation": 1, "reference": 2, None: 3}
    kept = defaultdict(list)
    for group in groups:
        anchor = min(x.member for x in group)
        group_id = hashlib.sha256(anchor.encode()).hexdigest()
        if len({x.food for x in group}) > 1:
            for candidate in group:
                excluded.append(dict(member=candidate.member, food=candidate.food, group_id=group_id,
                                     reason="conflicting_label_duplicate_group"))
            continue
        winner = min(group, key=lambda x: (split_priority[x.source_split], -x.pixel_quality, x.member))
        kept[winner.food].append((winner, group_id))
        seen_pixels = {winner.pixel_hash}
        for candidate in sorted(group, key=lambda x: x.member):
            if candidate is winner:
                continue
            reason = "exact_bytes_or_pixels" if candidate.pixel_hash in seen_pixels else "perceptual_duplicate"
            seen_pixels.add(candidate.pixel_hash)
            excluded.append(dict(member=candidate.member, food=candidate.food, group_id=group_id,
                                 retained_member=winner.member, reason=reason))
    return kept


def quotas(available):
    total = sum(TARGETS.values())
    if available >= total:
        return TARGETS.copy()
    sizes = {split: available * target // total for split, target in TARGETS.items()}
    order = sorted(TARGETS, key=lambda split: -(available * TARGETS[split] % total))
    for split in order[:available - sum(sizes.values())]:
        sizes[split] += 1
    return sizes


def selection(groups, upstream_split):
    selected = []
    for food in PILOT:
        ranked = sorted(groups.get(food, []), key=lambda row: hashlib.sha256(
            (SEED + "|" + row[0].member).encode()).digest())
        if upstream_split:
            for split, target in TARGETS.items():
                candidates = [(candidate, gid) for candidate, gid in ranked if candidate.source_split == split]
                selected.extend((split, candidate, gid) for candidate, gid in candidates[:target])
        else:
            offset = 0
            for split, size in quotas(len(ranked)).items():
                selected.extend((split, candidate, gid) for candidate, gid in ranked[offset:offset + size])
                offset += size
    return selected


def write_jsonl(path, rows):
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def materialize(selected, destination):
    members = [candidate for _, candidate, _ in selected]
    for key in ("file_hash", "pixel_hash"):
        if len({getattr(candidate, key) for candidate in members}) != len(members):
            raise ValueError(f"selected images repeat {key}")
    if len({gid for _, _, gid in selected}) != len(selected):
        raise ValueError("selected images repeat a duplicate group")
    if next(near_duplicates(members), None) is not None:
        raise ValueError("selected images include a perceptual match")
    rows = []
    for split, candidate, group_id in selected:
        relative = Path("images") / split / candidate.food.replace(" ", "_") / (candidate.file_hash + candidate.suffix)
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(candidate.path, target)
        rows.append({
            "dataset": "Khana 2025",
            "archive_member": candidate.member,
            "source_label": candidate.source_label,
            "canonical_food": candidate.food,
            "catalog_key": candidate.food,
            "mapping_status": "subtype_review" if candidate.food in REVIEW else "direct",
            "mapping_note": REVIEW.get(candidate.food, ""),
            "split": split,
            "official_split": candidate.source_split,
            "group_id": group_id,
            "path": relative.as_posix(),
            "sha256": candidate.file_hash,
            "normalized_pixel_sha256": candidate.pixel_hash,
            "perceptual_hash": [f"{ph:016x}" for ph, _ in candidate.views],
            "difference_hash": [f"{dh:016x}" for _, dh in candidate.views],
            "width": candidate.width,
            "height": candidate.height,
            "bytes": candidate.size,
        })
    write_jsonl(destination / "manifest.jsonl", rows)
    for split in TARGETS:
        write_jsonl(destination / f"{split}.jsonl", (row for row in rows if row["split"] == split))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--name", default="pilot_v1", help="new dataset directory name under data/khana_local")
    args = parser.parse_args()
    archive = args.archive.resolve(strict=True)
    destination = (LOCAL / args.name).resolve()
    if destination.parent != LOCAL.resolve() or destination.exists():
        parser.error("--name must identify an unused directory directly under data/khana_local")
    free = shutil.disk_usage(ROOT).free
    if free < archive.stat().st_size + 1024**3:
        parser.error("insufficient free disk space for checked temporary extraction")
    with (ROOT / "data" / "foods.csv").open(encoding="utf-8-sig", newline="") as stream:
        catalog = {row["name"].strip().casefold() for row in csv.DictReader(stream)}
    if set(PILOT) - catalog:
        parser.error("the current catalog does not contain every pilot key")
    cv2.setNumThreads(1)
    LOCAL.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="prepare-", dir=LOCAL) as temporary:
        working = Path(temporary)
        staging = working / "candidates"
        staging.mkdir()
        candidates, excluded, inventory, file_counts, splits, archive_hash = scan_archive(archive, staging)
        print(f"Verified archive CRC and SHA-256; {file_counts['image_members']:,} image members in "
              f"{len(inventory)} classes, {len(candidates):,} decoded pilot candidates", flush=True)
        if not candidates:
            parser.error("archive contains no usable pilot candidates")
        groups, near_edges = group_candidates(candidates)
        kept = deduplicate(groups, excluded)
        selected = selection(kept, upstream_split="unassigned" not in splits)
        prepared = working / "prepared"
        prepared.mkdir()
        rows = materialize(selected, prepared)
        write_jsonl(prepared / "excluded.jsonl", sorted(excluded, key=lambda row: row["member"]))
        per_food = {}
        for food, label in PILOT.items():
            split_counts = Counter(row["split"] for row in rows if row["canonical_food"] == food)
            per_food[food] = {
                "source_label": label,
                "archive_images": inventory[label],
                "eligible_after_dedup": len(kept[food]),
                **{split: split_counts[split] for split in TARGETS},
                "mapping_status": "absent" if not inventory[label] else "subtype_review" if food in REVIEW else "direct",
            }
        summary = {
            "archive_name": archive.name, "archive_bytes": archive.stat().st_size, "archive_sha256": archive_hash,
            "free_bytes_before_extraction": free, "archive_member_counts": dict(file_counts),
            "archive_images_by_class": dict(sorted(inventory.items())), "archived_pilot_splits": dict(splits),
            "seed": SEED, "targets": TARGETS, "per_food": per_food,
            "decoded_candidates": len(candidates), "perceptual_edges": near_edges,
            "exclusion_counts": dict(Counter(row["reason"] for row in excluded)),
            "selected_image_bytes": sum(row["bytes"] for row in rows),
            "selected_splits": dict(Counter(row["split"] for row in rows)),
            "deduplication": {
                "cross_split_matches": 0, "normalized_exact_pixels": True,
                "phash_distance": PHASH_DISTANCE, "strong_phash_distance": STRONG_PHASH_DISTANCE,
                "dhash_distance": DHASH_DISTANCE, "check_horizontal_mirrors": True,
                "provenance": "Archive file paths and available split metadata. No original meal or source IDs assumed.",
            },
        }
        (prepared / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        prepared.rename(destination)
    print(json.dumps({"destination": str(destination), "selected": len(rows),
                      "class_counts": per_food, "excluded": summary["exclusion_counts"]}, indent=2))


if __name__ == "__main__":
    main()
