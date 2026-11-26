from __future__ import annotations
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
SHOP = Path('/opt/shop')
SHARE = Path('/opt/shop/share')

def windows() -> list[str]:
    return subprocess.check_output(['wmctrl', '-lx'], text=True).splitlines()

def wait_window(title: str, timeout: float=45) -> str:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        matches = [line.split()[0] for line in windows() if title in line]
        if len(matches) == 1:
            return matches[0]
        time.sleep(0.3)
    raise TimeoutError(f'Expected one Chrome window titled {title!r}')

def window_command(window: str, *args: str) -> None:
    subprocess.run(['wmctrl', '-i', '-r', window, *args], check=True)

def main() -> None:
    import pyautogui
    task_bytes = (SHOP / 'task.json').read_bytes()
    task = json.loads(task_bytes)
    if list(pyautogui.size()) != [1920, 1080]:
        raise RuntimeError('Shopping requires the fixed 1920x1080 desktop')
    if (SHARE / 'shopping-setup.json').exists():
        raise RuntimeError('This desktop already has a shopping setup; recreate it for a reset')
    try:
        with socket.create_connection(('127.0.0.1', 7777), timeout=1):
            raise RuntimeError('Port 7777 is already occupied; use a fresh desktop')
    except OSError:
        pass
    chrome = shutil.which('google-chrome') or shutil.which('chromium')
    if not chrome or not shutil.which('wmctrl'):
        raise RuntimeError('Fixed desktop needs Chrome and wmctrl')
    SHARE.mkdir(parents=True, exist_ok=True)
    for line in windows():
        if 'chrome' in line.lower() or 'chromium' in line.lower():
            subprocess.run(['wmctrl', '-ic', line.split()[0]], check=True)
    if shutil.which('gnome-extensions'):
        subprocess.run(['gnome-extensions', 'disable', 'ding@rastersoft.com'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    for cmdline in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            if b'com.rastersoft.ding' in cmdline.read_bytes():
                os.kill(int(cmdline.parent.name), 15)
        except (OSError, ProcessLookupError):
            pass
    env = dict(os.environ, SHOP_TASK=str(SHOP / 'task.json'), SHOP_STATE=str(SHARE / 'shop_state.json'))
    with (SHARE / 'shop-server.log').open('w') as log:
        server = subprocess.Popen([sys.executable, str(SHOP / 'shop_server.py')], env=env, stdout=log, stderr=log, start_new_session=True)
    end = time.monotonic() + 30
    while True:
        try:
            with urllib.request.urlopen('http://127.0.0.1:7777/api/task', timeout=2) as response:
                if json.load(response)['id'] != task['id']:
                    raise RuntimeError('Unexpected task served on port 7777')
            break
        except OSError:
            if server.poll() is not None or time.monotonic() > end:
                raise RuntimeError('Store failed to start; inspect shop-server.log')
            time.sleep(0.3)
    flags = ['--no-sandbox', '--password-store=basic', '--no-proxy-server', '--disable-background-networking', '--disable-gpu', '--no-first-run', '--no-default-browser-check', '--disable-session-crashed-bubble', '--disable-dev-shm-usage', '--disable-translate', '--window-position=0,0', '--window-size=1920,1080', '--kiosk']
    profiles = [('shop', 'http://127.0.0.1:7777/', 'Northstar Supply'), ('list', 'file:///opt/shop/share/shopping_list.html', 'Shopping List ' + task['id'])]
    ids = []
    for profile, url, title in profiles:
        with (SHARE / f'chrome-{profile}.log').open('w') as log:
            subprocess.Popen([chrome, f'--user-data-dir=/tmp/chrome-{profile}', *flags, url], stdout=log, stderr=log, start_new_session=True)
        window = wait_window(title)
        window_command(window, '-b', 'add,fullscreen')
        ids.append(window)
    for line in windows():
        if ('chrome' in line.lower() or 'chromium' in line.lower()) and line.split()[0] not in ids:
            subprocess.run(['wmctrl', '-ic', line.split()[0]], check=True)
    subprocess.run(['wmctrl', '-ia', ids[1]], check=True)
    time.sleep(1)
    current = json.loads((SHARE / 'shop_state.json').read_text())
    if current != task['initial_state']:
        raise RuntimeError('Store state differs from the frozen task initial_state')
    pyautogui.moveTo(1900, 1060)
    result = {'task_id': task['id'], 'server_pid': server.pid, 'windows': ids, 'initial_foreground': 'shopping_list', 'resolution': [1920, 1080], 'display': os.environ.get('DISPLAY'), 'status': 'ready'}
    (SHARE / 'shopping-setup.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result))
if __name__ == '__main__':
    main()
