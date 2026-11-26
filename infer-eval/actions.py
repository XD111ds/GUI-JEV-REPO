import math


CLICKS = {"left_click": ("left", 1), "double_click": ("left", 2), "triple_click": ("left", 3),
          "middle_click": ("middle", 1), "right_click": ("right", 1)}
KEYS = {"key": "hotkey", "key_down": "keyDown", "key_up": "keyUp"}
ALIASES = {"prior": "pageup", "next": "pagedown", "equal": "=", "minus": "-", "plus": "+",
           "grave": "`", "control": "ctrl", "super": "win", "meta": "win", "cmd": "win",
           "command": "win", "return": "enter", "escape": "esc", "del": "delete",
           "page_up": "pageup", "page_down": "pagedown", "pgup": "pageup", "pgdn": "pagedown",
           "pageup": "pageup", "pagedown": "pagedown", "arrowup": "up", "arrowdown": "down",
           "arrowleft": "left", "arrowright": "right"}


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Expected a finite number")
    return value


def duration(value):
    if number(value) < 0:
        raise ValueError("Negative duration")
    return value


def key_names(keys):
    if not isinstance(keys, list) or not keys or any(type(k) is not str or not k for k in keys):
        raise ValueError("Expected a nonempty key list")
    return [ALIASES.get(k.lower().replace(" ", "").replace("-", ""), k.lower()) for k in keys]


def compile_action(call, size):
    name = call["action"]
    allowed = {"action"}
    at = ""
    if name in CLICKS or name in {"mouse_move", "left_click_drag", "left_mouse_down", "left_mouse_up"}:
        allowed.add("coordinate")
        if "coordinate" in call:
            xy = call["coordinate"]
            if not isinstance(xy, list) or len(xy) != 2 or any(type(n) is not int or not 0 <= n <= 999 for n in xy):
                raise ValueError("Expected rel1000 coordinates")
            x, y = (round(v * (side - 1) / 999) for v, side in zip(xy, size))
            at = f"x={x}, y={y}"
        elif name not in {"left_mouse_down", "left_mouse_up"}:
            raise ValueError("Missing coordinate")
    if name in CLICKS:
        button, count = CLICKS[name]
        code = f"p.click({at}, button={button!r}, clicks={count}, interval=0.1)"
    elif name == "mouse_move":
        code = f"p.moveTo({at})"
    elif name == "left_click_drag":
        allowed.add("duration")
        code = f"p.dragTo({at}, duration={duration(call.get('duration', 0.5))!r}, button='left')"
    elif name in {"left_mouse_up", "left_mouse_down"}:
        method = "mouseUp" if name == "left_mouse_up" else "mouseDown"
        code = f"p.{method}(button='left'{', ' + at if at else ''})"
    elif name in {"scroll", "hscroll"}:
        allowed.add("pixels")
        ticks = int(number(call["pixels"]))
        code = f"p.{name}({ticks})"
    elif name in KEYS:
        allowed.add("keys")
        keys = key_names(call["keys"])
        execute = "p.hotkey(*keys)" if name == "key" else f"for k in keys: p.{KEYS[name]}(k)"
        code = f"keys={keys!r}\nif not all(k in p.KEYBOARD_KEYS for k in keys): raise ValueError('Unknown key')\n{execute}"
    elif name == "wait":
        allowed.add("time")
        code = f"time.sleep({duration(call['time'])!r})"
    elif name == "screenshot":
        code = "pass"
    elif name == "terminate":
        allowed.add("status")
        code = {"success": "DONE", "failure": "FAIL"}[call["status"]]
    else:
        raise ValueError("Unsupported type-free action")
    if set(call) - allowed:
        raise ValueError("Unexpected action fields")
    if name == "terminate":
        return code
    return "import pyautogui as p, time\np.PAUSE=0.1\np.FAILSAFE=False\n" + code
