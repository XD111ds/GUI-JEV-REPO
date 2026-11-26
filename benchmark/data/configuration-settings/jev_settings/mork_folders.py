import re
from pathlib import Path
OFFLINE = 134217728
FOLDER_SCOPE = 'ns:msg:db:row:scope:dbfolderinfo:all'

def decode(value):
    value = re.sub('\\\\\\r?\\n', '', value)
    value = re.sub('\\$([0-9A-Fa-f]{2})', lambda m: chr(int(m[1], 16)), value)
    return re.sub('\\\\(.)', '\\1', value)

def folder_info(text):
    text = re.sub('(?m)^\\s*//[^\\n]*', '', text)
    text = re.sub('@\\$\\$[{}][0-9A-Fa-f]+[{}]@', '', text)
    columns, atoms, tables, result = ({}, {}, [], {})
    cursor = 0
    while cursor < len(text):
        char = text[cursor]
        if char == '<':
            start = cursor
            depth = 1
            cursor += 1
            while cursor < len(text) and depth:
                if text[cursor] == '\\':
                    cursor += 2
                    continue
                if text[cursor] == '<':
                    depth += 1
                if text[cursor] == '>':
                    depth -= 1
                cursor += 1
            if depth:
                raise ValueError('Incomplete Mork dictionary')
            block = text[start:cursor]
            destination = columns if re.match('<\\s*<\\(a=c\\)>', block) else atoms
            for match in re.finditer('\\(([0-9A-Fa-f]+)=((?:\\\\.|[^)])*)\\)', block):
                destination[match[1].upper()] = decode(match[2])
            continue
        if char == '{':
            match = re.match('\\{(-?)([0-9A-Fa-f]+):\\^([0-9A-Fa-f]+)', text[cursor:])
            scope = columns.get(match[3].upper()) if match else tables[-1] if tables else None
            tables.append(scope)
            if match and match[1] and (scope == FOLDER_SCOPE):
                result.clear()
        elif char == '}':
            if not tables:
                raise ValueError('Unbalanced Mork table')
            tables.pop()
        elif char == '[':
            end = re.search('(?<!\\\\)\\]', text[cursor:])
            if not end:
                raise ValueError('Incomplete Mork row')
            block = text[cursor:cursor + end.end()]
            row = re.match('\\[(-?)([0-9A-Fa-f]+)(?::\\^([0-9A-Fa-f]+))?', block)
            if not row:
                raise ValueError('Unsupported Mork row header')
            scope = columns.get(row[3].upper()) if row[3] else tables[-1] if tables else None
            if scope == FOLDER_SCOPE:
                if int(row[2], 16) != 1:
                    raise ValueError('Unexpected folder-info row ID')
                if row[1]:
                    result.clear()
                cells = block[row.end():-1]
                pattern = '\\(\\^([0-9A-Fa-f]+)(\\^|=)((?:\\\\.|[^)])*)\\)'
                if re.sub(pattern, '', cells).strip():
                    raise ValueError('Unsupported folder cell syntax')
                for cell in re.finditer(pattern, cells):
                    name = columns.get(cell[1].upper())
                    if not name:
                        raise ValueError('Unknown folder-info column')
                    if cell[2] == '^':
                        if cell[3].upper() not in atoms:
                            raise ValueError('Unknown folder value atom')
                        value = atoms[cell[3].upper()]
                    else:
                        value = decode(cell[3])
                    result[name] = value
            cursor += end.end()
            continue
        cursor += 1
    if tables:
        raise ValueError('Incomplete Mork table')
    if not result:
        raise ValueError('No native dbfolderinfo row')
    return (result, columns)

def folder_flags(path):
    info, _ = folder_info(Path(path).read_text())
    if 'flags' not in info:
        raise ValueError('Native folder flags missing: ' + str(path))
    return int(info['flags'], 16)

def set_offline_before_launch(path, enabled):
    path = Path(path)
    text = path.read_text()
    info, columns = folder_info(text)
    before = int(info['flags'], 16)
    after = before | OFFLINE if enabled else before & ~OFFLINE
    scope = next((k for k, v in columns.items() if v == FOLDER_SCOPE))
    column = next((k for k, v in columns.items() if v == 'flags'))
    transactions = [int(x, 16) for x in re.findall('@\\$\\$\\{([0-9A-Fa-f]+)\\{@', text)]
    serial = format(max(transactions, default=0) + 1, 'X')
    text += '\n@$${' + serial + '{@\n[1:^' + scope + '(^' + column + '=' + format(after, 'x') + ')]\n@$$}' + serial + '}@\n'
    path.write_text(text)
    if folder_flags(path) != after:
        raise ValueError('Initial Mork flag write failed')

def msf_path(profile, account, folder):
    parts = folder.split('/')
    if any((x in {'', '.', '..'} for x in parts)):
        raise ValueError('Invalid fixture folder')
    parts[0] = 'INBOX' if parts[0].lower() == 'inbox' else parts[0]
    return Path(profile) / 'ImapMail' / account / Path(*[x + '.sbd' for x in parts[:-1]]) / (parts[-1] + '.msf')
