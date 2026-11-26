from __future__ import annotations
import base64
import configparser
import copy
import hashlib
import json
import mailbox
import os
import re
import stat
import sys
from collections import Counter
from datetime import datetime
from email import policy
from email.parser import BytesParser
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote

def relative_path(value: str) -> str:
    if not isinstance(value, str) or not value or '\x00' in value:
        raise ValueError('A nonempty relative path is required')
    path = PurePosixPath(value)
    if path.is_absolute() or '..' in path.parts or value != path.as_posix():
        raise ValueError('Task paths must be normalized, relative and confined')
    return value

def inventory(directory: Path) -> dict:
    result = {}
    try:
        root_mode = directory.lstat().st_mode
    except FileNotFoundError:
        return result
    if not stat.S_ISDIR(root_mode):
        return {'.': {'kind': 'unsupported'}}

    def visit(parent: Path) -> None:
        with os.scandir(parent) as entries:
            for entry in entries:
                path = Path(entry.path)
                relative = path.relative_to(directory).as_posix()
                mode = entry.stat(follow_symlinks=False).st_mode
                if stat.S_ISDIR(mode):
                    result[relative] = {'kind': 'directory'}
                    visit(path)
                elif stat.S_ISREG(mode):
                    result[relative] = {'kind': 'file', 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
                else:
                    result[relative] = {'kind': 'unsupported'}
    visit(directory)
    return dict(sorted(result.items()))

def asset_bytes(payload: dict, name: str) -> bytes:
    record = payload['assets'][relative_path(name)]
    content = base64.b64decode(record['base64'], validate=True)
    if hashlib.sha256(content).hexdigest() != record['sha256']:
        raise ValueError('Asset content disagrees with its frozen manifest')
    return content

def create_file(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as stream:
        stream.write(content)

def files_setup(payload: dict) -> dict:
    task = payload['task']
    home = Path(payload['home'])
    root = home / relative_path(task['root_relative'])
    if root.exists() or root.is_symlink():
        raise RuntimeError('Setup refuses to repair or overwrite a run; perform a complete reset')
    root.mkdir(parents=True)
    for directory in task['directories']:
        (root / relative_path(directory)).mkdir(parents=True, exist_ok=True)
    trash = home / '.local/share/Trash'
    for directory in ('files', 'info'):
        (trash / directory).mkdir(parents=True, exist_ok=True)
    baseline_trash = inventory(trash)
    seeded_trash = {}
    for entry in task['files']:
        content = asset_bytes(payload, entry['asset'])
        if entry.get('initial_trash'):
            original = root / relative_path(entry['initial'])
            stored = task['task_id'] + '-' + entry['key'] + '-' + original.name
            create_file(trash / 'files' / stored, content)
            information = '[Trash Info]\nPath=' + quote(str(original), safe='/') + '\nDeletionDate=2026-10-31T09:00:00\n'
            create_file(trash / 'info' / (stored + '.trashinfo'), information.encode())
            seeded_trash[entry['key']] = {'stored_name': stored, 'original_path': str(original)}
        elif entry.get('initial') is not None:
            path = root / relative_path(entry['initial'])
            create_file(path, content)
            path.chmod(entry.get('initial_mode', 420))
    return {'root': str(root), 'initial_inventory': inventory(root), 'baseline_trash': baseline_trash, 'seeded_trash': seeded_trash, 'initial_trash_inventory': inventory(trash)}

def files_evaluate(payload: dict) -> dict:
    task = payload['task']
    root = Path(payload['home']) / relative_path(task['root_relative'])
    expected = {directory: {'kind': 'directory'} for directory in task['final_directories']}
    checks = []
    for entry in task['files']:
        digest = payload['assets'][entry['asset']]['sha256']
        for destination in entry['final']:
            relative_path(destination)
            if destination in expected:
                raise ValueError('Expected output paths collide')
            expected[destination] = {'kind': 'file', 'sha256': digest}
    actual = inventory(root)
    for destination, value in expected.items():
        checks.append({'name': 'output:' + destination, 'passed': actual.get(destination) == value})
    checks.append({'name': 'exact_workspace_inventory', 'passed': actual == expected})
    for entry in task['files']:
        if 'final_mode' in entry:
            for destination in entry['final']:
                path = root / destination
                try:
                    actual_mode = stat.S_IMODE(path.lstat().st_mode)
                except FileNotFoundError:
                    actual_mode = None
                checks.append({'name': 'permissions:' + destination, 'passed': actual_mode == entry['final_mode']})
    trash = Path(payload['home']) / '.local/share/Trash'
    current_trash = inventory(trash)
    initial = payload['initial_state']
    baseline = initial['baseline_trash']
    checks.append({'name': 'preexisting_trash_unchanged', 'passed': all((current_trash.get(name) == value for name, value in baseline.items()))})
    additions = {name: value for name, value in current_trash.items() if name not in baseline}
    expected_trashed = {}
    for entry in task['files']:
        if entry.get('trash'):
            source = root / relative_path(entry.get('trash_from', entry['initial']))
            expected_trashed[str(source)] = payload['assets'][entry['asset']]['sha256']
    found_trashed = {}
    used_paths = set()
    malformed = []
    for relative, value in additions.items():
        if not relative.startswith('info/') or not relative.endswith('.trashinfo'):
            continue
        if value['kind'] != 'file':
            malformed.append(relative)
            continue
        name = Path(relative).name.removesuffix('.trashinfo')
        data_path = 'files/' + name
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read_string((trash / relative).read_text())
            original = unquote(parser['Trash Info']['Path'])
            datetime.strptime(parser['Trash Info']['DeletionDate'], '%Y-%m-%dT%H:%M:%S')
            if original in found_trashed or additions.get(data_path, {}).get('kind') != 'file':
                malformed.append(relative)
                continue
            found_trashed[original] = additions[data_path]['sha256']
            used_paths.update({relative, data_path})
        except (configparser.Error, KeyError, ValueError, UnicodeError):
            malformed.append(relative)
    checks.append({'name': 'exact_trash_contents_and_provenance', 'passed': not malformed and set(additions) == used_paths and (found_trashed == expected_trashed)})
    for entry in task['files']:
        if entry.get('initial_trash') and entry.get('trash'):
            name = initial['seeded_trash'][entry['key']]['stored_name']
            paths = ['files/' + name, 'info/' + name + '.trashinfo']
            checks.append({'name': 'protected_initial_trash:' + entry['key'], 'passed': all((current_trash.get(path) == initial['initial_trash_inventory'][path] for path in paths))})
    return {'score': int(all((check['passed'] for check in checks))), 'checks': checks, 'workspace_inventory': actual, 'trash_inventory': current_trash, 'read_only': True}

def message_fingerprint(message) -> str:
    headers = {name: str(message.get(name, '')) for name in ('Message-ID', 'From', 'To', 'Date', 'Subject')}
    parts = []
    for part in message.walk():
        if part.is_multipart():
            continue
        content = part.get_payload(decode=True) or b''
        if part.get_content_maintype() == 'text':
            content = content.replace(b'\r\n', b'\n').rstrip(b'\n') + b'\n'
        parts.append({'content_type': part.get_content_type(), 'charset': part.get_content_charset(), 'filename': part.get_filename(), 'sha256': hashlib.sha256(content).hexdigest()})
    return hashlib.sha256(json.dumps({'headers': headers, 'parts': parts}, sort_keys=True).encode()).hexdigest()

def mailboxes(local: Path):
    for path in sorted(local.rglob('*')):
        if path.is_symlink():
            raise RuntimeError('Symlink in the task mail store')
        if not path.is_file() or path.suffix in {'.msf', '.dat', '.json'}:
            continue
        relative = path.relative_to(local).as_posix()
        folder = '/'.join((part.removesuffix('.sbd') for part in PurePosixPath(relative).parts))
        yield (path, folder)

def mail_inventory(local: Path) -> list:
    messages = []
    for path, folder in mailboxes(local):
        before = path.stat()
        box = mailbox.mbox(str(path), factory=lambda stream: BytesParser(policy=policy.default).parse(stream), create=False)
        try:
            for message in box:
                flag_text = message.get('X-Mozilla-Status', '0000').strip()
                if not re.fullmatch('[0-9a-fA-F]{4}', flag_text):
                    raise ValueError('Malformed Thunderbird message status')
                flags = int(flag_text, 16)
                if flags & 8:
                    continue
                messages.append({'folder': folder, 'message_id': str(message.get('Message-ID', '')), 'fingerprint': message_fingerprint(message), 'read': bool(flags & 1), 'starred': bool(flags & 4), 'tags': sorted(message.get('X-Mozilla-Keys', '').split())})
        finally:
            box.close()
        after = path.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise RuntimeError('Mail store changed during read-only inspection')
    return sorted(messages, key=lambda message: (message['message_id'], message['folder'], message['fingerprint']))

def mail_setup(payload: dict) -> dict:
    home = Path(payload['home'])
    task = payload['task']
    profile = home / '.thunderbird/batch30.default-release'
    if profile.exists() or profile.is_symlink():
        raise RuntimeError('Task mail profile already exists; complete reset is required')
    local = profile / 'Mail/Local Folders'
    local.mkdir(parents=True)
    for folder in task['folders']:
        parts = PurePosixPath(relative_path(folder)).parts
        physical = local.joinpath(*(part + '.sbd' for part in parts[:-1]), parts[-1])
        create_file(physical, b'')
    for entry in task['messages']:
        parts = PurePosixPath(entry['initial_folder']).parts
        physical = local.joinpath(*(part + '.sbd' for part in parts[:-1]), parts[-1])
        content = asset_bytes(payload, entry['asset'])
        message = mailbox.mboxMessage(content)
        message.set_from('batch30.invalid Sat Oct 31 09:00:00 2026')
        for header in ('X-Mozilla-Status', 'X-Mozilla-Status2', 'X-Mozilla-Keys'):
            while header in message:
                del message[header]
        flags = int(entry.get('initial_read', False)) | (4 if entry.get('initial_starred') else 0)
        message['X-Mozilla-Status'] = f'{flags:04x}'
        message['X-Mozilla-Status2'] = '00000000'
        message['X-Mozilla-Keys'] = ' '.join(entry.get('initial_tags', [])) + ' ' * 80
        box = mailbox.mbox(str(physical), create=False)
        try:
            box.add(message)
            box.flush()
        finally:
            box.close()
    prefs = {'app.use_without_mail_account': True, 'mail.accountmanager.accounts': 'account1', 'mail.accountmanager.localfoldersserver': 'server1', 'mail.accountmanager.defaultaccount': 'account1', 'mail.account.account1.server': 'server1', 'mail.account.lastKey': 1, 'mail.server.server1.type': 'none', 'mail.server.server1.hostname': 'Local Folders', 'mail.server.server1.name': 'Local Folders', 'mail.server.server1.userName': 'nobody', 'mail.server.server1.directory': str(local), 'mail.server.server1.directory-rel': '[ProfD]Mail/Local Folders', 'mail.server.server1.storeContractID': '@mozilla.org/msgstore/berkeleystore;1', 'mail.server.server1.login_at_startup': False, 'mail.server.server1.check_new_mail': False, 'mail.server.server1.download_on_biff': False, 'mail.smtpservers': '', 'mail.shell.checkDefaultClient': False, 'mailnews.start_page.enabled': False, 'mailnews.start_page_override.mstone': 'ignore', 'mail.inappnotifications.enabled': False, 'datareporting.policy.firstRunURL': '', 'datareporting.policy.dataSubmissionPolicyBypassNotification': True, 'datareporting.healthreport.uploadEnabled': False, 'mailnews.message_display.disable_remote_image': True, 'mailnews.display.prefer_plaintext': True, 'mailnews.default_view_flags': 0, 'mailnews.default_sort_order': 1, 'mailnews.default_sort_type': 18, 'mailnews.mark_message_read.auto': False, 'mailnews.database.global.indexer.enabled': False, 'mailnews.offline': True, 'network.manage-offline-status': False, 'offline.startup_state': 3, 'mail.prompt_purge_threshhold': False, 'mail.biff.play_sound': False, 'mail.biff.show_alert': False, 'mail.folderpane.showColumns': True, 'mail.tags.$label1.tag': 'Important', 'mail.tags.$label2.tag': 'Work', 'mail.tags.$label3.tag': 'Personal', 'mail.tags.$label4.tag': 'To Do', 'mail.tags.$label5.tag': 'Later'}
    create_file(profile / 'user.js', ''.join(('user_pref(' + json.dumps(key) + ', ' + json.dumps(value) + ');\n' for key, value in prefs.items())).encode())
    return {'profile': str(profile), 'local_folders': str(local), 'initial_mail_inventory': mail_inventory(local)}

def mail_evaluate(payload: dict) -> dict:
    task = payload['task']
    local = Path(payload['home']) / '.thunderbird/batch30.default-release/Mail/Local Folders'
    if not local.is_dir() or local.is_symlink():
        raise RuntimeError('The task mail store is unavailable')
    actual = mail_inventory(local)
    expected_keys = Counter()
    checks = []
    for entry in task['messages']:
        message = BytesParser(policy=policy.default).parsebytes(asset_bytes(payload, entry['asset']))
        message_id = str(message['Message-ID'])
        fingerprint = message_fingerprint(message)
        for folder in entry['final_folders']:
            expected_keys[message_id, folder] += 1
            matched = [item for item in actual if item['message_id'] == message_id and item['folder'] == folder]
            correct = len(matched) == 1 and matched[0]['fingerprint'] == fingerprint
            if correct:
                for name in ('read', 'starred', 'tags'):
                    expected = entry.get('final_' + name)
                    if expected is not None:
                        correct = correct and matched[0][name] == (sorted(expected) if name == 'tags' else expected)
            checks.append({'name': entry['key'] + ':' + folder, 'passed': correct})
    actual_keys = Counter(((item['message_id'], item['folder']) for item in actual))
    checks.append({'name': 'exact_live_message_inventory', 'passed': actual_keys == expected_keys})
    folders = sorted((folder for path, folder in mailboxes(local)))
    checks.append({'name': 'exact_mail_folder_inventory', 'passed': folders == sorted(task['folders'])})
    return {'score': int(all((check['passed'] for check in checks))), 'checks': checks, 'mail_inventory': actual, 'mail_folders': folders, 'read_only': True}

def setup(payload: dict) -> dict:
    return {'files': files_setup, 'mail': mail_setup}[payload['task']['kind']](payload)

def evaluate(payload: dict) -> dict:
    return {'files': files_evaluate, 'mail': mail_evaluate}[payload['task']['kind']](payload)

def validate_initial(payload: dict) -> dict:
    initial = copy.deepcopy(payload)
    task = initial['task']
    if task['kind'] == 'files':
        task['final_directories'] = task['directories']
        for entry in task['files']:
            entry['final'] = [entry['initial']] if entry['initial'] is not None and (not entry.get('initial_trash')) else []
            entry['trash'] = bool(entry.get('initial_trash'))
            entry['final_mode'] = entry.get('initial_mode', 420)
    else:
        for entry in task['messages']:
            entry['final_folders'] = [entry['initial_folder']]
            for name, default in (('read', False), ('starred', False), ('tags', [])):
                entry['final_' + name] = entry.get('initial_' + name, default)
    return evaluate(initial)
if __name__ == '__main__':
    request = json.loads(base64.b64decode(sys.argv[1], validate=True))
    operation = sys.argv[2]
    function = {'setup': setup, 'evaluate': evaluate, 'validate_initial': validate_initial}[operation]
    print(json.dumps(function(request), sort_keys=True))
