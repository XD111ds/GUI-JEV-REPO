import asyncio
import hashlib
import importlib
import json
import re
import tempfile
from pathlib import Path

from jev_desktop import saved_file, upload


def outputs(task):
    value = task.goals["output"]
    return value if isinstance(value, dict) else {"output": value}


def grade(task, paths):
    if any(p is None for p in paths.values()):
        return {"score": 0, "reason": "output_missing"}
    module = importlib.import_module(f"{__package__}.tasks.{task.id}.{Path(task.goals['module']).stem}")
    expected = json.loads((task.folder / task.goals["expected"]).read_text())
    verdict = module.evaluate(paths, expected)
    if verdict["score"] not in (0, 1):
        raise ValueError("Expected a binary score")
    return verdict


async def setup(task, desktop):
    if not desktop.exec(["libreoffice", "--version"]).stdout.startswith(b"LibreOffice 7.3.7.2"):
        raise RuntimeError("Expected LibreOffice 7.3.7.2")
    for item in task.setup_data["inputs"]:
        await upload(desktop, item["dst"], task.folder / item["src"], item["sha256"])
    path = task.setup_data["open"]
    desktop.exec(["setsid", "-f", "sh", "-c", 'exec libreoffice --norestore "$1" </dev/null >/dev/null 2>&1', "sh", path])
    windows = desktop.exec(["xdotool", "search", "--sync", "--onlyvisible", "--name", re.escape(Path(path).name)], timeout=150)
    window = int(windows.stdout.splitlines()[-1])
    if b'"libreoffice' not in desktop.exec(["xprop", "-id", hex(window), "WM_CLASS"]).stdout.lower():
        raise RuntimeError("Document did not open in LibreOffice")
    desktop.exec(["wmctrl", "-ir", hex(window), "-b", "add,maximized_vert,maximized_horz"])
    await asyncio.sleep(8)
    expected = {i["dst"]: i["sha256"] for i in task.setup_data["inputs"]}
    for name, digest in expected.items():
        if hashlib.sha256(await desktop.read_bytes(name)).hexdigest() != digest:
            raise RuntimeError("Application changed an initial file")
    if (await evaluate(task, desktop, {}, ""))["score"] != 0:
        raise RuntimeError("Initial state already satisfies the task")
    return {}


async def evaluate(task, desktop, state, end_reason):
    with tempfile.TemporaryDirectory() as directory:
        paths = {}
        for key, guest in outputs(task).items():
            data = saved_file(desktop, guest)
            path = Path(directory) / Path(guest).name
            if data is not None:
                path.write_bytes(data)
            paths[key] = str(path) if data is not None else None
        return grade(task, paths)
