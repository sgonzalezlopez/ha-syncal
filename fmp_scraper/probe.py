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

def parse_calendar(tables, body, league_id, notices=None, team_labels=(), row_meta=None):
    """Validate visible table rows against the full rendered text; never guess missing values."""
    lines = [normalize(line) for line in body.splitlines() if line.strip()]
    matches, groups = [], []
    extracted_notices = []
    cursor = 0
    team_labels = {normalize(x) for x in team_labels}
    for table_index,table in enumerate(tables):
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
        for row_index,row in enumerate(rows):
            if len(row) == 1 and (m := ROUND.fullmatch(row[0])):
                round_no = int(m[1])
                rounds.append(round_no)
                visible.append(row[0])
                continue
            if len(row) == 1 and round_no and NOTICE.fullmatch(row[0]):
                visible.append(row[0])
                # Keep the official notice independently, with its source position.
                # Do not infer the affected fixture from adjacency alone.
                notice={'league_id': league_id, 'round': round_no,'text': row[0],
                        'after_match_in_group': len(pending)}
                if row_meta is not None:
                    metadata=row_meta[table_index][row_index]
                    ids={str(i) for i in metadata.get('ids',[]) if i and str(i).isdigit()}
                    if len(ids)==1:
                        notice['official_match_id']=ids.pop()
                group_notices.append(notice)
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
        # A team selector immediately before the first round is not a phase.
        if group in team_labels:
            group = ""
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
    if len(groups)>1 and "" in groups:
        raise ValueError("Fase no verificable en calendario con varias tablas")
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

def attach_ids(matches, snap):
    members={}
    reverse={}
    for t in snap.get('teams',[]):
        name=normalize(t.get('name') or '')
        tid=t.get('id') or ''
        if not name or not tid.isdigit():
            continue
        if name in members and members[name]!=tid or tid in reverse and reverse[tid]!=name:
            raise ValueError('Catálogo de equipos ambiguo')
        members[name]=tid
        reverse[tid]=name
    seen=set()
    # Row metadata is used only if aligned by the exact published cell contents.
    raw=[r for r in snap.get('row_ids',[]) if len(r['text'])==12]
    for m in matches:
        if m['bye']:
            continue
        m['home_id']=members.get(m['home'],'')
        m['away_id']=members.get(m['away'],'')
        if not m['home_id'] or not m['away_id'] or m['home_id']==m['away_id']:
            raise ValueError('IDs oficiales de equipos ausentes o ambiguos: '+m['home']+' / '+m['away'])
        date=datetime.fromisoformat(m['date']).strftime('%d/%m/%Y') if m['date'] else '00/00/0000'
        r=[x for x in raw if x['text'][0]==date and normalize(x['text'][4])==m['home'] and normalize(x['text'][6])==m['away']]
        if len(r)==1:
            raw_ids={i for i in r[0]['ids'] if i and i.isdigit()}
            if len(raw_ids)==1:
                m['idp']=raw_ids.pop()
                if m['idp'] in seen:
                    raise ValueError('ID de partido duplicado')
                seen.add(m['idp'])

def discover(profile, out, season_id=''):
    """Navigate the public catalogue; no private endpoint calls."""
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait, Select
    driver=None
    report={'status':'error','leagues':[]}
    def trace(message):
        print('[FMP] Catálogo: '+message,flush=True)
    def visible(d, selector):
        body=d.find_element(By.TAG_NAME,'body').text.lower()
        if any(s in body for s in BLOCK):
            raise RuntimeError('Posible bloqueo de acceso; detenido sin reintentar')
        return [e for e in d.find_elements(By.CSS_SELECTOR,selector) if e.is_displayed()]
    try:
        options=webdriver.ChromeOptions()
        options.binary_location='/usr/bin/chromium'
        for a in ('--user-data-dir='+str(profile),'--lang=es-ES','--window-size=1280,900'):
            options.add_argument(a)
        driver=webdriver.Chrome(service=Service('/usr/bin/chromedriver'),options=options)
        driver.set_page_load_timeout(60)
        driver.get('https://www.hockeypatines.fmp.es/')
        wait=WebDriverWait(driver,35)
        selector='#sidgad-season-selector'
        def season_options(d):
            elements=visible(d,selector)
            if not elements:
                return False
            select=Select(elements[0])
            entries=[{'id':o.get_attribute('value'),'label':normalize(o.text)}
                     for o in select.options
                     if (o.get_attribute('value') or '').isdigit()
                     and re.fullmatch(r'20\d{2}/20\d{2}',normalize(o.text))]
            return (select,entries) if entries else False
        trace('Esperando opciones de temporada')
        select,entries=wait.until(season_options)
        # Allow asynchronous population and selection to finish; re-read the DOM.
        time.sleep(2)
        select,entries=wait.until(season_options)
        report['seasons']=entries
        selected=[o.get_attribute('value') for o in select.all_selected_options]
        known={e['id']:e['label'] for e in entries}
        if len(known)!=len(entries):
            raise ValueError('Opciones de temporada duplicadas')
        if season_id:
            if season_id not in known:
                raise ValueError('Temporada solicitada no disponible')
            sid=season_id
        elif len(selected)==1 and selected[0] in known:
            sid=selected[0]
        else:
            # When the page has no selection, explicitly choose the newest published option.
            sid=max(entries,key=lambda e:e['label'])['id']
            trace('Sin temporada seleccionada; eligiendo '+known[sid])
        if selected!=[sid]:
            select.select_by_value(sid)
        def selection_ready(d):
            result=season_options(d)
            if not result:
                return False
            chosen=[o.get_attribute('value') for o in result[0].all_selected_options]
            return chosen==[sid]
        wait.until(selection_ready)
        label=known[sid]
        trace('Temporada '+label+' (ID '+sid+')')
        report['season']={'id':sid,'label':label}
        css='#sidgad-contenedor-ligas .sidgad-liga-card'
        def cards(d):
            return [e for e in visible(d,css) if e.get_attribute('data-season-id')==sid]
        found=wait.until(cards)
        names=[e.find_element(By.CSS_SELECTOR,'.sidgad-liga-titulo').text.strip() for e in found]
        if len(names)!=len(set(names)):
            raise ValueError('Tarjetas de liga ambiguas')
        for index,name in enumerate(names,1):
            trace(f'{index}/{len(names)}: {name}')
            current=wait.until(cards)
            hits=[c for c in current if c.find_element(By.CSS_SELECTOR,'.sidgad-liga-titulo').text.strip()==name]
            if len(hits)!=1:
                raise ValueError('Tarjeta de liga no verificable')
            hits[0].click()
            def liga_loaded(d):
                ids=parse_qs(urlparse(d.current_url).query).get('liga',[])
                return ids[0] if len(ids)==1 and ids[0].isdigit() else False
            lid=wait.until(liga_loaded)
            team_css='.sidgad-team-selector-item'
            buttons=wait.until(lambda d: visible(d,team_css))
            time.sleep(2)
            buttons=visible(driver,team_css)
            teams=[]
            for e in buttons:
                tid=e.get_attribute('data-team-id') or ''
                tn=e.get_attribute('data-team-name') or e.get_attribute('title') or ''
                if tn.upper().startswith('DESCANSO'):
                    continue
                if not tid.isdigit() or not tn.strip():
                    raise ValueError('Equipo sin ID oficial en catálogo')
                teams.append({'id':tid,'name':tn.strip()})
            if not teams or len({t['id'] for t in teams})!=len(teams):
                raise ValueError('Equipos ausentes o repetidos')
            if any(l['id']==lid for l in report['leagues']):
                raise ValueError('Liga repetida')
            report['leagues'].append({'id':lid,'name':name,'season_id':sid,'season_label':label,'teams':teams})
            wait.until(lambda d:next(iter(visible(d,'#sidgad-liga-volver')),False)).click()
            wait.until(cards)
        report['status']='complete'
    except Exception as exc:
        report['error']=str(exc)[:1000]
        trace(report['error'])
    finally:
        if driver:
            driver.quit()
        save_json(out,report)
    return 0 if report['status']=='complete' else 1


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
        snap["row_meta"] = driver.execute_script("""
          return Array.from(document.querySelectorAll('table'))
            .filter(t=>t.getClientRects().length && getComputedStyle(t).visibility!=='hidden')
            .map(t=>Array.from(t.rows).filter(r=>r.getClientRects().length)
              .map(r=>({ids:[r.getAttribute('data-match-id'),
                ...Array.from(r.querySelectorAll('[data-match-id]')).filter(e=>e.getClientRects().length)
                .map(e=>e.getAttribute('data-match-id'))]})))
        """)
        snap["teams"] = driver.execute_script("""
          return Array.from(document.querySelectorAll('.sidgad-team-selector-item'))
          .filter(e=>e.getClientRects().length).map(e=>({id:e.getAttribute('data-team-id'),
            name:e.getAttribute('data-team-name')||e.title, label:e.innerText.trim()}))
        """)
        snap["row_ids"] = driver.execute_script("""
          return Array.from(document.querySelectorAll('tr.sidgad-calendario-partido'))
          .filter(r=>r.getClientRects().length).map(r=>({
            links:Array.from(r.querySelectorAll('a[href*="equipo="]')).map(a=>a.href),
            ids:[r.getAttribute('data-match-id'),...Array.from(r.querySelectorAll('[data-match-id]')).map(e=>e.getAttribute('data-match-id'))],
            text:Array.from(r.cells).map(c=>c.getClientRects().length?c.innerText.trim():'')
          }))
        """)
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
        matches=parse_calendar(snap['tables'],snap['text'],league_id,notices,[t['label'] for t in snap['teams']],snap['row_meta'])
        attach_ids(matches,snap)
        report['teams']=snap['teams']
        season=re.search(r'\b20\d{2}/20\d{2}\b',snap['text'].split('ROUND',1)[0].split('JORNADA',1)[0])
        report['season_label']=season.group(0) if season else ''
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
    sys.exit(discover(Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[4] if len(sys.argv)>4 else '') if sys.argv[1]=='catalog' else browse(sys.argv[1],Path(sys.argv[2]),Path(sys.argv[3])))

