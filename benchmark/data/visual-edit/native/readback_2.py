import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import shlex
import uuid
import xml.etree.ElementTree as ET
from .paths import ROOT
READBACK_VERSION = 1
RENDER_NAME = 'saved-project.mkv'
REPORT_NAME = 'project-readback.json'

def sha256(data):
    return hashlib.sha256(data).hexdigest()

def props(node):
    return {p.get('name'): p.text or '' for p in node.findall('property')}

def references(task_id, data, asset_overrides=None):
    root = ET.fromstring(data)
    project_dir = PurePosixPath('/home/user/Desktop/visual-edit') / task_id
    assets = {Path(a['path']).name: a for a in json.loads((ROOT / 'tasks' / task_id / 'assets.json').read_text()) if Path(a['path']).suffix in {'.png', '.mp4'}}
    overrides = asset_overrides or {}
    if overrides:
        task = json.loads((ROOT / 'tasks' / task_id / 'task.json').read_text())
        declarations = task.get('derived_assets', {})
        allowed = set(declarations) if isinstance(declarations, dict) else {x['export'] for x in declarations}
        allowed = {PurePosixPath(x).name for x in allowed}
        if task_id != 'H7' or set(overrides) - allowed or any((name not in assets or not name.endswith('.png') or (not isinstance(value, str)) or (len(value) != 64) or any((c not in '0123456789abcdef' for c in value)) for name, value in overrides.items())):
            raise ValueError('Only declared H7 GUI-derived PNG outputs may override their initial hash')
    errors, items = ([], [])
    if root.get('root') not in {None, '', str(project_dir), str(project_dir) + '/'}:
        errors.append('unexpected_project_root')
    for node in root.iter():
        for p in node.findall('property'):
            if p.get('name') != 'resource':
                continue
            value = p.text or ''
            service = props(node).get('mlt_service', '')
            if service == 'color' and value in {'0', '#000000', '#000000ff'}:
                continue
            if task_id == 'M4' and service == 'timewarp':
                speed, separator, media = value.partition(':')
                try:
                    numeric = float(speed)
                except ValueError:
                    numeric = float('nan')
                settings = props(node)
                if not separator or not math.isfinite(numeric) or (not 0 < numeric <= 16) or (settings.get('warp_resource') != media):
                    errors.append('invalid_fixed_timewarp_resource:' + value)
                    continue
                try:
                    same_speed = float(settings.get('warp_speed', 'nan')) == numeric
                except ValueError:
                    same_speed = False
                if not same_speed:
                    errors.append('timewarp_speed_binding_mismatch')
                    continue
                value = media
                service = 'avformat'
            name = PurePosixPath(value).name
            asset = assets.get(name)
            allowed = {name, './' + name, str(project_dir / name)}
            if asset is None or value not in allowed or service not in {'avformat', 'avformat-novalidate', 'qimage', 'pixbuf'}:
                errors.append('unapproved_resource:' + value)
                continue
            items.append({'node': node.get('id'), 'resource': value, 'name': name, 'destination': asset['destination'], 'expected_sha256': overrides.get(name, asset['sha256']), **({'derived_from_verified_xcf': True} if name in overrides else {})})
    return (root, items, errors)

def render_xml(root, temporary):
    top = next((n for n in reversed(list(root)) if n.tag == 'tractor' and props(n).get('shotcut') == '1'))
    root.set('producer', top.get('id'))
    root.set('root', temporary)
    for node in root.iter():
        for p in node.findall('property'):
            if p.get('name') == 'resource' and props(node).get('mlt_service') != 'color':
                if props(node).get('mlt_service') == 'timewarp':
                    speed, separator, media = (p.text or '').partition(':')
                    if not separator:
                        raise ValueError('Invalid timewarp resource in readback')
                    relocated = temporary + '/assets/' + PurePosixPath(media).name
                    p.text = speed + ':' + relocated
                    warp = node.find("property[@name='warp_resource']")
                    if warp is None:
                        raise ValueError('Missing timewarp fixed media binding')
                    warp.text = relocated
                else:
                    p.text = temporary + '/assets/' + PurePosixPath(p.text or '').name
    return ET.tostring(root, encoding='utf-8', xml_declaration=True)

async def readback(task_id, interface, project, export, outputs, asset_reader=None, asset_overrides=None):
    outputs = Path(outputs)
    data = (outputs / Path(project).name).read_bytes()
    report = {'schema_version': READBACK_VERSION, 'phase': 'read_only_acceptance', 'project_sha256': sha256(data), 'export_sha256': sha256((outputs / Path(export).name).read_bytes()), 'references_valid': False, 'assets': [], 'errors': [], 'render_completed': False}
    try:
        root, refs, errors = references(task_id, data, asset_overrides=asset_overrides)
    except ET.ParseError:
        report['errors'] = ['invalid_project_xml']
        (outputs / REPORT_NAME).write_text(json.dumps(report, indent=2) + '\n')
        return
    report['errors'] = errors
    assets = {}
    for ref in refs:
        if ref['name'] in assets:
            continue
        try:
            payload = await asset_reader(ref) if asset_reader else await interface.read_bytes(ref['destination'])
        except Exception:
            report['errors'].append('unreadable_asset:' + ref['name'])
            continue
        actual = sha256(payload)
        report['assets'].append({'name': ref['name'], 'sha256': actual, 'expected_sha256': ref['expected_sha256'], 'bytes': len(payload)})
        if actual != ref['expected_sha256']:
            report['errors'].append('asset_hash_mismatch:' + ref['name'])
        assets[ref['name']] = payload
    report['references_valid'] = not report['errors'] and bool(refs)
    if not any((n.tag == 'tractor' and props(n).get('shotcut') == '1' and n.get('id') for n in root)):
        report['errors'].append('missing_timeline_tractor')
        report['references_valid'] = False
    if not report['references_valid']:
        (outputs / REPORT_NAME).write_text(json.dumps(report, indent=2) + '\n')
        return
    temporary = '/tmp/visual-project-readback-' + uuid.uuid4().hex
    result = await interface.run_command('mkdir -m 700 -p ' + temporary + '/assets', timeout=20)
    if result.returncode:
        raise RuntimeError('Could not create read-only render workspace')
    try:
        for name, payload in assets.items():
            await interface.write_bytes(temporary + '/assets/' + name, payload)
        await interface.write_bytes(temporary + '/saved-copy.mlt', render_xml(root, temporary))
        command = shlex.join(['env', 'QT_QPA_PLATFORM=offscreen', 'OMP_NUM_THREADS=1', 'melt', '-silent', temporary + '/saved-copy.mlt', '-consumer', 'avformat:' + temporary + '/' + RENDER_NAME, 'f=matroska', 'vcodec=libx264', 'crf=10', 'preset=fast', 'pix_fmt=yuv420p', 'an=1', 'real_time=-2', 'threads=2'])
        result = await interface.run_command(command, timeout=180)
        report['render_returncode'] = result.returncode
        if result.returncode:
            report['errors'].append('project_render_failed')
        else:
            rendered = await interface.read_bytes(temporary + '/' + RENDER_NAME)
            (outputs / RENDER_NAME).write_bytes(rendered)
            report['render_sha256'] = sha256(rendered)
            report['render_completed'] = True
        report['renderer'] = 'fixed-image MLT melt; libx264/crf10/yuv420p; no timeline trimming or frame substitution'
    finally:
        await interface.run_command('rm -rf ' + temporary, timeout=20)
        (outputs / REPORT_NAME).write_text(json.dumps(report, indent=2) + '\n')
