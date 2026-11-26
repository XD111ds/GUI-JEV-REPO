import argparse
import importlib
import json
import math
import re
import sys
import time
from pathlib import Path

from actions import compile_action
from desktop import attached, isolated, png_screen
from inference import History, compact, policy_from, policy_options


def load_tasks(path, selected):
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data["tasks"] if isinstance(data, dict) else data
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected a nonempty task list")
    tasks = []
    seen = set()
    for row in rows:
        key = row["suite"], row["id"]
        if any(not isinstance(k, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", k) for k in key):
            raise ValueError("Invalid suite or task ID")
        if key in seen:
            raise ValueError(f"Duplicate task: {'/'.join(key)}")
        seen.add(key)
        if selected is None or "/".join(key) == selected:
            tasks.append(key)
    if not tasks:
        raise ValueError("No matching task")
    return tasks


def rollout(env, policy, suite, task, max_decisions, max_actions, seconds):
    instruction, screen = env.reset(suite, task)
    deadline = time.monotonic() + seconds
    history = History()
    decisions = actions = 0
    reason = None

    def remaining(limit):
        return min(limit, max(0, deadline - time.monotonic()))

    while reason is None and decisions < max_decisions and actions < max_actions:
        size = png_screen(screen)
        timeout = remaining(180)
        if not timeout:
            reason = "time_limit"
            break
        decisions += 1
        calls = policy(history.payload(instruction, screen), timeout)
        if len(calls) > max_actions - actions:
            reason = "action_limit"
            break
        for call in calls:
            compile_action(call, size)
        for call in calls:
            timeout = remaining(180)
            if not timeout:
                reason = "time_limit"
                break
            env.step(call, timeout)
            actions += 1
            name = call["action"]
            if name == "terminate":
                reason = "terminate:" + call["status"]
                break
            if name not in {"wait", "screenshot"}:
                time.sleep(remaining(1))
        if reason is None and decisions < max_decisions and actions < max_actions:
            timeout = remaining(60)
            if not timeout:
                reason = "time_limit"
                break
            after = env.observe(timeout)
            history.record(screen, calls)
            screen = after
    reason = reason or ("action_limit" if actions == max_actions else "decision_limit")
    score = env.score(reason)
    if type(score) not in (int, float) or score not in (0, 1):
        raise ValueError("Expected a binary native score")
    return {"status": "passed" if score else "failed", "score": int(score),
            "reason": reason, "decisions": decisions, "actions": actions}


def evaluate(tasks, make_env, policy, max_decisions, max_actions, seconds):
    passed = failed = errors = 0
    for suite, task in tasks:
        try:
            with make_env(suite, task) as env:
                row = rollout(env, policy, suite, task, max_decisions, max_actions, seconds)
        except Exception as exc:
            row = {"status": "error", "score": None, "error": str(exc)}
            errors += 1
        else:
            if row["score"]:
                passed += 1
            else:
                failed += 1
        print(compact({"suite": suite, "id": task, **row}), flush=True)
    total = len(tasks)
    print(compact({"total": total, "passed": passed, "failed": failed, "errors": errors,
                   "success_rate": None if errors else passed / total}), flush=True)
    return 1 if errors else 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True, help="JSON list of {suite,id} tasks or an object with a tasks list")
    parser.add_argument("--task", metavar="SUITE/ID")
    policy_options(parser)
    backend = parser.add_mutually_exclusive_group(required=True)
    backend.add_argument("--desktop-url", help="OSWorld bridge of one freshly provisioned desktop")
    backend.add_argument("--compose", type=Path, help="Benchmark Compose file with a dedicated desktop bridge per project")
    backend.add_argument("--backend", metavar="MODULE:FACTORY", help="Benchmark environment context manager factory(suite, task_id)")
    parser.add_argument("--service", default="desktop", help="Compose service publishing the OSWorld bridge")
    parser.add_argument("--port", type=int, default=6000, help="Bridge container port")
    parser.add_argument("--max-decisions", type=int, default=200)
    parser.add_argument("--max-actions", type=int, default=200)
    parser.add_argument("--seconds", type=float, default=1800)
    args = parser.parse_args()
    if min(args.max_decisions, args.max_actions, args.seconds) <= 0 or not math.isfinite(args.seconds):
        parser.error("Episode limits must be positive and finite")
    tasks = load_tasks(args.manifest, args.task)
    if args.desktop_url:
        if len(tasks) != 1:
            parser.error("--desktop-url requires one task; use --compose or --backend for isolated batch evaluation")
        make_env = lambda suite, task: attached(args.desktop_url)
    elif args.compose:
        make_env = lambda suite, task: isolated(args.compose, args.service, args.port)
    else:
        module, attr = args.backend.split(":")
        make_env = getattr(importlib.import_module(module), attr)
    return evaluate(tasks, make_env, policy_from(args), args.max_decisions, args.max_actions, args.seconds)


if __name__ == "__main__":
    sys.exit(main())
