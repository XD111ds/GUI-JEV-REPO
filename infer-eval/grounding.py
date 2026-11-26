import argparse
import ast
import csv
import io
import json
import math
import sys
from pathlib import Path

from inference import compact, ground, image_url


def read_rows(path):
    with path.open(encoding="utf-8") as stream:
        if path.suffix == ".tsv":
            csv.field_size_limit(sys.maxsize)
            yield from csv.DictReader(stream, delimiter="\t")
        elif path.suffix == ".jsonl":
            yield from (json.loads(line) for line in stream if line.strip())
        else:
            rows = json.load(stream)
            if not isinstance(rows, list):
                raise ValueError("Expected an array of annotations")
            yield from rows


def samples(files, images):
    seen = set()
    items = []
    for path in files:
        for row in read_rows(path):
            name = row.get("img_filename") or row["image_path"]
            if isinstance(name, str) and name.startswith("["):
                name = ast.literal_eval(name)
            if isinstance(name, list):
                name, = name
            source = (images / name).resolve()
            if not source.is_relative_to(images):
                raise ValueError("Image is outside the image directory")
            instruction = row.get("instruction") or row["question"]
            rect = row["bbox"]
            if isinstance(rect, str):
                rect = ast.literal_eval(rect)
            if len(rect) != 4 or not all(type(v) in (float, int) and math.isfinite(v) for v in rect):
                raise ValueError("Invalid bounding box")
            key = source, instruction, tuple(rect)
            if key in seen:
                raise ValueError(f"Duplicate annotation for {name}")
            seen.add(key)
            items.append((name, *key))
    if not items:
        raise ValueError("No annotations")
    return items


def target(rect, size, dataset):
    x, y, a, b = rect
    w, h = size
    x2, y2 = (a, b) if dataset == "screenspot-pro" else (x + a, y + b)
    if x > x2 or y > y2:
        raise ValueError("Invalid bounding box")
    box = (x / w, y / h, x2 / w, y2 / h)
    return box if dataset == "osworld-g" else tuple(round(v, 3) for v in box)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", required=True, choices=["screenspot-v2", "screenspot-pro", "osworld-g"])
    parser.add_argument("--annotations", type=Path, nargs="+", required=True, help="Original JSON, JSONL or TSV annotations")
    parser.add_argument("--images", type=Path, required=True, help="Root of extracted screenshots")
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--timeout", type=float, default=180)
    args = parser.parse_args()
    from PIL import Image

    rows = samples(args.annotations, args.images.resolve())
    hits = errors = 0
    for index, (name, source, instruction, rect) in enumerate(rows, 1):
        try:
            data = source.read_bytes()
            with Image.open(io.BytesIO(data)) as image:
                x1, y1, x2, y2 = target(rect, image.size, args.dataset)
            point = ground(args.endpoint, args.model, instruction, image_url(data), args.timeout)
            x, y = (v / 1000 for v in point)
            hit = int(x1 <= x <= x2 and y1 <= y <= y2)
            hits += hit
            out = {"point": point, "hit": hit}
        except Exception as exc:
            errors += 1
            out = {"hit": None, "error": str(exc)}
        print(compact({"index": index, "image": name, **out}), flush=True)
    print(compact({"total": len(rows), "hits": hits, "errors": errors,
                   "accuracy": None if errors else hits / len(rows)}))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
