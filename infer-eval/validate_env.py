import argparse
import base64
import hashlib
import importlib
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from desktop import png_screen
from evaluate import load_tasks


ROOT = Path(__file__).resolve().parents[1]
FULL = ROOT / "benchmark" / "data" / "manifest.json"


def check(factory, key):
    suite, task_id = key
    with factory(suite, task_id) as env:
        instruction, before = env.reset(suite, task_id)
        if not isinstance(instruction, str) or not instruction.strip() or png_screen(before) != (1920, 1080):
            raise ValueError("Invalid initial task or observation")
        env.step({"action": "mouse_move", "coordinate": [400, 400]}, 20)
        after = env.observe(30)
        if png_screen(after) != (1920, 1080) or len(base64.b64decode(after, validate=True)) < 1000:
            raise ValueError("Invalid observation after input")
        env.step({"action": "terminate", "status": "success"}, 20)
        if env.score("terminate:success") != 0:
            raise ValueError("Untouched task did not receive native grade zero")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=FULL)
    parser.add_argument("--backend", default="osworld_jev:open_episode")
    parser.add_argument("--jobs", type=int, choices=range(1, 5), default=1)
    args = parser.parse_args()
    mod, func = args.backend.split(":", 1)
    factory = getattr(importlib.import_module(mod), func)
    tasks = load_tasks(args.manifest, None)
    canonical = load_tasks(FULL, None)
    if not set(tasks) <= set(canonical):
        parser.error("Manifest contains tasks outside OSWorld-JEV")
    passed = 0
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        pending = {pool.submit(check, factory, key): key for key in tasks}
        for result in as_completed(pending):
            suite, task_id = pending[result]
            row = {"suite": suite, "id": task_id}
            try:
                result.result()
            except Exception as exc:
                row.update(status="error", error=f"{type(exc).__name__}: {exc}")
            else:
                row.update(status="ok")
                passed += 1
            print(json.dumps(row, ensure_ascii=False), flush=True)
    print(json.dumps({"checked": len(tasks), "passed": passed, "errors": len(tasks) - passed,
                      "full_manifest": len(canonical) == 129 and set(tasks) == set(canonical),
                      "manifest_sha256": hashlib.sha256(args.manifest.read_bytes()).hexdigest()}), flush=True)
    return int(passed != len(tasks))


if __name__ == "__main__":
    raise SystemExit(main())
