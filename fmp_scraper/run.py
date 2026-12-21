import json
import os
import signal
import subprocess
import time
from pathlib import Path
from urllib.parse import urlparse

DATA = Path('/data')
options = json.loads((DATA / 'options.json').read_text())
url = options['url']
if urlparse(url).scheme != 'https' or not urlparse(url).hostname:
    raise SystemExit('Configura una URL HTTPS oficial de FMP antes de iniciar.')
profile = DATA / 'profile'
profile.mkdir(exist_ok=True)
os.chown(profile, 1000, 1000)
while True:
    print('Iniciando diagnóstico de navegación')
    result = subprocess.run(['runuser', '-u', 'scraper', '--', 'xvfb-run', '-a',
        'python3', '-u', '/app/probe.py', url, str(profile)], timeout=120)
    if result.returncode:
        raise SystemExit('Diagnóstico fallido. Revisar acceso antes de reintentar.')
    time.sleep(options['interval_minutes'] * 60)
