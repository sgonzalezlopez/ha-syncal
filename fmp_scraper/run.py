import json, os, pwd, subprocess, time, threading
from pathlib import Path
from urllib.parse import urlparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DATA = Path('/data')
options = json.loads((DATA/'options.json').read_text())
url = options['url']
if urlparse(url).scheme != 'https' or urlparse(url).hostname not in ('fmp.es','www.fmp.es','hockeypatines.fmp.es','www.hockeypatines.fmp.es'):
    raise SystemExit('Configura una URL HTTPS oficial FMP.')
user = pwd.getpwnam('scraper')
for folder in ('profile','diagnostics'):
    p = DATA/folder
    p.mkdir(exist_ok=True)
    os.chown(p,user.pw_uid,user.pw_gid)
out = DATA/'diagnostics'
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.client_address[0] != '172.30.32.2':
            self.send_error(403)
            return
        path = urlparse(self.path).path
        if path in ('','/'):
            data = b'<meta charset="utf-8"><h1>FMP Scraper</h1><p>Diagnostico local, sin sincronizacion.</p><p><a href="report.json">Informe JSON</a> | <a href="page.html">HTML como texto</a></p><img src="screen.png" style="max-width:100%"><p>Recarga para ver el ultimo resultado.</p>'
            mime = 'text/html; charset=utf-8'
        elif path in ('/report.json','/page.html','/screen.png'):
            file = out/path[1:]
            if not file.is_file():
                self.send_error(404)
                return
            data = file.read_bytes()
            mime = {'/report.json':'application/json','/page.html':'text/plain; charset=utf-8','/screen.png':'image/png'}[path]
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type',mime)
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)
server = ThreadingHTTPServer(('0.0.0.0',8099),Handler)
threading.Thread(target=server.serve_forever,daemon=True).start()
while True:
    print('Iniciando diagnóstico de navegación')
    try:
        result = subprocess.run(['runuser','-u','scraper','--','xvfb-run','-a','python3','-u','/app/probe.py',url,str(DATA/'profile')],timeout=180)
        if result.returncode:
            print('Diagnóstico fallido; interfaz disponible, sin reintentos automáticos.')
            break
    except subprocess.TimeoutExpired:
        print('Tiempo de diagnóstico agotado; sin reintentos automáticos.')
        break
    time.sleep(options['interval_minutes']*60)
threading.Event().wait()
