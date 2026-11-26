import json
import re
import socketserver
import threading
import time
from pathlib import Path
from app_mappings import ACCOUNTS, FOLDERS
ROOT = Path.home() / '.config/jev-mail-fixture'
SPECIAL = {'INBOX': '\\Inbox', 'Sent': '\\Sent', 'Drafts': '\\Drafts', 'Archives': '\\Archive', 'Trash': '\\Trash'}
LOCK = threading.RLock()

def initial_state():
    result = {}
    for account in ACCOUNTS:
        headers = 'Message-ID: <' + account.lower() + '-record@lab.test>\r\nFrom: Fixture <fixture@lab.test>\r\nTo: ' + account + ' <' + account.lower() + '@lab.test>\r\nSubject: Existing ' + account + ' record\r\nDate: Sat, 31 Oct 2026 12:00:00 +0000\r\nMIME-Version: 1.0\r\nContent-Type: text/plain; charset=UTF-8\r\n'
        result[account] = {folder: [{'uid': 1, 'flags': ['\\Seen'], 'headers': headers, 'body': 'Preserve this existing message and its folder.\r\n'}] if folder == 'INBOX' else [] for folder in FOLDERS}
    return result

def save(state):
    with LOCK:
        temporary = ROOT / 'state.tmp'
        temporary.write_text(json.dumps(state, ensure_ascii=False))
        temporary.replace(ROOT / 'state.json')

class Handler(socketserver.StreamRequestHandler):

    def send(self, value):
        self.wfile.write(value if isinstance(value, bytes) else value.encode())
        self.wfile.flush()

    def handle(self):
        account = self.server.account
        folders = self.server.state[account]
        selected = 'INBOX'
        self.send('* PREAUTH [CAPABILITY IMAP4rev1 SPECIAL-USE] Local fixture ready\r\n')
        while True:
            raw = self.rfile.readline(65536)
            if not raw:
                return
            line = raw.decode(errors='replace').rstrip('\r\n')
            with LOCK:
                with (ROOT / 'protocol.jsonl').open('a') as stream:
                    stream.write(json.dumps({'account': account, 'at': time.time(), 'request': line}) + '\n')
            parts = line.split(' ', 2)
            if len(parts) < 2:
                return
            tag, command = parts[:2]
            args = parts[2] if len(parts) > 2 else ''
            command = command.upper()
            if command == 'UID':
                command, args = args.split(' ', 1)
                command = command.upper()
            atoms = re.findall('"(?:\\\\.|[^"\\\\])*"|[^ ]+', args)
            atoms = [a[1:-1] if a.startswith('"') and a.endswith('"') else a for a in atoms]
            with LOCK:
                if command == 'CAPABILITY':
                    self.send('* CAPABILITY IMAP4rev1 SPECIAL-USE\r\n')
                elif command in {'NOOP', 'CHECK', 'LOGIN', 'ENABLE', 'CLOSE', 'UNSELECT'}:
                    pass
                elif command in {'LIST', 'LSUB'}:
                    pattern = atoms[1] if len(atoms) > 1 else '*'
                    if pattern == '':
                        self.send('* LIST (\\Noselect) "/" ""\r\n')
                    else:
                        expression = '^' + re.escape(pattern).replace('\\*', '.*').replace('%', '[^/]*') + '$'
                        for folder in folders:
                            if re.match(expression, folder, re.I):
                                children = any((k.startswith(folder + '/') for k in folders))
                                flags = ('\\HasChildren' if children else '\\HasNoChildren') + ' ' + SPECIAL.get(folder, '')
                                self.send('* ' + command + ' (' + flags.strip() + ') "/" "' + folder + '"\r\n')
                elif command in {'SELECT', 'EXAMINE'}:
                    selected = atoms[0]
                    if selected.upper() == 'INBOX':
                        selected = 'INBOX'
                    if selected not in folders:
                        self.send(tag + ' NO Unknown folder\r\n')
                        continue
                    self.send('* FLAGS (\\Seen \\Answered \\Flagged \\Deleted \\Draft)\r\n* ' + str(len(folders[selected])) + ' EXISTS\r\n* 0 RECENT\r\n* OK [UIDVALIDITY 1] Stable fixture\r\n* OK [UIDNEXT ' + str(len(folders[selected]) + 1) + '] Next UID\r\n* OK [PERMANENTFLAGS (\\Seen \\Answered \\Flagged \\Deleted \\Draft)] Flags\r\n')
                elif command == 'STATUS':
                    name = atoms[0]
                    name = 'INBOX' if name.upper() == 'INBOX' else name
                    n = len(folders.get(name, []))
                    self.send('* STATUS "' + name + '" (MESSAGES ' + str(n) + ' RECENT 0 UIDNEXT ' + str(n + 1) + ' UIDVALIDITY 1 UNSEEN 0)\r\n')
                elif command == 'FETCH':
                    section = re.search('BODY(?:\\.PEEK)?\\[([^]]*)\\]', args, re.I)
                    for index, message in enumerate(folders[selected], 1):
                        full = (message['headers'] + '\r\n' + message['body']).encode()
                        attributes = ['UID ' + str(message['uid'])]
                        if re.search('\\bFLAGS\\b', args, re.I):
                            attributes.append('FLAGS (' + ' '.join(message['flags']) + ')')
                        if re.search('\\bRFC822.SIZE\\b', args, re.I):
                            attributes.append('RFC822.SIZE ' + str(len(full)))
                        if re.search('\\bINTERNALDATE\\b', args, re.I):
                            attributes.append('INTERNALDATE "31-Oct-2026 12:00:00 +0000"')
                        pre = '* ' + str(index) + ' FETCH (' + ' '.join(attributes)
                        if section:
                            body = message['headers'].encode() + b'\r\n' if section[1].upper().startswith('HEADER') else message['body'].encode() if section[1].upper() == 'TEXT' else full
                            self.send(pre + ' BODY[' + section[1] + '] {' + str(len(body)) + '}\r\n')
                            self.send(body + b')\r\n')
                        else:
                            self.send(pre + ')\r\n')
                elif command == 'STORE':
                    flags = re.findall('\\\\[A-Za-z]+', args)
                    for message in folders[selected]:
                        current = set(message['flags'])
                        if '+FLAGS' in args.upper():
                            current.update(flags)
                        elif '-FLAGS' in args.upper():
                            current.difference_update(flags)
                        else:
                            current = set(flags)
                        message['flags'] = sorted(current)
                    save(self.server.state)
                elif command == 'EXPUNGE':
                    kept = []
                    for index, message in enumerate(folders[selected], 1):
                        if '\\Deleted' in message['flags']:
                            self.send('* ' + str(index) + ' EXPUNGE\r\n')
                        else:
                            kept.append(message)
                    folders[selected] = kept
                    save(self.server.state)
                elif command in {'SUBSCRIBE', 'UNSUBSCRIBE'}:
                    pass
                elif command == 'SEARCH':
                    self.send('* SEARCH' + (' ' + ' '.join((str(m['uid']) for m in folders[selected])) if folders[selected] else '') + '\r\n')
                elif command == 'NAMESPACE':
                    self.send('* NAMESPACE (("" "/")) NIL NIL\r\n')
                elif command == 'LOGOUT':
                    self.send('* BYE Local fixture closing\r\n' + tag + ' OK Logout\r\n')
                    return
                else:
                    self.send(tag + ' BAD Unsupported fixture command\r\n')
                    continue
            self.send(tag + ' OK ' + command + ' completed\r\n')

class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    state = initial_state()
    save(state)
    servers = []
    for index, account in enumerate(ACCOUNTS, 1):
        server = Server(('127.0.0.1', 11430 + index), Handler)
        server.account = account
        server.state = state
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
    (ROOT / 'ready').write_text('loopback-only\n')
    threading.Event().wait()
if __name__ == '__main__':
    main()
