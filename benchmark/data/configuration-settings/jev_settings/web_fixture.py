from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

class Handler(BaseHTTPRequestHandler):

    def do_GET(self):
        data = b'<!doctype html><title>Existing workstation session</title><h1>Existing workstation session</h1><p>Synthetic local fixture. No real account.</p>'
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Set-Cookie', 'jev_session=synthetic-existing-session; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax')
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format, *args):
        pass
if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1', 18733), Handler).serve_forever()
