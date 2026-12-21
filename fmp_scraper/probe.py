"""One normal browser visit, extracting only public, rendered calendar rows."""
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROUND = re.compile(r'(?:ROUND|JORNADA)\s+(\d+)', re.I)
DATE = re.compile(r'\d{2}/\d{2}/\d{4}')
SCORE = re.compile(r'(\d+)\s*:\s*(\d+)')
NOTICE = re.compile(r'(?:SUSPENDID[OA]|APLAZAD[OA]|CANCELAD[OA]|ANULAD[OA]|POSPUEST[OA]|POSTPONED|SUSPENDED|CANCELLED)(?:\s+.+)?', re.I)
BLOCK = ('captcha', 'access denied', 'verify you are human', 'just a moment',
         '403 forbidden', 'verifica que eres humano')

def normalize(value):
    return ' '.join(value.split())

def save_json(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(path)

def parse_calendar(tables, body, league_id, notices=None):
    """Validate visible table rows against the full rendered text; never guess missing values."""
    lines = [normalize(line) for line in body.splitlines() if line.strip()]
    matches, groups = [], []
    extracted_notices = []
    cursor = 0
    for table in tables:
        rows = [[normalize(c) for c in row] for row in table]
        if not any(len(r) == 1 and ROUND.fullmatch(r[0]) for r in rows):
            continue
        if not rows or len(rows[0]) != 1 or not ROUND.fullmatch(rows[0][0]):
            raise ValueError('Tabla de calendario sin jornada inicial')
        visible = []
        pending = []
        group_notices = []
        round_no = 0
        rounds = []
        for row in rows:
            if len(row) == 1 and (m := ROUND.fullmatch(row[0])):
                round_no = int(m[1])
                rounds.append(round_no)
                visible.append(row[0])
                continue
            if len(row) == 1 and round_no and NOTICE.fullmatch(row[0]):
                visible.append(row[0])
                # Keep the official notice independently, with its source position.
                # Do not infer the affected fixture from adjacency alone.
                group_notices.append({'league_id': league_id, 'round': round_no,
                                      'text': row[0],
                                      'after_match_in_group': len(pending)})
                continue
            if len(row) != 12 or not round_no or not DATE.fullmatch(row[0]) or not row[4] or not row[6]:
                raise ValueError(f'Fila de calendario desconocida: {row!r}')
            if row[1]:
                datetime.strptime(row[1], '%H:%M')
            date = None if row[0] == '00/00/0000' else datetime.strptime(row[0], '%d/%m/%Y').date().isoformat()
            score = SCORE.fullmatch(row[8]) if row[8] else None
            if row[8] and not score:
                raise ValueError(f'Marcador desconocido: {row[8]!r}')
            visible.extend([normalize(' '.join(row[:2])), row[4],
                            normalize(' '.join([row[6],row[8]]))])
            pending.append({'league_id': league_id, 'round': round_no,
                            'home': row[4], 'away': row[6], 'date': date,
                            'time': (row[1] or None) if date else None,
                            'home_score': int(score[1]) if score else None,
                            'away_score': int(score[2]) if score else None,
                            'idp': '', 'bye': any(t.upper().startswith('DESCANSO') for t in (row[4],row[6]))})
        if not pending or rounds != list(range(1, len(rounds)+1)):
            raise ValueError('Jornadas no consecutivas o calendario vacío')
        # Locate the exact visible sequence; the immediately preceding line is the group title.
        locations = [i for i in range(max(cursor, 1), len(lines)-len(visible)+1)
                     if lines[i:i+len(visible)] == visible]
        if not locations:
            raise ValueError('La tabla no coincide con el texto visible del calendario')
        idx = locations[0]
        group = lines[idx-1]
        if ROUND.fullmatch(group) or DATE.match(group) or group in groups:
            raise ValueError(f'Grupo desconocido o repetido: {group!r}')
        groups.append(group)
        cursor = idx+len(visible)
        for notice in group_notices:
            notice['group'] = group
            extracted_notices.append(notice)
        for match in pending:
            match['group'] = group
            matches.append(match)
    if not groups:
        raise ValueError('No se encontraron tablas de calendario')
    # Detect any other visible round heading not included in the exported tables.
    if sum(bool(ROUND.fullmatch(line)) for line in lines) != sum(
            bool(len(r)==1 and ROUND.fullmatch(normalize(r[0]))) for t in tables for r in t):
        raise ValueError('Hay jornadas visibles no recogidas por las tablas')
    identities = [(m['group'], m['round'], m['home'], m['away']) for m in matches]
    if len(identities) != len(set(identities)):
        raise ValueError('Partidos duplicados dentro de un grupo/jornada')
    if notices is not None:
        notices.extend(extracted_notices)
    return matches

def browse(url, profile, out):
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait

    started = time.monotonic()
    report = {'status':'error','url':url,'matches':[]}
    driver = None
    def trace(message):
        print(f'[FMP] {message}', flush=True)
    def check():
        body = driver.find_element(By.TAG_NAME,'body').text
        if any(s in body.lower() for s in BLOCK):
            raise RuntimeError('Posible bloqueo de acceso; detenido sin reintentar')
        return body
    def snapshot():
        body = check()
        # Read only visible HTML table content from the ordinary rendered page.
        snap = driver.execute_script("""
            return {text:document.body.innerText, tables:Array.from(document.querySelectorAll('table'))
              .filter(t=>t.getClientRects().length && getComputedStyle(t).visibility!=='hidden')
              .map(t=>Array.from(t.rows).filter(r=>r.getClientRects().length)
              .map(r=>Array.from(r.cells).map(c=>c.getClientRects().length ? c.innerText.trim() : '')))}
        """)
        snap["text"] = body
        return snap
    try:
        league_id = parse_qs(urlparse(url).query)['liga'][0]
        options = webdriver.ChromeOptions()
        options.binary_location = '/usr/bin/chromium'
        options.add_argument('--user-data-dir='+str(profile))
        options.add_argument('--lang=es-ES')
        options.add_argument('--window-size=1280,900')
        trace(f'Liga {league_id}: iniciando Chromium')
        driver = webdriver.Chrome(service=Service('/usr/bin/chromedriver'),options=options)
        driver.set_page_load_timeout(60)
        trace(f'Liga {league_id}: abriendo página oficial')
        driver.get(url)
        WebDriverWait(driver,20).until(lambda d:d.find_element(By.TAG_NAME,'body').is_displayed())
        def calendar_tab(d):
            check()
            return next((e for e in d.find_elements(By.XPATH,
                "//*[normalize-space(text())='FIXTURES AND RESULTS' or normalize-space(text())='Calendario y resultados']")
                if e.is_displayed()), False)
        tab = WebDriverWait(driver,30).until(calendar_tab)
        if 'sidgad-activo' not in (tab.get_attribute('class') or ''):
            trace(f'Liga {league_id}: entrando en calendario y resultados')
            tab.click()
        trace(f'Liga {league_id}: esperando tablas visibles y estables')
        previous = None
        stable = 0
        deadline = time.monotonic()+40
        while time.monotonic()<deadline:
            snap = snapshot()
            has_rounds = any(len(r)==1 and ROUND.fullmatch(normalize(r[0])) for t in snap['tables'] for r in t)
            if has_rounds and snap==previous:
                stable += 1
                if stable>=3:
                    break
            else:
                stable=0
            previous=snap
            time.sleep(1)
        else:
            raise RuntimeError('Calendario no disponible o inestable')
        trace(f'Liga {league_id}: validando jornadas y partidos')
        report['calendar_url']=driver.current_url
        report['raw']=snap
        if parse_qs(urlparse(driver.current_url).query).get('liga') != [league_id]:
            raise RuntimeError('La página final no corresponde a la liga solicitada')
        notices=[]
        matches=parse_calendar(snap['tables'],snap['text'],league_id,notices)
        report.update(status='complete', matches=matches, notices=notices)
        for notice in notices:
            trace('AVISO '+json.dumps(notice,ensure_ascii=False))
        trace(f'Liga {league_id}: {len(matches)} filas, {sum(m["bye"] for m in matches)} descansos, '
              f'{len({m["group"] for m in matches})} grupos')
    except Exception as exc:
        report['error']=str(exc)[:1500]
        trace(f'Error: {report["error"]}')
    finally:
        if driver is not None:
            try:
                driver.quit()
                trace('Chromium cerrado')
            except Exception as exc:
                report['cleanup_error']=str(exc)[:500]
                report['status']='error'
        report['seconds']=round(time.monotonic()-started,2)
        save_json(out,report)
        trace(f'Liga finalizada: {report["status"]}; {report["seconds"]} s')
    return 0 if report['status']=='complete' else 1

if __name__=='__main__':
    sys.exit(browse(sys.argv[1],Path(sys.argv[2]),Path(sys.argv[3])))
