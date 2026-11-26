import base64
import hashlib
import json
import shlex
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]

async def guest_operation(interface, operation, payload):
    encoded = base64.b64encode(json.dumps(payload).encode()).decode()
    result = await interface.run_command('python3 /tmp/jev-settings-state.py ' + shlex.quote(operation) + ' ' + shlex.quote(encoded), timeout=240 if operation == 'setup' else 120)
    if result.returncode:
        raise RuntimeError('Guest ' + operation + ' failed: ' + result.stderr[-2000:] + result.stdout[-1000:])
    try:
        return json.loads(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError) as exc:
        raise RuntimeError('Guest state export was not valid JSON') from exc

async def setup_task(interface, task):
    helper = ROOT / 'jev_settings/guest_state.py'
    await interface.write_bytes('/tmp/app_mappings.py', (ROOT / 'jev_settings/app_mappings.py').read_bytes())
    for name in ['mail_fixture.py', 'mork_folders.py', 'web_fixture.py']:
        await interface.write_bytes('/tmp/' + name, (ROOT / 'jev_settings' / name).read_bytes())
    await interface.write_bytes('/tmp/jev-settings-state.py', helper.read_bytes())
    payload = {**task['setup_payload'], 'video_base64': base64.b64encode((ROOT / 'materials/fixtures/Lecture.mp4').read_bytes()).decode()}
    result = await guest_operation(interface, 'setup', payload)
    result['guest_helper_sha256'] = hashlib.sha256(helper.read_bytes()).hexdigest()
    return result

async def read_state(interface, task):
    return await guest_operation(interface, 'read', {'apps': task['related_apps']})

def retain_runtime_volume(observed, last_volume):
    if 'vlc' not in observed:
        return last_volume
    semantic = observed['vlc']['semantic_settings']
    current = semantic.get('runtime:volume')
    if current is None:
        if last_volume is None:
            raise RuntimeError('No native VLC volume observation available')
        semantic['runtime:volume'] = last_volume
    return semantic['runtime:volume']
