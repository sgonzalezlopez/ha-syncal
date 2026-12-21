"""HAOS one-shot runner. No HTTP service, scheduler or automatic retries."""
import json
import os
import pwd
import signal
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from probe import save_json

DATA=Path('/data')
EXPORT=Path('/config') / 'fmp-result.json'
HOSTS={'fmp.es','www.fmp.es','hockeypatines.fmp.es','www.hockeypatines.fmp.es'}

def trace(message):
    print(f'[FMP] {datetime.now(timezone.utc).isoformat(timespec="seconds")} {message}',flush=True)

def validate_url(url):
    p=urlparse(url)
    ids=parse_qs(p.query).get('liga',[])
    if p.scheme!='https' or p.hostname not in HOSTS or p.username or p.password or p.port not in (None,443) or len(ids)!=1 or not ids[0].isdigit():
        raise ValueError('Configura una URL HTTPS oficial FMP con liga numérica')
    return ids[0]

def main():
    run_id=uuid.uuid4().hex
    start=time.monotonic()
    report={'run_id':run_id,'started_at':datetime.now(timezone.utc).isoformat(),'status':'running',
            'leagues':[],'matches':[],'followed_matches':[],'notices':[],'errors':[]}
    folder=DATA/'diagnostics'/run_id
    trace(f'INICIO_DIAGNOSTICO run_id={run_id} modo=una_vez')
    try:
        save_json(EXPORT,report)
        options=json.loads((DATA/'options.json').read_text())
        urls=[options['url']]+options.get('additional_urls',[])
        teams={str(t).strip().upper() for t in options.get('teams',[]) if t.strip()}
        ids=[validate_url(url) for url in urls]
        if len(set(ids))!=len(ids):
            raise ValueError('Ligas duplicadas en configuración')
        user=pwd.getpwnam('scraper')
        profile=DATA/'profile'
        for p in (profile,folder):
            p.mkdir(parents=True,exist_ok=True)
            os.chown(p,user.pw_uid,user.pw_gid)
        for i,(url,league) in enumerate(zip(urls,ids),1):
            trace(f'Liga {i}/{len(urls)}: {league}')
            result_path=folder/f'{league}.json'
            command=['runuser','-u','scraper','--','xvfb-run','-a','python3','-u','/app/probe.py',url,str(profile),str(result_path)]
            proc=subprocess.Popen(command,start_new_session=True)
            try:
                code=proc.wait(timeout=180)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid,signal.SIGKILL)
                proc.wait()
                raise RuntimeError(f'Liga {league}: tiempo máximo de 180 s agotado')
            if not result_path.is_file():
                raise RuntimeError(f'Liga {league}: no se generó informe (código {code})')
            detail=json.loads(result_path.read_text())
            if code or detail['status']!='complete':
                raise RuntimeError(f'Liga {league}: {detail.get("error",detail.get("cleanup_error","error de extracción"))}')
            rows=detail['matches']
            notices=detail.get('notices',[])
            report['notices'].extend(notices)
            valid=[m for m in rows if not m['bye']]
            followed=[m for m in valid if teams.intersection({m['home'].upper(),m['away'].upper()})]
            report['leagues'].append({'liga':league,'url':detail['calendar_url'],'groups':sorted({m['group'] for m in rows}),
                'rows':len(rows),'matches':len(valid),'byes':len(rows)-len(valid),
                'without_date':sum(not m['date'] for m in valid),'without_time':sum(not m['time'] for m in valid),
                'followed':len(followed),'notices':len(notices)})
            report['matches'].extend(valid)
            report['followed_matches'].extend(followed)
            trace(f'Liga {league}: {len(valid)} partidos reales; {len(followed)} de equipos seguidos')
            for m in followed:
                trace('PARTIDO '+json.dumps(m,ensure_ascii=False,separators=(',',':')))
        if teams:
            found={t.upper() for m in report['followed_matches'] for t in (m['home'],m['away'])}
            if teams-found:
                raise ValueError('Equipos configurados no encontrados: '+', '.join(sorted(teams-found)))
        report['status']='complete'
    except Exception as exc:
        report['status']='error'
        report['errors'].append(str(exc)[:1500])
        trace('ERROR '+str(exc)[:1500])
    finally:
        report['finished_at']=datetime.now(timezone.utc).isoformat()
        report['seconds']=round(time.monotonic()-start,2)
        trace('Guardando resultado persistente')
        try:
            save_json(EXPORT,report)
        except Exception as exc:
            report['status']='error'
            report['errors'].append('Exportación: '+str(exc))
            trace('ERROR de exportación: '+str(exc))
        try:
            folder.mkdir(parents=True,exist_ok=True)
            save_json(folder/'summary.json',report)
        except Exception as exc:
            report['status']='error'
            report['errors'].append('Copia privada: '+str(exc))
            trace('ERROR de copia privada: '+str(exc))
        trace(f'FIN_DIAGNOSTICO run_id={run_id} estado={report["status"]} ligas={len(report["leagues"])} '
              f'partidos={len(report["matches"])} seguidos={len(report["followed_matches"])} avisos={len(report["notices"])} duracion={report["seconds"]}s; servicio detenido al salir')
    return 0 if report['status']=='complete' else 1

if __name__=='__main__':
    raise SystemExit(main())
