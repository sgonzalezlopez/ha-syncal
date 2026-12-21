"""HAOS local hockey match synchronizer, single worker and optional scheduler."""
import json
import os
import pwd
import secrets
import signal
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo
from probe import save_json, enrich_venues
from monitoring import NativeMQTT, watchdog_state, alert_due, clean_diagnostics, iso, STALE_SECONDS
from calendar_sync import GoogleCalendar, plan, default_prefix, notice_partition, confirmed_notice_updates, FIELD_LABELS, local_when

DATA=Path('/data')
PUBLIC=Path('/config')/'fmp-result.json'
PLATFORM='https://www.hockeypatines.fmp.es/'
DEFAULT={'schedule_enabled':False,'interval_minutes':360,'retries':2,'retry_minutes':15,
         'writes_enabled':False,'calendar_id':'','timezone':'Europe/Madrid','duration_min':90,
         'reminder_min':30,'pending_color':'6','notify_mode':'changes','stale_alert_enabled':True,'diagnostic_days':30,'targets':[]}
LOCK=threading.RLock()
CSRF=secrets.token_urlsafe(32)
MQTT=NativeMQTT()
STATE={'running':False,'next_run':None,'current':None,'recovery_warning':''}
def now(): return datetime.now(timezone.utc).isoformat()
def read(path,default):
    try: return json.loads(path.read_text())
    except FileNotFoundError: return default
def cfg(): return {**DEFAULT,**read(DATA/'settings.json',{})}
def catalogue():
    data=read(DATA/'catalog.json',{'seasons':[],'leagues':[]})
    for league in data['leagues']:
        league['default_prefix']=default_prefix(league['name'])
    return data
def history(): return read(DATA/'history.json',[])
def write_private(path,value):
    save_json(path,value); path.chmod(0o600)
def trace(run,msg):
    line=f'[{now()}] {msg}'
    print('[FMP] '+line,flush=True)
    with LOCK:
        run['log'].append(line)
def validate(s):
    out={**cfg(),**{k:v for k,v in s.items() if k in DEFAULT}}
    for k,lo,hi in [('interval_minutes',60,10080),('retries',0,5),('retry_minutes',5,1440),('duration_min',15,360),('reminder_min',0,1440),('diagnostic_days',1,365)]:
        if type(out[k]) is not int or not lo<=out[k]<=hi: raise ValueError(f'Valor inválido: {k}')
    for k in ('schedule_enabled','writes_enabled','stale_alert_enabled'):
        if type(out[k]) is not bool: raise ValueError(f'Valor inválido: {k}')
    if not isinstance(out['calendar_id'],str) or len(out['calendar_id'])>300: raise ValueError('Calendario inválido')
    ZoneInfo(out['timezone'])
    if out['pending_color'] not in list(map(str,range(1,12))): raise ValueError('Color inválido')
    if out['notify_mode'] not in ('off','changes','all'): raise ValueError('Notificaciones inválidas')
    known={(l['season_id'],l['id'],t['id']):(l,t) for l in catalogue()['leagues'] for t in l['teams']}
    targets=[]; seen=set()
    for t in out['targets']:
        key=tuple(str(t.get(k,'')) for k in ('season_id','league_id','team_id'))
        if key not in known or key in seen: raise ValueError('Equipo no disponible en catálogo o repetido')
        seen.add(key); l,team=known[key]
        prefix=t.get('prefix',default_prefix(l['name']))
        if not isinstance(prefix,str) or len(prefix)>60: raise ValueError('Prefijo inválido')
        targets.append({'season_id':key[0],'season_label':l['season_label'],'league_id':key[1],
                        'team_id':key[2],'name':team['name'],'prefix':prefix})
    out['targets']=targets
    if out['writes_enabled'] and (not out['calendar_id'] or not (DATA/'google.json').exists() or not targets):
        raise ValueError('Configura calendario, credenciales y equipos antes de habilitar escrituras')
    return out

def probe(run,arg,out,timeout,extra=()):
    user=pwd.getpwnam('scraper')
    profile=DATA/'profile'
    profile.mkdir(exist_ok=True); os.chown(profile,user.pw_uid,user.pw_gid)
    out.parent.mkdir(parents=True,exist_ok=True); os.chown(out.parent,user.pw_uid,user.pw_gid)
    cmd=['runuser','-u','scraper','--','xvfb-run','-a','python3','-u','/app/probe.py',arg,str(profile),str(out),*extra]
    proc=subprocess.Popen(cmd,start_new_session=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors='replace')
    def reader():
        for line in proc.stdout: trace(run,line.rstrip()[:1000])
    t=threading.Thread(target=reader,daemon=True);t.start()
    try: code=proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        try: os.killpg(proc.pid,signal.SIGKILL)
        except ProcessLookupError: pass
        proc.wait(); raise RuntimeError('Tiempo máximo agotado')
    finally: t.join(timeout=3)
    detail=read(out,{})
    if code or detail.get('status')!='complete':
        raise RuntimeError(detail.get('error','Extracción incompleta'))
    return detail

def notice_keys(run):
    return {(d['fixture'],str(d['team_id']),tuple(sorted(d['reasons']))) for d in run.get('deferred',[])}

def previous_sync():
    return next((r for r in history() if r['kind']=='sync' and r['status'] in ('complete','partial')),{})

def format_when(value,zone):
    value=local_when(value,zone)
    if not value: return ''
    d=datetime.fromisoformat(value)
    return d.strftime('%d/%m/%Y %H:%M') if len(value)>10 else d.strftime('%d/%m/%Y')+' (día completo)'

def telegram_lines(run,settings,previous):
    zone=settings['timezone']
    lines=[f"FMP · {run['status']}",f"Ligas: {len(run['leagues'])} · partidos: {run['matches']} · seguidos: {run['followed']}",
           f"Altas: {sum(x['action']=='create' for x in run['applied'])} · cambios: {sum(x['action']=='update' for x in run['applied'])}"]
    if run['error']: lines.append('Error: '+run['error'])
    for warning in run.get('venue_warnings',[]): lines.append('Pistas: '+warning)
    if previous.get('venue_warnings') and not run.get('venue_warnings') and run['status'] in ('complete','partial'):
        lines.append('Agenda de pistas: incidencias anteriores resueltas')
    if run.get('deferred'):
        lines.append(f"En revisión: {len(run['deferred'])} partido(s)")
        for m in run['deferred']:
            lines.append(m['title']+' · '+', '.join(m['reasons'])+' · '+m.get('calendar_status','sin modificar'))
    resolved=notice_keys(previous)-notice_keys(run) if run['status'] in ('complete','partial') else set()
    for old in previous.get('deferred',[]):
        if (old['fixture'],str(old['team_id']),tuple(sorted(old['reasons']))) in resolved:
            lines.append('Partido fuera de revisión: '+old['title'])
    for op in run['applied']:
        after=op['after']; before=op.get('before',{})
        if op['action']=='create':
            lines.append('Nuevo: '+after['title']+' · '+format_when(after['when'],zone)+(' · Pista: '+after['location'] if after.get('location') else ''))
            continue
        lines.append('Cambio: '+after['title']+' · '+format_when(after['when'],zone))
        fields=op.get('fields',[])
        for f in fields:
            detail=next((d for d in op.get('details',[]) if d['field']==f),{})
            label=detail.get('label',FIELD_LABELS.get(f,f))
            if f=='summary': lines.append(label+': '+before.get('title','')+' → '+after['title'])
            elif f=='location': lines.append('Pista: '+(before.get('location') or 'Sin ubicación')+' → '+(after.get('location') or 'Sin ubicación'))
            elif f in ('start','end'):
                lines.append(label+': '+format_when(detail.get('before') or '',zone)+' → '+format_when(detail.get('after') or '',zone))
            else: lines.append(label+': actualizado')
    return lines

def telegram_chunks(lines,limit=3500):
    chunks=[];current='';used=0
    for line in lines:
        if current:
            if used+1>limit: chunks.append(current);current='';used=0
            else: current+='\n';used+=1
        for char in line:
            size=2 if ord(char)>0xffff else 1
            if used+size>limit:
                chunks.append(current);current='';used=0
            current+=char;used+=size
    if current: chunks.append(current)
    return chunks

def should_notify(run,settings,previous):
    if settings['notify_mode']=='off': return False
    if settings['notify_mode']=='all': return True
    if run['status']=='error': return True
    if run['kind']!='sync': return False
    return bool(run['applied'] or notice_keys(run)!=notice_keys(previous) or
                set(run.get('venue_warnings',[]))!=set(previous.get('venue_warnings',[])))

def telegram(run,settings):
    previous=previous_sync()
    if not should_notify(run,settings,previous): return
    secret=read(DATA/'telegram.json',{})
    if not secret.get('token') or not secret.get('chat_id'): return
    try:
        import requests
        chunks=telegram_chunks(telegram_lines(run,settings,previous))
        for i,chunk in enumerate(chunks,1):
            prefix=f"FMP ({i}/{len(chunks)})\n" if len(chunks)>1 else ''
            r=requests.post('https://api.telegram.org/bot'+secret['token']+'/sendMessage',json={'chat_id':secret['chat_id'],'text':prefix+chunk},timeout=15)
            if r.status_code!=200 or not r.json().get('ok'): raise RuntimeError('Telegram rechazó el envío')
        trace(run,f'Telegram enviado ({len(chunks)} mensaje(s))')
    except Exception: trace(run,'ERROR: no se pudo enviar Telegram (sin exponer credenciales)')

def select_pairs(rows, selected, league_id):
    """Scope by official league and team ID, never by team name."""
    pairs=[]
    for t in selected:
        if str(t['league_id'])!=str(league_id):
            raise ValueError('Equipo configurado en otra liga')
        found=[m for m in rows if str(m['league_id'])==str(league_id) and
               str(t['team_id']) in (m.get('home_id'),m.get('away_id'))]
        if not found: raise ValueError('Equipo seguido sin partidos: '+t['name'])
        pairs.extend((m,t) for m in found)
    return pairs


def process(run,settings,kind,season):
    start=time.monotonic()
    write_started=False
    folder=DATA/'diagnostics'/run['id']
    trace(run,'INICIO '+kind)
    try:
        if kind=='catalog':
            detail=probe(run,'catalog',folder/'catalog.json',1200,[season])
            with LOCK:
                previous=catalogue()
                lid=detail['season']['id']
                leagues=[l for l in previous['leagues'] if l['season_id']!=lid]+detail['leagues']
                # Replace only the fully read season; preserve other seasons.
                write_private(DATA/'catalog.json',{'seasons':detail['seasons'],'leagues':leagues,'updated_at':now()})
            run['leagues']=[{'id':l['id'],'name':l['name'],'teams':len(l['teams'])} for l in detail['leagues']]
            run['status']='complete'
            return
        targets=settings['targets']
        if not targets: raise ValueError('Selecciona equipos del catálogo antes de sincronizar')
        leagues={}
        for t in targets: leagues.setdefault((t['season_id'],t['league_id']),[]).append(t)
        if len({l for _,l in leagues})!=len(leagues): raise ValueError('Liga ambigua entre temporadas')
        pairs=[]; all_rows=[]; agenda_blocked=False
        for (sid,lid),selected in leagues.items():
            detail=None
            for attempt in range(settings['retries']+1):
                try:
                    trace(run,f'Liga {lid}; intento {attempt+1}/{settings["retries"]+1}')
                    detail=probe(run,PLATFORM+'?liga='+lid,folder/f'{lid}-{attempt}.json',180)
                    break
                except Exception as exc:
                    message=str(exc)
                    if attempt==settings['retries'] or any(x in message.lower() for x in ('bloqueo','ambigua','desconocida','incompleta','id oficial','no coincide','no verificable')):
                        raise
                    trace(run,f'Fallo de lectura: {message[:300]}; próximo intento en {settings["retry_minutes"]} min')
                    time.sleep(settings['retry_minutes']*60)
            if detail.get('season_label')!=selected[0]['season_label']:
                raise ValueError('Temporada del calendario no coincide con catálogo')
            rows=[m for m in detail['matches'] if not m['bye']]
            venue_stats={'agenda_matches':0,'locations':0,'unmatched':0,'ambiguous':0,'without_location':0}
            if not agenda_blocked:
                try:
                    agenda=probe(run,'agenda',folder/f'{lid}-agenda.json',150,[lid])
                    venue_stats=enrich_venues(rows,agenda['matches'])
                    trace(run,f'Liga {lid}: pistas de agenda {venue_stats}')
                    if venue_stats['unmatched'] or venue_stats['ambiguous']:
                        run['venue_warnings'].append(f"Liga {lid}: {venue_stats['unmatched']} sin correspondencia y {venue_stats['ambiguous']} ambiguos en agenda; ubicaciones no modificadas para ellos")
                except Exception as exc:
                    agenda_blocked='bloqueo' in str(exc).lower()
                    warning=f'Liga {lid}: agenda de pistas no disponible; se conserva el calendario principal y las ubicaciones existentes'
                    run['venue_warnings'].append(warning);trace(run,warning)
            else:
                run['venue_warnings'].append(f'Liga {lid}: agenda omitida tras bloqueo de acceso')
            all_rows.extend(rows)
            followed=select_pairs(rows,selected,lid)
            pairs.extend(followed);run['matches']+=len(rows);run['followed']+=len(followed)
            run['leagues'].append({'id':lid,'matches':len(rows),'followed':len(followed),**venue_stats,'followed_locations':sum(bool(m.get('location')) for m,t in followed)})
            run['notices'].extend(detail.get('notices',[]))
            trace(run,f'Liga {lid}: {len(rows)} partidos; {len(followed)} seguidos')
        save_json(PUBLIC,{'run_id':run['id'],'matches':all_rows,'followed_matches':[m for m,t in pairs],'notices':run['notices'],'venue_warnings':run['venue_warnings'],'leagues':run['leagues']})
        if not settings['calendar_id'] or not (DATA/'google.json').exists():
            run['status']='extracted'; return
        trace(run,'Google Calendar: lectura y conciliación')
        google=GoogleCalendar(DATA/'google.json',settings['calendar_id'])
        events=google.read()
        ops,warnings=plan(settings,pairs,events)
        run['warnings']=warnings
        ops,deferred,annotated=notice_partition(ops,pairs,all_rows,run['notices'])
        ops.extend(confirmed_notice_updates(settings,pairs,events,deferred,annotated))
        run['deferred']=deferred
        run['notices']=annotated
        for match in deferred:
            trace(run,'EN REVISIÓN: '+match['title']+' · '+', '.join(match['reasons']))
        run['changes']=[{k:v for k,v in op.items() if k not in ('body','etag','id')} for op in ops]
        trace(run,f'Plan: {len(ops)} operaciones; {len(warnings)} conflictos; 0 bajas; {len(deferred)} partidos en revisión')
        if kind=='preview' or not settings['writes_enabled']:
            run['status']='preview'; return
        if warnings:
            raise ValueError('Existen incidencias de identidad; no se aplican cambios')
        # No retry after any calendar write, including uncertain responses.
        trace(run,'Aplicando altas y modificaciones')
        for op in ops:
            if not write_started:
                write_private(DATA/'write-in-progress.json',{'run_id':run['id'],'started':now()})
                write_started=True
            google.apply(op)
            run['applied'].append({k:v for k,v in op.items() if k not in ('body','etag','id')})
            trace(run,'Aplicado: '+op['after']['title'])
        run['status']='partial' if deferred else 'complete'
    except Exception as e:
        run['status']='error'
        # No raw third-party exception URLs or credential information in reports.
        message=str(e)[:500]
        run['error']=message if not any(w in message.lower() for w in ('token','credential','private_key','https://')) else 'Error de conexión o credenciales; revisa la configuración'
        trace(run,'ERROR '+run['error'])
        if write_started:
            with LOCK:
                current=cfg();current.update(writes_enabled=False,schedule_enabled=False)
                write_private(DATA/'settings.json',current)
            trace(run,'Escrituras y programación pausadas: revisar posible aplicación parcial')
    finally:
        if kind!='catalog': telegram(run,settings)
        run['finished']=now();run['seconds']=round(time.monotonic()-start,1)
        trace(run,f'FIN_DIAGNOSTICO estado={run["status"]} partidos={run["matches"]} seguidos={run["followed"]} duración={run["seconds"]}s')
        with LOCK:
            try:
                write_private(DATA/'history.json',[run]+history()[:99])
                if write_started: (DATA/'write-in-progress.json').unlink(missing_ok=True)
            finally:
                STATE.update(running=False,current=None)
                schedule_next()

def schedule_next():
    s=cfg()
    STATE['next_run']=time.time()+s['interval_minutes']*60 if s['schedule_enabled'] else None
    write_private(DATA/'schedule.json',{'next_run':STATE['next_run'],'interval_minutes':s['interval_minutes']})

def restore_schedule():
    """Resume one due run, but never replay an interrupted write automatically."""
    marker=read(DATA/'write-in-progress.json',{})
    if marker:
        finished=any(r['id']==marker.get('run_id') and r.get('finished') for r in history())
        if not finished:
            s=cfg();s.update(writes_enabled=False,schedule_enabled=False)
            write_private(DATA/'settings.json',s)
            STATE['recovery_warning']='Reinicio durante una escritura: programación y escrituras pausadas. Revisa Google Calendar y ejecuta una simulación.'
            write_private(DATA/'recovery.json',{'warning':STATE['recovery_warning']})
        (DATA/'write-in-progress.json').unlink(missing_ok=True)
    STATE['recovery_warning']=read(DATA/'recovery.json',{}).get('warning','')
    s=cfg(); saved=read(DATA/'schedule.json',{})
    due=saved.get('next_run')
    if s['schedule_enabled'] and saved.get('interval_minutes')==s['interval_minutes'] and isinstance(due,(int,float)) and due>0:
        STATE['next_run']=max(time.time()+5,due)
    else:
        schedule_next()

def health():
    runs=[r for r in history() if r['kind']=='sync']
    good=[r for r in runs if r['status'] in ('complete','partial') and r.get('finished') and not r.get('error')]
    last=good[0]['finished'] if good else None
    saved=read(DATA/'watchdog.json',{})
    monitor,age,last=watchdog_state(saved,last,time.time())
    return {'last_success':iso(last),'successful':len(good),'failed':sum(r['status']=='error' for r in runs),
            'stale':age>=STALE_SECONDS,'hours_without_sync':round(age/3600,2),
            'alerted':monitor.get('alerted',False),'mqtt_connected':MQTT.connected,
            'last_cleanup':monitor.get('last_cleanup'),'cleaned_files':monitor.get('cleaned_files')}

def send_stale_alert(age):
    secret=read(DATA/'telegram.json',{})
    if not secret.get('token') or not secret.get('chat_id'): return False
    try:
        import requests
        r=requests.post('https://api.telegram.org/bot'+secret['token']+'/sendMessage',
            json={'chat_id':secret['chat_id'],'text':f'⚠️ Hockey Sync: llevan {age/3600:.1f} horas sin completarse una sincronización real. Revisa el estado en Home Assistant.'},timeout=15,allow_redirects=False)
        return r.status_code==200 and bool(r.json().get('ok'))
    except Exception: return False

def monitoring_values(h,settings,runs):
    last=next((r for r in runs if r['kind']=='sync' and r.get('finished')), {})
    return {'status':'En ejecución' if STATE['running'] else 'Sin sincronizar' if h['stale'] else
            'Error' if last.get('status')=='error' else 'En espera' if not h['last_success'] else 'Operativo',
            'last_success':h['last_success'],'next_run':iso(STATE['next_run']),
            'hours_since_success':h['hours_without_sync'],'followed_matches':last.get('followed'),
            'applied_changes':len(last['applied']) if 'applied' in last else None,'duration':last.get('seconds'),
            'last_result':{'complete':'Correcta','partial':'Parcial','error':'Error','preview':'Simulación','extracted':'Extracción'}.get(last.get('status')),
            'running':STATE['running'],'stale':h['stale'],'schedule_enabled':settings['schedule_enabled'],
            'last_cleanup':h['last_cleanup'],'cleaned_files':h['cleaned_files']}

def maintenance_once():
    current_time=time.time()
    with LOCK:
        settings=cfg(); runs=history()
        last=next((r['finished'] for r in runs if r['kind']=='sync' and r['status'] in ('complete','partial') and r.get('finished') and not r.get('error')),None)
        path=DATA/'watchdog.json'; previous=read(path,{})
        monitor,age,_=watchdog_state(previous,last,current_time)
        if not STATE['running'] and (not monitor.get('last_cleanup') or current_time-(datetime.fromisoformat(monitor['last_cleanup']).timestamp())>=86400):
            try:
                monitor['cleaned_files']=clean_diagnostics(DATA/'diagnostics',current_time,settings['diagnostic_days'])
                monitor['last_cleanup']=iso(current_time)
                print(f'[FMP] Limpieza de diagnósticos: {monitor["cleaned_files"]} carpetas eliminadas',flush=True)
            except OSError as exc: print('[FMP] Limpieza pendiente: '+type(exc).__name__,flush=True)
        notify=settings['stale_alert_enabled'] and settings['notify_mode']!='off' and alert_due(monitor,age,current_time)
        if notify: monitor['last_attempt']=current_time
        if monitor!=previous: write_private(path,monitor)
    if notify:
        sent=send_stale_alert(age)
        print('[FMP] Alerta de 24 horas '+('enviada' if sent else 'pendiente de envío'),flush=True)
        if sent:
            with LOCK:
                monitor['alerted']=True;write_private(path,monitor)
    try: MQTT.start()
    except Exception: pass  # Optional broker; never interrupt synchronization or disclose secrets.
    with LOCK: values=monitoring_values(health(),cfg(),history())
    MQTT.publish(values)

def maintenance():
    while True:
        try: maintenance_once()
        except Exception as exc:
            print('[FMP] Error de mantenimiento: '+type(exc).__name__,flush=True)
        time.sleep(60)

def launch(kind='preview',season=''):
    with LOCK:
        if STATE['running']: raise ValueError('Ya hay una ejecución en curso')
        settings=validate(cfg()) if kind!='catalog' else cfg()
        run={'id':uuid.uuid4().hex,'kind':kind,'started':now(),'status':'running','log':[],'leagues':[],
             'matches':0,'followed':0,'notices':[],'deferred':[],'warnings':[],'venue_warnings':[],'changes':[],'applied':[],'error':''}
        STATE.update(running=True,current=run,next_run=None)
        threading.Thread(target=process,args=(run,settings,kind,season),daemon=True).start()

def scheduler():
    while True:
        time.sleep(2)
        with LOCK:
            if not STATE['running'] and STATE['next_run'] and time.time()>=STATE['next_run']:
                try:
                    launch('sync' if cfg()['writes_enabled'] else 'preview')
                except ValueError as exc:
                    print('[FMP] Programación no ejecutada: '+str(exc),flush=True)
                    current=cfg();current['schedule_enabled']=False
                    write_private(DATA/'settings.json',current);STATE['next_run']=None

class Handler(BaseHTTPRequestHandler):
    def send(self,status,data,mime='application/json'):
        if mime=='application/json': data=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status);self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(data)
    def allowed(self): return self.client_address[0]=='172.30.32.2'
    def do_GET(self):
        if not self.allowed(): return self.send(403,{'error':'Solo Ingress'})
        path=urlparse(self.path).path
        if path in ('','/'):
            return self.send(200,Path('/app/panel.html').read_bytes(),'text/html; charset=utf-8')
        if path=='/icon.png':
            return self.send(200,Path('/app/icon.png').read_bytes(),'image/png')
        if path=='/api/state':
            with LOCK:
                s=cfg()
                return self.send(200,{'settings':s,'catalog':catalogue(),'history':history(),'state':STATE,
                  'google_configured':(DATA/'google.json').exists(),'telegram_configured':(DATA/'telegram.json').exists(),'health':health(),'csrf':CSRF})
        self.send(404,{'error':'No encontrado'})
    def do_POST(self):
        if not self.allowed(): return self.send(403,{'error':'Solo Ingress'})
        if not secrets.compare_digest(self.headers.get('X-CSRF-Token',''),CSRF): return self.send(403,{'error':'CSRF'})
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=100000 or self.headers.get_content_type()!='application/json': raise ValueError('Petición inválida')
            d=json.loads(self.rfile.read(n)); path=urlparse(self.path).path
            with LOCK:
                if path=='/api/settings':
                    if STATE['running']: raise ValueError('Espera a que termine la ejecución')
                    s=validate(d);write_private(DATA/'settings.json',s);schedule_next()
                    if d.get('writes_enabled') is True and STATE['recovery_warning']:
                        STATE['recovery_warning']='';(DATA/'recovery.json').unlink(missing_ok=True)
                elif path=='/api/secrets':
                    if STATE['running']: raise ValueError('Espera a que termine la ejecución')
                    if 'google' in d:
                        g=d['google']
                        if not isinstance(g,dict) or g.get('type')!='service_account' or not all(g.get(k) for k in ('client_email','private_key','token_uri')) or g['token_uri']!='https://oauth2.googleapis.com/token':
                            raise ValueError('JSON de cuenta de servicio Google inválido')
                        # Allow only Google's standard token endpoint.
                        write_private(DATA/'google.json',g)
                    if 'telegram' in d:
                        t=d['telegram']
                        import re
                        if not re.fullmatch(r'\d+:[A-Za-z0-9_-]+',t.get('token','')) or not re.fullmatch(r'-?\d+',t.get('chat_id','')):
                            raise ValueError('Token o chat ID de Telegram inválido')
                        write_private(DATA/'telegram.json',t)
                elif path=='/api/run':
                    kind=d.get('kind')
                    if kind not in ('preview','sync','catalog'): raise ValueError('Acción inválida')
                    season=str(d.get('season',''))
                    if season and not season.isdigit(): raise ValueError('Temporada inválida')
                    if kind=='sync' and not cfg()['writes_enabled']: raise ValueError('Escrituras deshabilitadas')
                    launch(kind,season)
                else: return self.send(404,{'error':'No encontrado'})
            self.send(200,{'ok':True})
        except (ValueError,TypeError,KeyError) as e:
            self.send(400,{'error':str(e)[:300]})
        except Exception:
            self.send(500,{'error':'Error interno'})

def main():
    os.umask(0o077)
    # The unprivileged browser must traverse its own folders, not private credentials.
    (DATA/'diagnostics').mkdir(exist_ok=True,mode=0o755)
    (DATA/'diagnostics').chmod(0o755)
    restore_schedule()
    threading.Thread(target=scheduler,daemon=True).start()
    threading.Thread(target=maintenance,daemon=True).start()
    print('[FMP] Panel local activo; próxima ejecución: '+str(STATE['next_run']),flush=True)
    ThreadingHTTPServer(('0.0.0.0',8099),Handler).serve_forever()
if __name__=='__main__': main()


