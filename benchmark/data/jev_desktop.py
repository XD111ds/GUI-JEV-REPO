import asyncio
import hashlib
import json
import re
import subprocess


class Desktop:
    def __init__(self, container):
        if not container or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", container):
            raise ValueError("Expected a disposable OSWorld container")
        data = json.loads(subprocess.check_output(["docker", "container", "inspect", container]))[0]
        if not data["State"]["Running"]:
            raise ValueError("Desktop is not running")
        self.id = data["Id"]

    def exec(self, argv, *, data=None, timeout=120, check=True, user="user"):
        env = ["-e", "HOME=/home/user", "-e", "DISPLAY=:1", "-e", "XDG_RUNTIME_DIR=/run/user/1000",
               "-e", "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus"]
        command = ["docker", "exec", "-i", "-u", user, *env, self.id, *map(str, argv)]
        result = subprocess.run(command, input=data if data is not None else b"", capture_output=True, timeout=timeout)
        if check and result.returncode:
            raise RuntimeError(result.stderr.decode(errors="replace")[-2000:] or f"Desktop command exited {result.returncode}")
        return result

    async def run_command(self, command, timeout=60):
        r = await asyncio.to_thread(self.exec, ["bash", "-c", command], timeout=timeout, check=False)
        return subprocess.CompletedProcess(command, r.returncode, r.stdout.decode(errors="replace"), r.stderr.decode(errors="replace"))

    async def write_bytes(self, path, data):
        script = "from pathlib import Path; import sys; p=Path(sys.argv[1]); p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(sys.stdin.buffer.read())"
        await asyncio.to_thread(self.exec, ["python3", "-c", script, path], data=data)

    async def read_bytes(self, path):
        return (await asyncio.to_thread(self.exec, ["cat", "--", path])).stdout


async def upload(desktop, path, source, digest):
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Changed input: {source.name}")
    await desktop.write_bytes(path, data)
    if hashlib.sha256(await desktop.read_bytes(path)).hexdigest() != digest:
        raise RuntimeError(f"Upload mismatch: {path}")


def saved_file(desktop, path):
    script = ("import pathlib,sys; p=pathlib.Path(sys.argv[1]);\n"
              "try: a=p.stat()\nexcept FileNotFoundError: sys.exit(44)\n"
              "if not p.is_file(): sys.exit(44)\n"
              "data=p.read_bytes(); b=p.stat();\n"
              "if (a.st_size,a.st_mtime_ns)!=(b.st_size,b.st_mtime_ns): sys.exit(45)\n"
              "sys.stdout.buffer.write(data)")
    r = desktop.exec(["python3", "-I", "-B", "-c", script, path], check=False)
    if r.returncode == 44:
        return None
    if r.returncode:
        raise RuntimeError(f"Could not read saved output: {path}")
    return r.stdout
