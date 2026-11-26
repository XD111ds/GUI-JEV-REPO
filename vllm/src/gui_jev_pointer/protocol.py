import torch
from .pointer_heads import decode_pointer
from .codec import decode_call


def decode_readout(raw, contract, grid, disabled_actions=()):
    if set(disabled_actions) - {"type"}:
        raise ValueError("Only TYPE masking is supported")
    flat = torch.as_tensor(raw).flatten()
    offset = 0
    if not torch.isfinite(flat).all():
        raise ValueError("Non-finite model readout")

    def take(shape):
        nonlocal offset
        n = 1
        for d in shape:
            n *= d
        out = flat[offset : offset + n].reshape(shape)
        offset += n
        return out

    length = take((4,))
    actions = take((4, 13)).clone()
    if "type" in disabled_actions:
        actions[:, 9] = -torch.inf
    values = {k: v["values"] for k, v in contract["head_registry"]["heads"].items()}
    params = {k: take((4, len(v))).argmax(-1) for k, v in values.items()}
    patches = take((1, 4)).long()
    subcells = take((1, 4)).long()
    count = int(take((1,)).item())
    s = contract["pointer_settings"]
    if offset != len(flat) or count != grid[0] * grid[1] * grid[2] // s["merge_size"] ** 2:
        raise ValueError("Pointer payload/current screenshot grid mismatch")
    xy = decode_pointer(patches, subcells, torch.tensor([grid]), s["merge_size"], s["offset_bins"])[
        0
    ].tolist()
    n = int(length.argmax()) + 1
    calls = []
    fields = {
        0: ["coord_present", "button", "count"],
        1: ["coord_present"],
        2: ["coord_present", "duration_present", "duration"],
        3: ["axis", "pixels"],
        4: ["keys"],
        5: ["keys"],
        6: ["keys"],
        7: ["coord_present", "button"],
        8: ["coord_present", "button"],
        9: [],
        10: ["time"],
        11: [],
        12: ["status"],
    }
    for i in range(n):
        aid = int(actions[i].argmax())
        p = {k: values[k][int(params[k][i])] for k in fields[aid]}
        if aid in (0, 1, 2) and not p["coord_present"]:
            raise ValueError("Missing required coordinate")
        if aid in (7, 8) and p["button"] != "left":
            raise ValueError("Unsupported mouse button")
        if p.get("coord_present"):
            p.update(x=xy[i][0], y=xy[i][1])
        if not p.pop("duration_present", True):
            p.pop("duration", None)
        try:
            call = decode_call(aid, p)
        except StopIteration as e:
            raise ValueError("Unsupported click button/count combination") from e
        if aid == 9:
            call.pop("text")
        calls.append(call)
    return {
        "disabled_actions": list(disabled_actions),
        "action_mask_version": "no-type-v1" if disabled_actions else "none",
        "calls": calls,
        "requires_writer": [i for i, c in enumerate(calls) if c["action"] == "type"],
        "coordinates": xy,
        "pointer_patches": patches[0].tolist(),
        "pointer_offsets": subcells[0].tolist(),
        "coordinate_units": "rel1000",
        "response_schema": "gui_jev_pointer_v2",
    }
