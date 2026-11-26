import asyncio
import importlib
import json
import re
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from jev_desktop import saved_file, upload


async def setup(task, desktop):
    spec = task.setup_data
    project = spec["project"]
    assets = json.loads((task.folder / spec["assets"]).read_text())
    for item in assets:
        await upload(desktop, item["destination"], task.folder / item["path"], item["sha256"])
    if project.endswith(".mlt") and not spec["legacy"]:
        tree = ET.fromstring(await desktop.read_bytes(project))
        ids = [n.get("id") for n in tree.iter() if n.get("id")]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate project IDs")
    desktop.exec(["setsid", "-f", "sh", "-c", 'exec "$1" "$2" </dev/null >/dev/null 2>&1', "sh", spec["app"], project])
    if spec["legacy"]:
        await asyncio.sleep(8)
    else:
        match = ["--name", "^" + re.escape(Path(project).name) + r"\*? - Shotcut$"] if spec["app"] == "shotcut" else ["--class", spec["app"]]
        result = desktop.exec(["xdotool", "search", "--sync", "--onlyvisible", *match], timeout=60)
        desktop.exec(["xdotool", "windowactivate", "--sync", str(int(result.stdout.splitlines()[-1]))])
        await asyncio.sleep(2)
    return {}


def native(name):
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise ValueError("Invalid native module")
    return importlib.import_module(f"{__package__}.native.{name}")


async def evaluate(task, desktop, state, end_reason):
    spec = task.goals
    paths = spec["output"]
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        if task.setup_data["app"] == "gimp":
            await native("gimp").collect(paths, desktop, directory)
        else:
            for guest in paths.values():
                data = saved_file(desktop, guest)
                if data is not None:
                    (directory / Path(guest).name).write_bytes(data)
            if all((directory / Path(p).name).is_file() for p in paths.values()):
                await native(spec["readback"]).readback(task.id, desktop, paths["project"], paths["export"], directory)
        verdict = native(spec["module"]).evaluate(task.id, directory)
        return {"score": int(verdict["reward"]), **verdict}
