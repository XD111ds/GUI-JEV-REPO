import asyncio
import datetime as dt
import json
import re
import sys
from contextlib import closing
from pathlib import Path

import docker

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "runtime"))
from jev_apps.bundle import create, load, owned, remove
from jev_apps.seed import _predicate, check_goals
from .missing_card import checked_predicate


def episode_seed(task, day):
    seed = json.loads((task.folder / task.setup_data["seed"]).read_text())
    clock = task.setup_data.get("clock")
    if not clock or clock["after"] < day < clock["before"]:
        return seed
    offset = dt.date.fromisoformat(day) - dt.date.fromisoformat(clock["reference"])
    def shift(value):
        if isinstance(value, dict):
            return {k: shift(v) for k, v in value.items()}
        if isinstance(value, list):
            return list(map(shift, value))
        if isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d(?:\.000Z)?", value):
            return (dt.date.fromisoformat(value[:10]) + offset).isoformat() + value[10:]
        return value
    return shift(seed)


def start(task):
    day = dt.datetime.now(dt.timezone.utc).date().isoformat()
    with closing(docker.from_env(timeout=600)) as client:
        return create(client, episode_seed(task, day), day)


async def setup(task, desktop):
    return await asyncio.to_thread(start, task)


async def evaluate(task, desktop, state, end_reason):
    with closing(docker.from_env(timeout=120)) as client:
        builder = load(client, state["bundle_id"])
        receipt = builder.receipt
        if receipt["status"] != "ready" or receipt["desktop_container_id"] != state["container"]:
            raise ValueError("Wrong business episode")
        for resource in receipt["resources"]:
            if not resource["removed"] and owned(client, resource, receipt["labels"]) is None:
                raise RuntimeError("Episode resource is missing")
        seed = episode_seed(task, receipt["setup_date"])
        result = check_goals(builder, seed, checked_predicate(_predicate))
        return {"score": int(result["satisfied"])}


def close(state):
    with closing(docker.from_env(timeout=120)) as client:
        remove(load(client, state["bundle_id"]))
