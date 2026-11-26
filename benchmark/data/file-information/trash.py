from pathlib import Path
QUERY = "import json\nfrom gi.repository import Gio\nroot = Gio.File.new_for_uri('trash:///')\nchildren = root.enumerate_children('standard::name,standard::display-name,trash::*', Gio.FileQueryInfoFlags.NONE, None)\nitems = []\nfor info in children:\n    items.append({key:info.get_attribute_as_string(key) for key in info.list_attributes(None)})\nchildren.close(None)\nprint(json.dumps(items))\n"
REFRESH = "import json,os,signal,time\nfrom pathlib import Path\nuid=os.geteuid()\nif uid == 0:\n    raise RuntimeError('Trash cache refresh must run as the owned desktop user')\nstopped=[]\nfor proc in Path('/proc').iterdir():\n    if not proc.name.isdigit(): continue\n    try:\n        if proc.stat().st_uid != uid or (proc/'comm').read_text().strip() != 'gvfsd-trash': continue\n        pid=int(proc.name)\n        handle=os.pidfd_open(pid)\n        try:\n            if proc.stat().st_uid == uid and (proc/'comm').read_text().strip() == 'gvfsd-trash':\n                signal.pidfd_send_signal(handle,signal.SIGTERM)\n                stopped.append(pid)\n        finally:\n            os.close(handle)\n    except (FileNotFoundError,ProcessLookupError): pass\ndeadline=time.monotonic()+5\nwhile any(Path('/proc',str(pid)).exists() for pid in stopped):\n    if time.monotonic()>=deadline: raise RuntimeError('Owned Trash backend did not exit')\n    time.sleep(.1)\nprint(json.dumps({'uid':uid,'stopped_trash_pids':stopped}))\n"

def mismatch(initial, items):
    by_name = {row.get('standard::name'): row for row in items}
    errors = []
    for key, seeded in initial.get('seeded_trash', {}).items():
        actual = by_name.get(seeded['stored_name'], {})
        expected = {'trash::orig-path': seeded['original_path'], 'standard::display-name': Path(seeded['original_path']).name}
        for field, value in expected.items():
            if actual.get(field) != value:
                errors.append({'key': key, 'field': field, 'expected': value, 'actual': actual.get(field)})
        if not actual.get('trash::deletion-date'):
            errors.append({'key': key, 'field': 'trash::deletion-date', 'actual': None})
    return errors
