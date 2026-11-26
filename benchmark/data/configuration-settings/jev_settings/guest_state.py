import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import wave
import sqlite3
import tempfile
import socket
import shutil
from pathlib import Path
HOME = Path.home()
CHROME = HOME / '.config/jev-chrome'
THUNDERBIRD = HOME / '.thunderbird/jev-settings.default'
from app_mappings import ACCOUNTS, CHROME_DEFAULTS
from mork_folders import OFFLINE, folder_flags, msf_path, set_offline_before_launch

def sqlite_snapshot_query(path, query):
    paths = [path, Path(str(path) + '-wal')]
    for _ in range(10):
        before = {p.name: p.read_bytes() for p in paths if p.exists()}
        time.sleep(0.1)
        after = {p.name: p.read_bytes() for p in paths if p.exists()}
        if before != after:
            continue
        with tempfile.TemporaryDirectory(prefix='jev-readonly-snapshot-') as directory:
            for name, data in before.items():
                (Path(directory) / name).write_bytes(data)
            connection = sqlite3.connect('file:' + str(Path(directory) / path.name) + '?mode=ro', uri=True)
            try:
                if connection.execute('PRAGMA integrity_check').fetchone() != ('ok',):
                    raise RuntimeError('Copied database failed integrity_check')
                return connection.execute(query).fetchall()
            finally:
                connection.close()
    raise RuntimeError('Could not obtain a stable read-only SQLite snapshot')

def browser():
    if shutil.which('chromium'):
        return 'chromium', 'Chromium'
    if shutil.which('google-chrome'):
        return 'google-chrome', 'Google Chrome'
    raise RuntimeError('Chromium or Google Chrome is required')


def stop_apps(apps):
    names = {'vlc': 'vlc', 'chrome': 'chrome', 'thunderbird': 'thunderbird'}
    windows = subprocess.run(['wmctrl', '-lx'], capture_output=True, text=True, check=True).stdout.splitlines()
    for app in apps:
        name = names[app]
        result = subprocess.run(['pgrep', '-u', str(os.getuid()), '-x', name], capture_output=True, text=True)
        if result.returncode not in (0, 1):
            raise RuntimeError('Cannot inspect application processes')
        if result.returncode == 0:
            matching = [line.split()[0] for line in windows if name in line.lower() or (app == 'chrome' and 'chromium' in line.lower())]
            if not matching:
                raise RuntimeError('Running app has no window for normal shutdown: ' + app)
            for window in matching:
                subprocess.run(['wmctrl', '-ic', window], check=True)
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        if all((subprocess.run(['pgrep', '-u', str(os.getuid()), '-x', names[a]], stdout=subprocess.DEVNULL).returncode == 1 for a in apps)):
            return
        time.sleep(0.2)
    raise RuntimeError('Application did not exit normally before setup')

def fixtures(video_base64):
    paths = ['Downloads/Research', 'Pictures/Training', 'Pictures/Review', 'Pictures/PrivateReview', 'Pictures/Reading', 'Videos/Training', 'Videos/Review', 'Videos/PrivateReview', 'Documents/Protected']
    for name in paths:
        directory = HOME / name
        directory.mkdir(parents=True, exist_ok=True)
        (directory / 'Keep.txt').write_text('Existing protected material. Preserve this file.\n')
    with wave.open(str(HOME / 'Videos/Training/Lecture.wav'), 'wb') as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(8000)
        stream.writeframes(b'\x00\x00' * 8000)
    (HOME / 'Videos/Training/Lecture.srt').write_text('1\n00:00:00,000 --> 00:00:01,000\nExisting lecture subtitle\n')
    (HOME / 'Videos/Training/Lecture.mp4').write_bytes(base64.b64decode(video_base64))
    (HOME / 'Videos/Training/Keep.xspf').write_text('<?xml version="1.0" encoding="UTF-8"?>\n<playlist version="1" xmlns="http://xspf.org/ns/0/"><title>Existing training playlist</title><trackList><track><location>' + (HOME / 'Videos/Training/Lecture.mp4').as_uri() + '</location><title>Existing lecture</title></track></trackList></playlist>\n')
    return fixture_hashes()

def fixture_hashes():
    result = {}
    for parent in ['Downloads', 'Pictures', 'Videos', 'Documents/Protected']:
        root = HOME / parent
        if root.exists():
            for path in sorted(root.rglob('*')):
                if path.is_file() and (not path.is_symlink()):
                    result[str(path.relative_to(HOME))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result

def vlc_volume():
    source = 'import dbus,json\nbus=dbus.SessionBus()\nname="org.mpris.MediaPlayer2.vlc"\nvalue=None\nif bus.name_has_owner(name):\n    value=float(bus.get_object(name,"/org/mpris/MediaPlayer2").Get("org.mpris.MediaPlayer2.Player","Volume",dbus_interface="org.freedesktop.DBus.Properties"))\nprint(json.dumps(value))\n'
    result = subprocess.run(['/usr/bin/python3', '-c', source], capture_output=True, text=True, timeout=10, check=True)
    return json.loads(result.stdout)

def vlc_state():
    path = HOME / '.config/vlc/vlcrc'
    if not path.is_file():
        raise RuntimeError('VLC preferences file is missing')
    effective = {}
    active = {}
    for line in path.read_text().splitlines():
        match = re.match('^(#?)([A-Za-z0-9_-]+)=(.*)$', line)
        if not match:
            continue
        commented, key, value = match.groups()
        effective[key] = value
        if not commented:
            active[key] = value
    effective.update(active)
    return {'values': effective, 'active': active, 'semantic_settings': {**effective, 'runtime:volume': vlc_volume()}, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}

def setup_vlc(values):
    path = HOME / '.config/vlc/vlcrc'
    path.parent.mkdir(parents=True, exist_ok=True)
    values = {'qt-privacy-ask': '0', 'metadata-network-access': '0', **values}
    generated = subprocess.run(['vlc', '--reset-config', '--intf', 'dummy', 'vlc://quit'], capture_output=True, text=True, timeout=40)
    if generated.returncode or not path.is_file():
        raise RuntimeError('VLC could not generate native initial defaults')
    text = path.read_text()
    for key, value in values.items():
        text, count = re.subn('^#?' + re.escape(key) + '=.*$', lambda m: key + '=' + str(value), text, flags=re.M)
        if count != 1:
            raise RuntimeError('VLC initial key is missing or ambiguous: ' + key)
    path.write_text(text)
    qt = path.parent / 'vlc-qt-interface.conf'
    qt.write_text('[MainWindow]\npl-dock-status=true\nplaylist-visible=false\n[RecentsMRL]\nlist=@Invalid()\n')

def nested_set(data, key, value):
    parts = key.split('.')
    for part in parts[:-1]:
        data = data.setdefault(part, {})
    data[parts[-1]] = value

def nested_get(data, key, default=None):
    for part in key.split('.'):
        if not isinstance(data, dict) or part not in data:
            return default
        data = data[part]
    return data

def setup_chrome(values):
    profile = CHROME / 'Default'
    profile.mkdir(parents=True, exist_ok=True)
    prefs = {'browser': {'check_default_browser': False}, 'credentials_enable_service': False, 'profile': {'name': 'Configuration Lab', 'exit_type': 'Normal', 'exited_cleanly': True, 'password_manager_enabled': False}, 'bookmark_bar': {'show_on_all_tabs': True}}
    for key, value in values.items():
        kind, field = key.split(':', 1)
        if kind == 'pref':
            nested_set(prefs, field, value)
        elif kind == 'default':
            nested_set(prefs, 'profile.default_content_setting_values.' + field, value)
        elif kind == 'exception':
            permission, pattern = field.split(':', 1)
            if value != 'absent':
                entries = prefs['profile'].setdefault('content_settings', {}).setdefault('exceptions', {}).setdefault(permission, {})
                entries[pattern] = {'setting': value, 'last_modified': '13427078400000000'}
    (profile / 'Preferences').write_text(json.dumps(prefs))
    (CHROME / 'First Run').touch()
    page = HOME / 'Documents/Protected/Workspace.html'
    page.write_text('<!doctype html><meta charset="utf-8"><title>Configuration Lab</title><h1>Configuration Lab</h1><p>Existing workstation. Use the application menus to manage settings.</p>')
    roots = {name: {'children': [], 'date_added': '13427078400000000', 'date_modified': '0', 'id': str(i), 'name': title, 'type': 'folder'} for i, (name, title) in enumerate([('bookmark_bar', 'Bookmarks bar'), ('other', 'Other bookmarks'), ('synced', 'Mobile bookmarks')], 1)}
    roots['bookmark_bar']['children'] = [{'date_added': '13427078400000000', 'id': '4', 'name': 'Workstation', 'type': 'url', 'url': page.as_uri()}]
    (profile / 'Bookmarks').write_text(json.dumps({'roots': roots, 'version': 1}))
    (HOME / '.config/jev-chrome-watch.json').write_text(json.dumps(list(values)))
    log = open('/tmp/jev-web-fixture.log', 'ab')
    subprocess.Popen(['python3', '/tmp/web_fixture.py'], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    log.close()
    deadline = time.monotonic() + 15
    while True:
        try:
            with socket.create_connection(('127.0.0.1', 18733), timeout=1):
                break
        except OSError:
            if time.monotonic() >= deadline:
                raise RuntimeError('Loopback web fixture did not start')
            time.sleep(0.1)
    args = [browser()[0], '--headless', '--disable-gpu', '--no-first-run', '--no-default-browser-check', '--disable-sync', '--disable-background-networking', '--password-store=basic', '--user-data-dir=' + str(CHROME), '--host-resolver-rules=MAP *.lab.test 127.0.0.1', '--no-proxy-server', '--dump-dom', 'http://alerts.lab.test:18733/']
    if browser()[0] == 'chromium' and Path('/opt/jev-playwright/node').is_file():
        script = """(async () => {
          const context = await require('/opt/jev-playwright/package').chromium.launchPersistentContext(process.argv[1], {
            executablePath: '/usr/local/bin/chromium', headless: false,
            ignoreDefaultArgs: ['--enable-automation'], args: ['--disable-gpu', '--password-store=basic',
            '--host-resolver-rules=MAP *.lab.test 127.0.0.1', '--no-proxy-server']});
          try {
            const page = context.pages()[0];
            await page.goto('http://alerts.lab.test:18733/', {waitUntil:'domcontentloaded'});
            process.stdout.write(await page.locator('body').innerText());
          } finally { await context.close(); }
        })().catch(() => {process.exitCode=1;});"""
        args = ['/opt/jev-playwright/node', '-e', script, str(CHROME)]
    seeded = subprocess.run(args, capture_output=True, text=True, timeout=50)
    if seeded.returncode or 'Existing workstation session' not in seeded.stdout:
        raise RuntimeError('Chrome did not materialize the local existing login fixture')

def chrome_state():
    profile = CHROME / 'Default'
    raw = (profile / 'Preferences').read_bytes()
    prefs = json.loads(raw)
    watches = json.loads((HOME / '.config/jev-chrome-watch.json').read_text())
    values = {}
    for key in watches:
        kind, field = key.split(':', 1)
        if kind == 'pref':
            defaults = {'download.default_directory': str(HOME / 'Downloads'), 'download.prompt_for_download': False, 'plugins.always_open_pdf_externally': False}
            values[key] = nested_get(prefs, field, defaults.get(field))
        elif kind == 'default':
            values[key] = nested_get(prefs, 'profile.default_content_setting_values.' + field, CHROME_DEFAULTS[field])
        else:
            permission, pattern = field.split(':', 1)
            rules = nested_get(prefs, 'profile.content_settings.exceptions.' + permission, {})
            entry = rules.get(pattern, rules.get(pattern.replace(':443,', ',')))
            values[key] = entry['setting'] if entry else 'absent'

    def bookmark_tree(node):
        return {key: [bookmark_tree(x) for x in value] if key == 'children' else value for key, value in node.items() if key in {'name', 'type', 'url', 'children'}}
    bookmarks = json.loads((profile / 'Bookmarks').read_text())
    cookie_paths = [profile / 'Cookies', profile / 'Network/Cookies']
    cookie_path = next((p for p in cookie_paths if p.is_file()), None)
    if cookie_path is None:
        raise RuntimeError('Chrome native cookie database is missing')
    cookies = sqlite_snapshot_query(cookie_path, 'SELECT host_key,name,path,value,encrypted_value,is_secure,is_httponly,expires_utc FROM cookies ORDER BY host_key,name,path')
    protected_cookies = [list(row[:3]) + [hashlib.sha256(str(row[3]).encode() + bytes(row[4])).hexdigest()] + list(row[5:]) for row in cookies]
    if not any((row[1] == 'jev_session' for row in cookies)):
        cookie_present = False
    else:
        cookie_present = True
    history = profile / 'History'
    if not history.is_file():
        raise RuntimeError('Chrome History database is missing')
    urls = sqlite_snapshot_query(history, 'SELECT url,title,hidden FROM urls ORDER BY url,title,hidden')
    downloads = sqlite_snapshot_query(history, 'SELECT id,target_path,total_bytes,state FROM downloads ORDER BY id')
    semantic = dict(values)
    for kind, value in nested_get(prefs, 'profile.default_content_setting_values', {}).items():
        semantic['default:' + kind] = value
    for kind, entries in nested_get(prefs, 'profile.content_settings.exceptions', {}).items():
        if kind == 'site_engagement':
            continue
        if not isinstance(entries, dict):
            semantic['exception-metadata:' + kind] = entries
            continue
        for pattern, value in entries.items():
            canonical = re.sub('^(https://[^/:,]+),', '\\1:443,', pattern)
            setting = value.get('setting') if isinstance(value, dict) else value
            if kind == 'permission_autoblocking_data' and setting == {}:
                continue
            semantic['exception:' + kind + ':' + canonical] = setting
    return {'values': values, 'semantic_settings': semantic, 'sha256': hashlib.sha256(raw).hexdigest(), 'protected_content': {'history_urls': urls, 'downloads': downloads, 'cookies': protected_cookies, 'synthetic_login_present': cookie_present, 'bookmarks': {k: bookmark_tree(v) for k, v in bookmarks['roots'].items()}}}

def setup_thunderbird(values):
    THUNDERBIRD.mkdir(parents=True, exist_ok=True)
    prefs = {'mail.accountmanager.accounts': ','.join(('account' + str(i) for i in range(1, 9))), 'mail.accountmanager.defaultaccount': 'account1', 'mail.accountmanager.localfoldersserver': 'server8', 'mail.startup.enabledMailCheckOnce': False, 'mailnews.start_page.enabled': False, 'mail.shell.checkDefaultClient': False, 'app.update.enabled': False, 'mail.provider.enabled': False, 'mailnews.database.global.indexer.enabled': False, 'mail.server.server8.type': 'none', 'mail.server.server8.hostname': 'Local Folders', 'mail.server.server8.userName': 'nobody', 'mail.server.server8.name': 'Local Folders', 'mail.account.account8.server': 'server8', 'mail.server.server8.directory': str(THUNDERBIRD / 'Mail/Local Folders')}
    prefs.update({'offline.autoDetect': False, 'offline.startup_state': 2})
    for i, account in enumerate(ACCOUNTS, 1):
        server = f'mail.server.server{i}.'
        identity = f'mail.identity.id{i}.'
        folder = THUNDERBIRD / 'ImapMail' / account
        folder.mkdir(parents=True, exist_ok=True)
        prefs.update({f'mail.account.account{i}.server': 'server' + str(i), f'mail.account.account{i}.identities': 'id' + str(i), identity + 'fullName': account + ' Team', identity + 'useremail': account.lower() + '@lab.test', identity + 'htmlSigText': account + ' Team — existing signature', identity + 'htmlSigFormat': False, identity + 'valid': True, server + 'type': 'imap', server + 'hostname': '127.0.0.1', server + 'userName': account, server + 'name': account, server + 'port': 11430 + i, server + 'socketType': 0, server + 'authMethod': 3, server + 'directory': str(folder), server + 'login_at_startup': False, server + 'check_new_mail': False, server + 'use_idle': False, server + 'offline_download': True})
    for key, value in values.items():
        if not key.startswith(('permission:', 'folder-offline:')):
            prefs[key] = value
    (THUNDERBIRD / 'prefs.js').write_text('\n'.join(('user_pref(' + json.dumps(k) + ', ' + json.dumps(v, ensure_ascii=True) + ');' for k, v in sorted(prefs.items()))) + '\n')
    local = THUNDERBIRD / 'Mail/Local Folders'
    local.mkdir(parents=True, exist_ok=True)
    mail = 'From fixture@lab.test Sat Oct 31 12:00:00 2026\nMessage-ID: <protected-workstation@lab.test>\nFrom: Fixture <fixture@lab.test>\nTo: Team <team@lab.test>\nSubject: Existing workstation record\nDate: Sat, 31 Oct 2026 12:00:00 +0000\nX-Mozilla-Status: 0001\n\nPreserve this existing message and its folder.\n\n'
    for name in ['Inbox', 'Sent', 'Drafts', 'Templates', 'Archives', 'WrongTrash', 'Trash']:
        (local / name).write_text(mail if name == 'Inbox' else '')
    permissions = sqlite3.connect(THUNDERBIRD / 'permissions.sqlite')
    permissions.execute('CREATE TABLE IF NOT EXISTS moz_perms (id INTEGER PRIMARY KEY, origin TEXT, type TEXT, permission INTEGER, expireType INTEGER, expireTime INTEGER, modificationTime INTEGER)')
    permissions.execute('PRAGMA user_version=12')
    for key, value in values.items():
        if key.startswith('permission:') and value != 'absent':
            _, kind, origin = key.split(':', 2)
            permissions.execute('INSERT INTO moz_perms(origin,type,permission,expireType,expireTime,modificationTime) VALUES(?,?,?,0,0,?)', (origin, kind, value, 1793448000000))
    permissions.commit()
    permissions.close()
    (HOME / '.config/jev-thunderbird-watch.json').write_text(json.dumps({'keys': list(values), 'defaults': {k: v for k, v in prefs.items() if k not in values}}))

def prepare_mail_folders(values):
    root = HOME / '.config/jev-mail-fixture'
    root.mkdir(parents=True, exist_ok=True)
    log = open('/tmp/jev-mail-fixture.log', 'ab')
    subprocess.Popen(['python3', '/tmp/mail_fixture.py'], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    log.close()
    deadline = time.monotonic() + 15
    while not (root / 'ready').exists():
        if time.monotonic() > deadline:
            raise RuntimeError('Local IMAP fixture did not start')
        time.sleep(0.2)
    path = THUNDERBIRD / 'prefs.js'
    original = path.read_text()
    bootstrap = original
    for i in range(1, len(ACCOUNTS) + 1):
        bootstrap = re.sub('(user_pref\\("mail.server.server' + str(i) + '\\.login_at_startup", )false(\\);)', '\\g<1>true\\2', bootstrap)
    path.write_text(bootstrap)
    launch('thunderbird', {})
    deadline = time.monotonic() + 60
    seen = set()
    while time.monotonic() < deadline:
        if (root / 'protocol.jsonl').exists():
            for line in (root / 'protocol.jsonl').read_text().splitlines():
                event = json.loads(line)
                if re.search('\\b(LIST|LSUB)\\b', event['request'], re.I):
                    seen.add(event['account'])
        if len(seen) == len(ACCOUNTS):
            break
        time.sleep(0.5)
    if len(seen) != len(ACCOUNTS):
        raise RuntimeError('IMAP folder bootstrap incomplete: ' + ','.join(sorted(set(ACCOUNTS) - seen)))
    time.sleep(2)
    stop_apps(['thunderbird'])
    current = {}
    for line in path.read_text().splitlines():
        match = re.match('^user_pref\\(("(?:[^"\\\\]|\\\\.)*"),\\s*(.*)\\);$', line)
        if match:
            current[json.loads(match[1])] = json.loads(match[2])
    for line in original.splitlines():
        match = re.match('^user_pref\\(("(?:[^"\\\\]|\\\\.)*"),\\s*(.*)\\);$', line)
        if match:
            current[json.loads(match[1])] = json.loads(match[2])
    path.write_text('\n'.join(('user_pref(' + json.dumps(k) + ', ' + json.dumps(v) + ');' for k, v in sorted(current.items()))) + '\n')
    cache_path = THUNDERBIRD / 'folderCache.json'
    if not cache_path.is_file():
        raise RuntimeError('Normal Thunderbird shutdown did not save the folder cache')
    cache = json.loads(cache_path.read_text())
    for key, enabled in values.items():
        if key.startswith('folder-offline:'):
            account, folder = key.removeprefix('folder-offline:').split('/', 1)
            native_path = msf_path(THUNDERBIRD, account, folder)
            if str(native_path) not in cache:
                raise RuntimeError('Folder missing from native startup cache: ' + str(native_path))
            set_offline_before_launch(native_path, enabled)
            cache[str(native_path)]['flags'] = folder_flags(native_path)
    cache_path.write_text(json.dumps(cache))

def thunderbird_defaults(archive_path='/usr/lib/thunderbird/omni.ja'):
    import zipfile
    defaults = {}
    with zipfile.ZipFile(archive_path) as z:
        names = [n for n in z.namelist() if n == 'greprefs.js' or (n.startswith('defaults/pref/') and n.endswith('.js'))]
        for name in sorted(names):
            for match in re.finditer('pref\\("([^"\\n]+)",\\s*(true|false|-?\\d+|"(?:[^"\\\\]|\\\\.)*")\\s*\\);', z.read(name).decode()):
                defaults[match[1]] = json.loads(match[2])
    return defaults

def thunderbird_pref_value(prefs, defaults, key):
    generic = re.sub('^mail\\.(identity|server)\\.(id|server)\\d+\\.', lambda m: 'mail.' + m[1] + '.default.', key)
    if key in prefs:
        return prefs[key]
    if generic in defaults:
        return defaults[generic]
    if key in defaults:
        return defaults[key]
    if re.fullmatch('mail\\.server\\.server\\d+\\.trash_folder_name', key):
        return 'Trash'
    raise RuntimeError('Missing native preference and installed default: ' + key)

def thunderbird_state():
    raw = (THUNDERBIRD / 'prefs.js').read_bytes()
    prefs = {}
    for line in raw.decode().splitlines():
        match = re.match('^user_pref\\(("(?:[^"\\\\]|\\\\.)*"),\\s*(.*)\\);$', line)
        if match:
            prefs[json.loads(match[1])] = json.loads(match[2])
    watch = json.loads((HOME / '.config/jev-thunderbird-watch.json').read_text())
    defaults = thunderbird_defaults()
    permissions = {(kind, origin): permission for origin, kind, permission in sqlite_snapshot_query(THUNDERBIRD / 'permissions.sqlite', 'SELECT origin,type,permission FROM moz_perms')}
    values = {}
    for key in watch['keys']:
        if key.startswith('permission:'):
            _, kind, origin = key.split(':', 2)
            values[key] = permissions.get((kind, origin), 'absent')
        elif key.startswith('folder-offline:'):
            account, folder = key.removeprefix('folder-offline:').split('/', 1)
            values[key] = bool(folder_flags(msf_path(THUNDERBIRD, account, folder)) & OFFLINE)
        else:
            values[key] = thunderbird_pref_value(prefs, defaults, key)
    content = {}
    for path in sorted((THUNDERBIRD / 'Mail/Local Folders').rglob('*')):
        if path.is_file() and (not path.suffix):
            data = re.sub(b'^X-Mozilla-Status2?:[^\\n]*\\n', b'', path.read_bytes(), flags=re.M)
            content[str(path.relative_to(THUNDERBIRD))] = hashlib.sha256(data).hexdigest()
    identity = {k: v for k, v in prefs.items() if re.match('mail.identity.id\\d+\\.(fullName|useremail|htmlSigText|htmlSigFormat)$', k)}
    semantic = {}
    for number in range(1, len(ACCOUNTS) + 1):
        for kind, item in [('server', 'server'), ('identity', 'id')]:
            prefix = 'mail.' + kind + '.default.'
            semantic.update({'mail.' + kind + '.' + item + str(number) + '.' + k.removeprefix(prefix): v for k, v in defaults.items() if k.startswith(prefix)})
    volatile = {'lastFilterTime', 'nextFilterTime', 'directory-rel'}
    for key, value in {**defaults, **prefs}.items():
        if re.match('^mail\\.(server\\.server\\d+|identity\\.id\\d+)\\.', key) or key.startswith(('mail.mdn.', 'mail.receipt.', 'mail.request.')):
            if key.rsplit('.', 1)[-1] not in volatile:
                semantic[key] = value
    semantic.update(values)
    for cache in (THUNDERBIRD / 'ImapMail').rglob('*.msf'):
        relative = cache.relative_to(THUNDERBIRD / 'ImapMail')
        if len(relative.parts) < 2:
            continue
        account, *folders = relative.parts
        if account not in ACCOUNTS:
            continue
        folder = '/'.join((x.removesuffix('.sbd').removesuffix('.msf') for x in folders))
        folder = 'Inbox' if folder == 'INBOX' else folder
        semantic['folder-offline:' + account + '/' + folder] = bool(folder_flags(cache) & OFFLINE)
    server_mail = json.loads((HOME / '.config/jev-mail-fixture/state.json').read_text())
    for folders in server_mail.values():
        for messages in folders.values():
            for message in messages:
                message['flags'] = [f for f in message['flags'] if f not in {'\\Seen', '\\Recent'}]
    return {'values': values, 'semantic_settings': semantic, 'sha256': hashlib.sha256(raw).hexdigest(), 'protected_content': {'local_mail': content, 'server_mail': server_mail, 'identities': identity}}

def app_command(app):
    if app == 'vlc':
        argv = ['vlc', '--no-qt-privacy-ask']
        window = 'VLC media player'
    elif app == 'chrome':
        argv = [browser()[0], *(['--no-sandbox'] if browser()[0] == 'chromium' and {n for _, n in socket.if_nameindex()} == {'lo'} else []), '--user-data-dir=' + str(CHROME), '--no-first-run', '--no-default-browser-check', '--disable-sync', '--disable-background-networking', '--password-store=basic', '--start-maximized', (HOME / 'Documents/Protected/Workspace.html').as_uri()]
        window = browser()[1]
    elif app == 'thunderbird':
        argv = ['thunderbird', '--no-remote', '--profile', str(THUNDERBIRD)]
        window = 'Thunderbird'
    else:
        raise ValueError('Unknown app')
    return (argv, window)

def install_launchers(apps):
    directory = HOME / '.local/share/applications'
    directory.mkdir(parents=True, exist_ok=True)
    for app in apps:
        if app not in {'chrome', 'thunderbird'}:
            continue
        argv, window = app_command(app)
        if any((re.search('[\\s"\\\\]', arg) for arg in argv)):
            raise RuntimeError('Unexpected Desktop Entry argument requiring quoting')
        name = browser()[0] if app == 'chrome' else 'thunderbird'
        klass = ('Chromium-browser' if name == 'chromium' else 'Google-chrome') if app == 'chrome' else 'thunderbird'
        (directory / (name + '.desktop')).write_text('[Desktop Entry]\nType=Application\nName=' + window + '\nExec=' + ' '.join(argv) + '\nIcon=' + name + '\nTerminal=false\nStartupWMClass=' + klass + '\nCategories=Network;\n')
    subprocess.run(['update-desktop-database', str(directory)], check=True, capture_output=True)

def launch(app, payload):
    argv, window = app_command(app)
    log = open('/tmp/jev-' + app + '.log', 'ab')
    subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, env={**os.environ, 'QT_ACCESSIBILITY': '1'})
    log.close()
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        windows = subprocess.run(['wmctrl', '-l'], capture_output=True, text=True).stdout
        if window.lower() in windows.lower():
            subprocess.run(['wmctrl', '-r', window, '-b', 'add,maximized_vert,maximized_horz'], check=False)
            subprocess.run(['wmctrl', '-a', window], check=False)
            time.sleep(3)
            return
        time.sleep(0.5)
    raise RuntimeError(app + ' did not expose its initial window')

def setup(payload):
    apps = payload['apps']
    stop_apps(apps)
    fixtures(payload['video_base64'])
    for app in apps:
        if app == 'vlc':
            setup_vlc(payload['initial_native']['vlc'])
        elif app == 'chrome':
            setup_chrome(payload['initial_native'][app])
        elif app == 'thunderbird':
            setup_thunderbird(payload['initial_native'][app])
            prepare_mail_folders(payload['initial_native'][app])
        else:
            raise NotImplementedError('App setup is not validated yet: ' + app)
    for selection in ['clipboard', 'primary']:
        subprocess.run(['xclip', '-selection', selection, '-in'], input=b'', stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=True)
    install_launchers(apps)
    for app in apps:
        launch(app, payload)
        if app in {'chrome', 'thunderbird'}:
            stop_apps([app])
            launch(app, payload)
    state = read(apps)
    if 'chrome' in apps and (not state['chrome']['protected_content']['synthetic_login_present']):
        raise RuntimeError('Existing Chrome login cookie was not present after initialization')
    return {'assets': fixture_hashes(), 'apps': apps, 'state': state}

def read(apps):
    result = {'fixture_hashes': fixture_hashes()}
    for app in apps:
        if app == 'vlc':
            result[app] = vlc_state()
        elif app == 'chrome':
            result[app] = chrome_state()
        elif app == 'thunderbird':
            result[app] = thunderbird_state()
        else:
            raise NotImplementedError('App getter is not validated yet: ' + app)
    return result

def main():
    operation = sys.argv[1]
    payload = json.loads(base64.b64decode(sys.argv[2]))
    if operation == 'setup':
        result = setup(payload)
    elif operation == 'read':
        result = read(payload['apps'])
    elif operation == 'runtime_controls':
        result = {'vlc_volume': vlc_volume()}
    else:
        raise ValueError('Unknown administrative operation')
    print(json.dumps(result, ensure_ascii=False))
if __name__ == '__main__':
    main()
