import ast
import json
import subprocess
SCHEMA = 'org.gnome.desktop.wm.keybindings'
PAIRS = [('switch-applications', 'switch-windows', '<Alt>Tab'), ('switch-applications-backward', 'switch-windows-backward', '<Shift><Alt>Tab')]

def bindings(value):
    value = value.strip()
    if value.startswith('@as '):
        value = value[4:]
    result = ast.literal_eval(value)
    if not isinstance(result, list) or any((not isinstance(x, str) for x in result)):
        raise ValueError('Unexpected gsettings keybinding value')
    return result

def window_bindings(before):
    after = {key: list(value) for key, value in before.items()}
    for apps, windows, shortcut in PAIRS:
        after[apps] = [x for x in after[apps] if x != shortcut]
        if shortcut not in after[windows]:
            after[windows].append(shortcut)
    return after

def configure():

    def read(key):
        return bindings(subprocess.check_output(['gsettings', 'get', SCHEMA, key], text=True))
    before = {key: read(key) for pair in PAIRS for key in pair[:2]}
    expected = window_bindings(before)
    for key, value in expected.items():
        subprocess.run(['gsettings', 'set', SCHEMA, key, repr(value)], check=True)
    after = {key: read(key) for key in before}
    if after != expected:
        raise RuntimeError('Window-switching settings did not persist')
    return {'version': 'shopping-window-cycle-v1', 'before': before, 'after': after}
if __name__ == '__main__':
    print(json.dumps(configure()))
