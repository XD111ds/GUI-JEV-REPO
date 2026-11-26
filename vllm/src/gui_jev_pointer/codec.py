ACTIONS = [
    "CLICK",
    "MOVE",
    "DRAG",
    "SCROLL",
    "KEY",
    "KEY_DOWN",
    "KEY_UP",
    "MOUSE_DOWN",
    "MOUSE_UP",
    "TYPE",
    "WAIT",
    "SCREENSHOT",
    "TERMINATE",
]
CLICK = {
    "left_click": ("left", 1),
    "right_click": ("right", 1),
    "middle_click": ("middle", 1),
    "double_click": ("left", 2),
    "triple_click": ("left", 3),
}


def decode_call(aid, p, reference_text=None):
    a = ACTIONS[aid]
    if a == "CLICK":
        name = next(k for k, v in CLICK.items() if v == (p["button"], p["count"]))
    elif a == "SCROLL":
        name = "hscroll" if p["axis"] == "horizontal" else "scroll"
    else:
        name = {
            1: "mouse_move",
            2: "left_click_drag",
            4: "key",
            5: "key_down",
            6: "key_up",
            7: "left_mouse_down",
            8: "left_mouse_up",
            9: "type",
            10: "wait",
            11: "screenshot",
            12: "terminate",
        }[aid]
    c = {"action": name}
    if p.get("coord_present"):
        c["coordinate"] = [p["x"], p["y"]]
    for f in ["keys", "pixels", "time", "duration", "status"]:
        if f in p:
            c[f] = p[f]
    if aid == 9:
        c["text"] = reference_text
    return c
