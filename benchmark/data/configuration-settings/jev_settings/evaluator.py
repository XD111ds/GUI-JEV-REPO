class EvaluationError(RuntimeError):
    pass

def compare(actual, requirement):
    if requirement['operator'] == 'nonzero':
        try:
            return (int(actual) != 0) is requirement['value']
        except (ValueError, TypeError) as exc:
            raise EvaluationError('A numeric native preference could not be parsed') from exc
    if requirement['operator'] == 'equal':
        return str(actual) == str(requirement['value'])
    raise EvaluationError('Unknown verifier operator')

def evaluate(task, observed, initial, *, audit_passed):
    expected = task['evaluator']['expected']
    results = {'targets': [], 'protected': []}
    for kind in results:
        for app, requirements in expected[kind].items():
            if app not in observed or 'values' not in observed[app]:
                raise EvaluationError('Native app state was not returned: ' + app)
            values = observed[app]['values']
            for key, requirement in requirements.items():
                if key not in values:
                    raise EvaluationError('Native preference missing without a declared default: ' + app + '.' + key)
                results[kind].append({'field': app + '.' + key, 'actual': values[key], 'expected': requirement, 'passed': compare(values[key], requirement)})
    if 'fixture_hashes' not in observed or 'fixture_hashes' not in initial:
        raise EvaluationError('Protected fixture inventory was not returned')
    fixture_ok = observed['fixture_hashes'] == initial['fixture_hashes']
    content_ok = {}
    semantic_differences = {}
    for app in task['related_apps']:
        if 'protected_content' in initial[app]:
            if 'protected_content' not in observed[app]:
                raise EvaluationError('Protected application content getter missing: ' + app)
            content_ok[app] = observed[app]['protected_content'] == initial[app]['protected_content']
        if 'semantic_settings' in initial[app]:
            if 'semantic_settings' not in observed[app]:
                raise EvaluationError('Native semantic settings getter missing: ' + app)
            before, after = (initial[app]['semantic_settings'], observed[app]['semantic_settings'])
            allowed = set(expected['targets'].get(app, {}))
            semantic_differences[app] = [{'field': key, 'before': before.get(key), 'after': after.get(key)} for key in sorted(set(before) | set(after)) if key not in allowed and (key not in before or key not in after or before[key] != after[key])]
    state_ok = all((item['passed'] for group in results.values() for item in group)) and fixture_ok and all(content_ok.values()) and (not any(semantic_differences.values()))
    return {**results, 'fixtures_unchanged': fixture_ok, 'state_passed': state_ok, 'protected_app_content': content_ok, 'unexpected_native_changes': semantic_differences, 'type_free_audit_passed': audit_passed, 'score': int(state_ok and audit_passed)}
