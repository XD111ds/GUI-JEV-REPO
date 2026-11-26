import base64
import hashlib
import json
import shlex
from pathlib import Path

from .trash import QUERY, REFRESH, mismatch


SOURCE = Path(__file__).with_name("state.py").read_text()
RUN = "import sys,json,os; os.umask(0o022); r=json.load(sys.stdin); n={'__name__':'state'}; exec(compile(r['source'],'state.py','exec'),n); print(json.dumps(n[r['op']](r['payload'])))"


def operation(task, desktop, op, initial=None):
    spec = dict(task.setup_data)
    assets = spec.pop("assets")
    if op == "setup" or spec["kind"] == "mail":
        assets = {k: dict(v) for k, v in assets.items()}
        for name, row in assets.items():
            data = (task.folder / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != row["sha256"]:
                raise ValueError(f"Changed asset: {name}")
            row["base64"] = base64.b64encode(data).decode()
    if op != "setup":
        field = "files" if spec["kind"] == "files" else "messages"
        spec = {**spec, **task.goals, field: [{**x, **task.goals[field][x["key"]]} for x in spec[field]]}
    payload = {"task": spec, "assets": assets, "home": "/home/user", "initial_state": initial}
    request = json.dumps({"source": SOURCE, "op": op, "payload": payload}).encode()
    return json.loads(desktop.exec(["/usr/bin/python3", "-I", "-B", "-c", RUN], data=request, timeout=90).stdout)


async def setup(task, desktop):
    initial = operation(task, desktop, "setup")
    if initial.get("seeded_trash"):
        desktop.exec(["/usr/bin/python3", "-c", REFRESH], timeout=10)
        rows = json.loads(desktop.exec(["/usr/bin/python3", "-c", QUERY], timeout=20).stdout)
        if mismatch(initial, rows):
            raise RuntimeError("Seeded Trash metadata mismatch")
    script = ["set -eu", "gsettings set org.gnome.desktop.interface toolkit-accessibility true"]
    if task.setup_data["kind"] == "files":
        app = "nautilus"
        folder = Path(initial["root"]) / task.setup_data["initial_view"]
        script += ["gsettings set org.gnome.nautilus.preferences default-folder-viewer 'icon-view'",
                   "gsettings set org.gnome.nautilus.preferences default-sort-order 'name'",
                   "gsettings set org.gnome.nautilus.preferences show-hidden-files false",
                   "gsettings set org.gnome.nautilus.icon-view default-zoom-level 'standard'",
                   "nautilus --quit || true", "sleep 1", "nohup nautilus --new-window " + shlex.quote(str(folder)) + " >/dev/null 2>&1 </dev/null &"]
    else:
        app = "thunderbird"
        script.append("nohup thunderbird -no-remote -profile " + shlex.quote(initial["profile"]) + " >/dev/null 2>&1 </dev/null &")
    script += ["sleep 5", "wmctrl -r :ACTIVE: -b add,maximized_vert,maximized_horz", "sleep 2", "wmctrl -lpGx"]
    windows = desktop.exec(["bash", "-c", "\n".join(script)], timeout=60).stdout
    if app.encode() not in windows.lower() or operation(task, desktop, "validate_initial", initial)["score"] != 1:
        raise RuntimeError("Initial desktop does not match the task")
    if operation(task, desktop, "evaluate", initial)["score"] != 0:
        raise RuntimeError("Initial state already satisfies the task")
    return initial


async def evaluate(task, desktop, state, end_reason):
    return operation(task, desktop, "evaluate", state)
