import asyncio
import base64
import json
import os
import re
import struct
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path


DATA = Path(__file__).resolve().parents[1] / "benchmark" / "data"
sys.path.insert(0, str(DATA))
from jev_desktop import Desktop
from task import Task


SCREEN = "from PIL import ImageGrab; import sys; ImageGrab.grab(xdisplay=':1').save(sys.stdout.buffer, 'PNG')"
DEFAULT_IMAGE = json.loads((DATA.parent / "runtime" / "images.json").read_text())["desktop"]


@contextmanager
def fresh_desktop(image, wait=120):
    if not image or image.startswith("-"):
        raise ValueError("Invalid desktop image")
    cid = subprocess.check_output([
        "docker", "run", "--detach", "--pull=never", "--network=none", "--ipc=private",
        "--cap-drop=ALL", "--security-opt=no-new-privileges", "--shm-size=1g",
        "--memory=4g", "--cpus=2", "--pids-limit=768", image
    ], text=True).strip()
    if not re.fullmatch(r"[a-f0-9]{64}", cid):
        raise RuntimeError("Docker did not return a container ID")
    try:
        end = time.monotonic() + wait
        while time.monotonic() < end:
            info = json.loads(subprocess.check_output(["docker", "container", "inspect", cid]))[0]["State"]
            if not info["Running"] or info.get("Health", {}).get("Status") == "unhealthy":
                raise RuntimeError("Desktop did not start: " + subprocess.check_output(
                    ["docker", "logs", "--tail", "12", cid], stderr=subprocess.STDOUT, text=True)[-1800:])
            if info.get("Health", {}).get("Status") == "healthy":
                break
            time.sleep(0.5)
        else:
            raise TimeoutError("Desktop is not ready")
        yield Desktop(cid)
    finally:
        subprocess.run(["docker", "container", "rm", "--force", "--volumes", cid],
                       check=True, stdout=subprocess.DEVNULL)


class Episode:
    def __init__(self, task, desktop):
        self.task = task
        self.desktop = desktop
        self.state = None
        self.keys = set()
        self.mouse_down = False
        self.size = None

    def observe(self, timeout):
        png = self.desktop.exec(["python3", "-c", SCREEN], timeout=timeout).stdout
        if png[:8] != b"\x89PNG\r\n\x1a\n" or png[12:16] != b"IHDR":
            raise RuntimeError("Invalid screenshot")
        self.size = struct.unpack(">II", png[16:24])
        if self.size != (1920, 1080):
            raise RuntimeError("Unexpected desktop size")
        return base64.b64encode(png).decode("ascii")

    def reset(self, suite, task_id):
        if (suite, task_id) != (self.task.suite, self.task.id) or self.state is not None:
            raise ValueError("Expected one fresh desktop per task")
        self.state = self.prepared if hasattr(self, "prepared") else asyncio.run(self.task.setup(self.desktop))
        return self.task.instruction, self.observe(30)

    def release(self):
        if self.keys or self.mouse_down:
            code = ["import pyautogui as p", "p.FAILSAFE=False"]
            code.extend(f"p.keyUp({k!r})" for k in sorted(self.keys))
            if self.mouse_down:
                code.append("p.mouseUp()")
            self.desktop.exec(["python3", "-c", "\n".join(code)], timeout=15)
            self.keys.clear()
            self.mouse_down = False

    def step(self, call, timeout):
        from actions import compile_action, key_names

        code = compile_action(call, self.size)
        action = call["action"]
        if action == "terminate":
            self.release()
        else:
            self.desktop.exec(["python3", "-c", code], timeout=timeout)
            if action == "key_down":
                self.keys.update(key_names(call["keys"]))
            elif action in ("key", "key_up"):
                self.keys.difference_update(key_names(call["keys"]))
            elif action in ("left_mouse_down", "left_mouse_up"):
                self.mouse_down = action == "left_mouse_down"
        asyncio.run(self.task.after_action(self.desktop, self.state))

    def score(self, reason):
        self.release()
        return asyncio.run(self.task.evaluate(self.desktop, self.state, reason))["score"]


@contextmanager
def open_episode(suite, task_id):
    task = Task(suite, task_id)
    if suite == "business-flow":
        state = asyncio.run(task.setup(None))
        try:
            episode = Episode(task, Desktop(state["container"]))
            episode.prepared = state
            yield episode
        finally:
            task.runtime.close(state)
        return
    with fresh_desktop(os.environ.get("OSWORLD_JEV_IMAGE", DEFAULT_IMAGE)) as desktop:
        needs_chrome = "chrome" in task.setup_data.get("related_apps", [])
        if suite == "shopping" or needs_chrome:
            if desktop.exec(["sh", "-c", "command -v chromium || command -v google-chrome"], check=False).returncode:
                raise ValueError("This task requires the browser-enabled desktop image")
        yield Episode(task, desktop)
