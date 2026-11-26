from .evaluator import evaluate
def validate_initial(task, initial):
    state = initial['state']
    for app, values in task['setup_payload']['initial_native'].items():
        for key, value in values.items():
            if state[app]['values'].get(key) != value:
                raise RuntimeError('Initial native preference mismatch: ' + app + '.' + key)
    noop = evaluate(task, state, state, audit_passed=True)
    if noop['score'] != 0:
        raise RuntimeError('No-op unexpectedly satisfies the task')
    return noop

def episode_score(state_score, end_reason):
    return state_score if end_reason in {'terminate:success', 'natural_language_final'} else 0
