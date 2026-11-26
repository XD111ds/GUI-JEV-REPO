import base64
import torch
from .pointer_heads import decode_pointer


def parse_request(body, model_name):
    if body.get("model") != model_name:
        raise ValueError("Unknown served model")
    if body.get("stream"):
        raise ValueError("Streaming is not supported")
    messages = body.get("messages", [])
    if any(m.get("role") not in ("system", "user") for m in messages):
        raise ValueError("Grounding does not accept conversation history")
    users = [m for m in messages if m.get("role") == "user"]
    if len(users) != 1 or not isinstance(users[0].get("content"), list):
        raise ValueError("Expected one user message with image and text content")
    images, texts = [], []
    for item in users[0]["content"]:
        if item.get("type") == "image_url":
            url = item["image_url"]["url"]
            if not url.startswith("data:image/") or ";base64," not in url:
                raise ValueError("Expected an inline base64 screenshot")
            base64.b64decode(url.split(",", 1)[1], validate=True)
            images.append(url)
        elif item.get("type") == "text":
            texts.append(item["text"])
        else:
            raise ValueError("Unsupported input content")
    if len(images) != 1 or len(texts) != 1 or not isinstance(texts[0], str):
        raise ValueError("Expected exactly one screenshot and one target description")
    task = texts[0].removeprefix("Element description:\n")
    if not task.strip():
        raise ValueError("Empty target description")
    budget = body.get("mm_processor_kwargs", {})
    if not isinstance(budget, dict) or set(budget) - {"min_pixels", "max_pixels"}:
        raise ValueError("Only min_pixels and max_pixels are supported")
    for key, expected in [("min_pixels", 65536), ("max_pixels", 2097152)]:
        if key in budget and budget[key] != expected:
            raise ValueError(f"{key} must be {expected}")
    return {"task": task, "images": images, "history": []}


def decode_grounding(raw, contract, grid):
    flat = torch.as_tensor(raw).flatten()
    start = 4 + 4 * 13 + sum(4 * len(h["values"]) for h in contract["head_registry"]["heads"].values())
    if len(flat) != start + 9 or not torch.isfinite(flat).all():
        raise ValueError("Invalid pointer readout")
    settings = contract["pointer_settings"]
    count = grid[0] * grid[1] * grid[2] // settings["merge_size"] ** 2
    if grid[0] != 1 or flat[-1].item() != count:
        raise ValueError("Pointer payload/current screenshot grid mismatch")
    patches, offsets = flat[start : start + 4], flat[start + 4 : start + 8]
    if (patches != patches.long()).any() or (offsets != offsets.long()).any():
        raise ValueError("Non-integer pointer indices")
    if (
        (patches < 0).any()
        or (patches >= count).any()
        or (offsets < 0).any()
        or (offsets >= settings["offset_bins"] ** 2).any()
    ):
        raise ValueError("Pointer indices out of range")
    coordinates = decode_pointer(
        patches.long()[None],
        offsets.long()[None],
        torch.tensor([grid]),
        settings["merge_size"],
        settings["offset_bins"],
    )[0]
    x, y = coordinates[0].tolist()
    return {
        "x": x,
        "y": y,
        "coordinate_units": "rel1000",
        "grounding_slot": 0,
        "pointer_patch": int(patches[0]),
        "pointer_offset": int(offsets[0]),
        "candidate_count": count,
        "action_gating": False,
    }
