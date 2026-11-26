import argparse
import asyncio
import importlib
import json
import os
from pathlib import Path

from jev_desktop import Desktop


ROOT = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


class Task:
    def __init__(self, suite, task_id):
        if {"suite": suite, "id": task_id} not in read(ROOT / "manifest.json")["tasks"]:
            raise ValueError(f"Unknown task: {suite}/{task_id}")
        self.suite = suite
        self.id = task_id
        self.folder = ROOT / suite / "tasks" / task_id
        self.instruction = read(self.folder / "task.json")["instruction"]
        self.setup_data = read(self.folder / "setup.json")
        self.goals = read(self.folder / "evaluator.json")
        self.runtime = importlib.import_module(suite + ".runtime")

    async def setup(self, desktop):
        return await self.runtime.setup(self, desktop)

    async def after_action(self, desktop, state):
        if self.suite == "configuration-settings":
            await self.runtime.after_action(self, desktop, state)

    async def evaluate(self, desktop, state, end_reason):
        return await self.runtime.evaluate(self, desktop, state, end_reason)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("setup", "observe", "evaluate", "close"))
    parser.add_argument("task", metavar="SUITE/ID")
    parser.add_argument("--container")
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--end-reason")
    args = parser.parse_args()
    task = Task(*args.task.split("/", 1))
    path = args.state.resolve()
    if path.is_relative_to(ROOT):
        parser.error("--state must be outside the dataset")
    business = task.suite == "business-flow"
    if args.action == "close" and not business:
        parser.error("Manage the caller-owned desktop outside the dataset")
    if business and args.container:
        parser.error("Business tasks use a seeded bundle, not --container")
    if args.action == "evaluate" and not args.end_reason:
        parser.error("Pass the actual --end-reason")
    if args.action == "setup":
        desktop = None if business else Desktop(args.container)
        with path.open("x", encoding="utf-8", opener=lambda p, f: os.open(p, f, 0o600)) as stream:
            state = await task.setup(desktop)
            json.dump({"task": args.task, "container": desktop.id if desktop else None, "state": state}, stream)
        print(json.dumps({"instruction": task.instruction, **({"bundle_id": state["bundle_id"], "container": state["container"]} if business else {})}, ensure_ascii=False))
        return
    receipt = read(path)
    if receipt["task"] != args.task:
        parser.error("State belongs to another task")
    desktop = None if business else Desktop(args.container or receipt["container"])
    if desktop and desktop.id != receipt["container"]:
        parser.error("State belongs to another desktop")
    state = receipt["state"]
    if args.action == "observe":
        await task.after_action(desktop, state)
        path.write_text(json.dumps(receipt))
    elif args.action == "close":
        task.runtime.close(state)
    else:
        print(json.dumps(await task.evaluate(desktop, state, args.end_reason), ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
