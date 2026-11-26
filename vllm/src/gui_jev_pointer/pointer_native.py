import json
import math
from pathlib import Path

from .image_cache import IMAGE_SIZE, ImageCache, image_grids
from .prompt_profile import LEGACY, checkpoint_profile

MARKERS = [f"<|gui_slot_{i}|>" for i in range(4)] + ["<|decide|>"]


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


class PointerNativeEncoder:
    def __init__(self, view, model_dir, policy_mode="type_free"):
        from transformers import Qwen3VLProcessor

        if view != "policy" or policy_mode not in {"type_free", "type_allowed"}:
            raise ValueError("Unsupported GUI-JEV policy mode")
        directory = Path(model_dir)
        self.contract = json.loads((directory / "gui_contract.json").read_text())
        config = json.loads((directory / "config.json").read_text())
        embedded = config["gui_contract"]
        if (
            config["architectures"] != ["GuiJevPointerForPooling"]
            or any(
                embedded[k] != self.contract[k]
                for k in ("pointer_settings", "marker_ids", "head_registry", "prompt_contract")
            )
            or list(embedded["head_registry"]["heads"]) != list(self.contract["head_registry"]["heads"])
        ):
            raise ValueError("Model configuration and GUI contract disagree")
        self.profile = checkpoint_profile(directory, policy_mode)
        if (
            self.profile["policy_mode"] != policy_mode
            or self.contract["prompt_contract"]["grounding_mode"] != "legacy"
        ):
            raise ValueError("Expected a GUI-JEV checkpoint with policy and grounding profiles")
        self.processor = Qwen3VLProcessor.from_pretrained(str(directory), local_files_only=True)
        self.tokenizer = self.processor.tokenizer
        processor = self.processor.image_processor
        processor.size = dict(IMAGE_SIZE)
        processor.min_pixels = IMAGE_SIZE["shortest_edge"]
        processor.max_pixels = IMAGE_SIZE["longest_edge"]
        self.tokenizer.add_special_tokens(
            {"additional_special_tokens": MARKERS}, replace_extra_special_tokens=False
        )
        self.marker_ids = [self.tokenizer.convert_tokens_to_ids(marker) for marker in MARKERS]
        if self.marker_ids != self.contract["marker_ids"] or any(
            self.tokenizer.encode(marker, add_special_tokens=False) != [idx]
            for marker, idx in zip(MARKERS, self.marker_ids)
        ):
            raise ValueError("Tokenizer markers do not match the checkpoint")
        self.image_id = self.tokenizer.convert_tokens_to_ids(self.processor.image_token)
        self.merge = processor.merge_size**2
        if (
            self.image_id != config["image_token_id"]
            or self.merge != self.contract["pointer_settings"]["merge_size"] ** 2
        ):
            raise ValueError("Image processor does not match the checkpoint")

    def prompt(self, body, count, grounding):
        task = body["task"]
        history = body.get("history", [])
        if not isinstance(task, str) or not task.strip():
            raise ValueError("Expected a nonempty task description")
        if not isinstance(history, list) or len(history) != count - 1:
            raise ValueError("Expected past screenshots in order, followed by the current screenshot")
        if grounding:
            if count != 1 or "previous_actions" in body:
                raise ValueError("Grounding accepts one screenshot without action history")
            system = LEGACY
        else:
            previous = body.get("previous_actions", "\nNone")
            if not isinstance(previous, str):
                raise ValueError("previous_actions must be text")
            task += "\n\nPrevious actions:" + previous
            system = self.profile["system_prompt"]
        parts = [{"type": "text", "text": "Task:\n" + task}]
        for i, event in enumerate(history):
            result = event.get("result", {})
            observed = result.get("block_observation_returned", "unknown")
            per_call = result.get("per_call_result", "unknown")
            observed = compact(observed) if observed != "unknown" else observed
            per_call = per_call if isinstance(per_call, str) else compact(per_call)
            parts.extend(
                [
                    {"type": "text", "text": "Past observation:"},
                    {"type": "image", "image": str(i)},
                    {
                        "type": "text",
                        "text": "Recorded past ordered calls:\n"
                        + compact(event["calls"])
                        + "\nBlock observation returned: "
                        + observed
                        + ". Per-call result: "
                        + per_call
                        + ".",
                    },
                ]
            )
        parts.extend(
            [
                {"type": "text", "text": "Current pre-block observation:"},
                {"type": "image", "image": str(count - 1)},
                {"type": "text", "text": "".join(MARKERS)},
            ]
        )
        messages = [{"role": "system", "content": system}, {"role": "user", "content": parts}]
        text = self.processor.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True, enable_thinking=False
        )
        return self.tokenizer(text, add_special_tokens=False)["input_ids"]


def prepare(body, encoder, max_model_len, *, image_cache=None, grounding=False):
    images, identifiers, _ = (image_cache if image_cache is not None else ImageCache(0)).decode(
        body["images"]
    )
    grids = image_grids(images, encoder.processor.image_processor)
    counts = [math.prod(grid) // encoder.merge for grid in grids]
    if any(not 1 <= count <= 2048 for count in counts):
        raise ValueError("Screenshot exceeds the image token budget")
    ids = encoder.prompt(body, len(images), grounding)
    if ids.count(encoder.image_id) != len(images) or any(
        ids.count(marker) != 1 for marker in encoder.marker_ids
    ):
        raise ValueError("Missing or duplicate image or action markers")
    if len(ids) - len(images) + sum(counts) > max_model_len:
        raise ValueError("Prompt exceeds the model context length")
    sizes = iter(counts)
    expanded = []
    for token in ids:
        if token == encoder.image_id:
            expanded.extend([token] * next(sizes))
        else:
            expanded.append(token)
    return (
        {
            "prompt_token_ids": ids,
            "multi_modal_data": {"image": images},
            "multi_modal_uuids": {"image": identifiers},
        },
        expanded,
        grids[-1],
    )
