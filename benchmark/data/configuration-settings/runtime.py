from .jev_settings import checks, evaluator, runtime


def definition(task):
    return {**task.setup_data, "evaluator": task.goals}


async def setup(task, desktop):
    config = definition(task)
    initial = await runtime.setup_task(desktop, config)
    checks.validate_initial(config, initial)
    state = initial["state"]
    return {"initial": state, "volume": runtime.retain_runtime_volume(state, None)}


async def after_action(task, desktop, state):
    if "vlc" in task.setup_data["related_apps"]:
        controls = await runtime.guest_operation(desktop, "runtime_controls", {})
        if controls["vlc_volume"] is not None:
            state["volume"] = controls["vlc_volume"]


async def evaluate(task, desktop, state, end_reason):
    config = definition(task)
    observed = await runtime.read_state(desktop, config)
    runtime.retain_runtime_volume(observed, state["volume"])
    report = evaluator.evaluate(config, observed, state["initial"], audit_passed=True)
    return {**report, "score": checks.episode_score(report["score"], end_reason)}
