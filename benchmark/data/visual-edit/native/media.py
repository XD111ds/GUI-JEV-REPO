import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from .paths import FFMPEG


def frames(value):
    if ':' not in value:
        return int(value)
    h, m, s = value.split(':')
    return round((int(h) * 3600 + int(m) * 60 + float(s)) * 30)


def properties(node):
    return {p.get('name'): p.text or '' for p in node.findall('property')}


def timeline(path):
    root = ET.parse(path).getroot()
    nodes = {n.get('id'): n for n in root if n.get('id')}
    top = next((n for n in reversed(list(root)) if n.tag == 'tractor' and properties(n).get('shotcut') == '1'))
    profile = root.find('profile')

    def resource(identifier):
        n = nodes[identifier]
        if n.tag == 'tractor':
            return 'crossfade'
        return Path(properties(n).get('resource', '')).name
    tracks = []
    for track in top.findall('track'):
        node = nodes[track.get('producer')]
        if node.tag != 'playlist' or properties(node).get('shotcut:video') != '1':
            continue
        offset = 0
        entries = []
        disabled = track.get('hide') in {'video', 'both'}
        for e in node:
            if e.tag == 'blank':
                offset += frames(e.get('length'))
            elif e.tag == 'entry':
                start = frames(e.get('in', '0'))
                out = frames(e.get('out'))
                entries.append({'resource': resource(e.get('producer')), 'in': start, 'out': out, 'start': offset, 'end': offset + out - start + 1, 'node': e.get('producer')})
                offset += out - start + 1
        tracks.append({'name': properties(node).get('shotcut:name'), 'entries': entries, 'frames': offset, 'disabled': disabled})
    return (root, nodes, tracks, profile)


def video(path):
    probe = subprocess.run([str(FFMPEG), '-hide_banner', '-i', str(path)], capture_output=True, text=True)
    line = next((x for x in probe.stderr.splitlines() if 'Video:' in x), '')
    size = re.search('\\b(\\d{3,5})x(\\d{3,5})\\b', line)
    rate = re.search('(\\d+(?:\\.\\d+)?) fps', line)
    if not size or not rate:
        raise ValueError('Unusable video stream')
    result = subprocess.run([str(FFMPEG), '-v', 'error', '-nostdin', '-i', str(path), '-map', '0:v:0', '-vf', 'scale=320:180', '-fps_mode', 'passthrough', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-threads', '1', '-'], capture_output=True)
    if result.returncode:
        raise ValueError('Undecodable export')
    data = np.frombuffer(result.stdout, dtype=np.uint8)
    if len(data) % (320 * 180 * 3):
        raise ValueError('Incomplete video frame')
    return ([int(x) for x in size.groups()], float(rate.group(1)), data.reshape(-1, 180, 320, 3))


def verdict(checks, details):
    return {'reward': float(bool(checks) and all(checks.values())), 'checks': checks, 'details': details, 'evaluator_version': 'plugin-1.0.0'}
