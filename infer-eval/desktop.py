import base64
import json
import struct
import subprocess
import sys
import uuid
from contextlib import contextmanager

from actions import compile_action, key_names
from inference import post


def png_screen(encoded):
    image = base64.b64decode(encoded, validate=True)
    if image[:8] != b"\x89PNG\r\n\x1a\n" or image[12:16] != b"IHDR" or len(image) < 33:
        raise ValueError("Expected a PNG desktop observation")
    size = struct.unpack(">II", image[16:24])
    if not all(size):
        raise ValueError("Empty desktop observation")
    return size


class Desktop:
    def __init__(self, url):
        self.url = url
        self.size = None
        self.keys = set()
        self.mouse_down = False

    def _screen(self, reply):
        image = reply["screenshot_b64"]
        self.size = png_screen(image)
        return image

    def reset(self, suite, task):
        reply = post(self.url, "/reset", {"domain": suite, "task_id": task}, 600)
        return reply["instruction"], self._screen(reply)

    def _dispatch(self, cmd, timeout):
        reply = post(self.url, "/step", {"cmd": cmd, "pause": 0}, timeout)
        if reply.get("ok") is not True:
            raise RuntimeError("Desktop rejected the action")

    def _release(self):
        if self.keys or self.mouse_down:
            cmd = ["import pyautogui as p", "p.FAILSAFE=False"]
            cmd.extend(f"p.keyUp({k!r})" for k in sorted(self.keys))
            if self.mouse_down:
                cmd.append("p.mouseUp(button='left')")
            self._dispatch("\n".join(cmd), 30)
            self.keys.clear()
            self.mouse_down = False

    def step(self, call, timeout):
        name = call["action"]
        if name == "terminate":
            self._release()
        self._dispatch(compile_action(call, self.size), timeout)
        if name == "key_down":
            self.keys.update(key_names(call["keys"]))
        elif name in {"key_up", "key"}:
            self.keys.difference_update(key_names(call["keys"]))
        elif name in {"left_mouse_down", "left_mouse_up"}:
            self.mouse_down = name == "left_mouse_down"

    def observe(self, timeout):
        return self._screen(post(self.url, "/screenshot", {}, timeout))

    def score(self, reason):
        self._release()
        return post(self.url, "/evaluate", {}, 180)["reward"]


@contextmanager
def attached(url):
    try:
        yield Desktop(url)
    finally:
        if post(url, "/close", {}, 60).get("ok") is not True:
            raise RuntimeError("Desktop did not close")


@contextmanager
def isolated(compose, service, port):
    project = "jev-" + uuid.uuid4().hex
    prefix = ["docker", "compose", "-p", project, "-f", str(compose.resolve())]
    config = json.loads(subprocess.check_output(prefix + ["config", "--format", "json"]))
    for name, volume in config.get("volumes", {}).items():
        if volume.get("external") or volume.get("name", f"{project}_{name}") != f"{project}_{name}":
            raise ValueError("Benchmark volumes must be private to the episode")
    try:
        subprocess.run(prefix + ["up", "-d", "--wait", "--wait-timeout", "600"], stdout=sys.stderr, check=True)
        address = subprocess.check_output(prefix + ["port", service, str(port)], text=True).splitlines()[0]
        host, public_port = address.rsplit(":", 1)
        if host in ("0.0.0.0", "[::]"):
            host = "127.0.0.1" if host == "0.0.0.0" else "[::1]"
        with attached(f"http://{host}:{int(public_port)}") as env:
            yield env
    finally:
        subprocess.run(prefix + ["down", "--volumes"], stdout=sys.stderr, check=True)
