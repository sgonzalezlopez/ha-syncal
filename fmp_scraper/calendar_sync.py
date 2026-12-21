"""Local Google Calendar planning; no deletion operation exists."""
import hashlib
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo

def norm(s):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFD',str(s or ''))
                            if unicodedata.category(c)!='Mn').split()).upper()

def default_prefix(league_name):
    """Short event prefix derived from the official competition, editable by the user."""
    n=norm(league_name)
    autonomous=re.search(r'(\d+)\s*[ªº]?\s*AUTONOMICA',n)
    if autonomous:
        category=autonomous[1]+' Aut.'+(' Fem.' if 'FEMENINA' in n else '')
        return '🏒 '+category+': '
    # More specific categories must precede substrings such as BENJAMIN.
    categories=[('PREBENJAMIN','Preben.'),('BENJAMIN','Benj.'),('ALEVIN','Alev.'),
                ('INFANTIL','Inf.'),('JUVENIL','Juv.'),('JUNIOR','Jun'),('MICRO','Micro')]
    for official,short in categories:
        if re.search(r'\b'+official+r'\b',n):
            division=re.search(r'(\d+)\s*[ªº]?\s*DIVISION',n)
            suffix=' '+division[1]+'ª' if division else (' XS' if ' XS' in n else '')
            return '🏒 '+short+suffix+': '
    age=re.search(r'SUB[- ]?(\d+)',n)
    if age:
        return '🏒 Sub-'+age[1]+(' Fem.' if 'FEMENIN' in n else '')+': '
    # Keep an informative name for future competition types, without inventing a category.
    label=' '.join(str(league_name or '').split())
    return ('🏒 '+label[:50]+': ') if label else '🏒 '


def digest(v):
    return hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),default=str).encode()).hexdigest()

def fixture(season,m):
    return 'fixture-'+digest([str(season),str(m['league_id']),norm(m['group']),str(m['round']),str(m['home_id']),str(m['away_id'])])

def private(e):
    return e.get('extendedProperties',{}).get('private',{}) or {}

def scope(e):
    p=private(e)
    return (str(p.get('fmpLiga') or p.get('fmp_liga') or ''),norm(p.get('fmpEquipo') or p.get('fmp_equipo') or ''))

def legacy_match(e,m):
    home,away=map(lambda x:re.escape(norm(x)), (m['home'],m['away']))
    if not re.search(r'(?:^|[ :])'+home+r' (?:[–—-]|\d+\s*[:–—-]\s*\d+) '+away+r'$',norm(e.get('summary'))):
        return False
    lines=[norm(x) for x in (e.get('description') or '').splitlines() if x.strip()]
    if m['group']:
        if not lines or lines.pop(0)!=norm(m['group']):
            return False
    return bool(lines) and re.sub(r'^(ROUND|JORNADA)\s+','',lines[0])==str(m['round'])

def event_body(m,t,cfg):
    zone=ZoneInfo(cfg['timezone'])
    match_id=fixture(t['season_id'],m)
    score=f"{m['home_score']}–{m['away_score']}" if m['home_score'] is not None and m['away_score'] is not None else '–'
    pending=not m.get('time') or m['time']=='00:00'
    prefix=t.get('prefix','🏒 ').strip()
    title=('¿? ' if pending else '')+(prefix+' ' if prefix else '')+f"{m['home']} {score} {m['away']}"
    day=datetime.fromisoformat(m['date'])
    if abs((day.date()-datetime.now(zone).date()).days)>=399:
        raise ValueError('Partido fuera de la ventana segura de 400 días')
    if pending:
        start={'date':day.date().isoformat()}
        end={'date':(day+timedelta(days=1)).date().isoformat()}
    else:
        dt=datetime.fromisoformat(m['date']+'T'+m['time']).replace(tzinfo=zone)
        start={'dateTime':dt.isoformat(),'timeZone':cfg['timezone']}
        end={'dateTime':(dt+timedelta(minutes=cfg['duration_min'])).isoformat(),'timeZone':cfg['timezone']}
    desc='\n'.join(x for x in (m['group'],f"JORNADA {m['round']}",'Hora pendiente de confirmar.' if pending else '',
      f"https://www.hockeypatines.fmp.es/?liga={m['league_id']}&vista=calendar",'Evento sincronizado automáticamente desde FMP.') if x)
    body={'summary':title,'description':desc,'start':start,'end':end,
      'reminders':{'useDefault':False,'overrides':[{'method':'popup','minutes':cfg['reminder_min']}] if cfg['reminder_min'] else []},
      'colorId':cfg['pending_color'] if pending else None,
      'extendedProperties':{'private':{'fmpIdp':m['idp'],'fmpFixture':match_id,'fmpLiga':str(m['league_id']),
        'fmpEquipo':norm(t['name']),'fmpTeamId':str(t['team_id'])}}}
    if m.get('location'):
        body['location']=m['location']
    return body

def instant(side):
    if side.get('date'):
        return ('date',side['date'])
    value=side.get('dateTime')
    return ('time',datetime.fromisoformat(value.replace('Z','+00:00')).astimezone(timezone.utc).isoformat()) if value else ('',None)

def fields(before,after):
    changed=[]
    for f in ('summary','description','reminders','colorId'):
        if (before.get(f) or None)!=(after.get(f) or None):
            changed.append(f)
    if after.get('location') and before.get('location')!=after['location']:
        changed.append('location')
    for f in ('start','end'):
        if instant(before.get(f,{}))!=instant(after[f]): changed.append(f)
    if any(private(before).get(k,'')!=v for k,v in private(after).items()):
        changed.append('identity')
    return changed

def summary(e):
    return {'title':e.get('summary',''),'when':e.get('start',{}).get('dateTime') or e.get('start',{}).get('date',''),
            'location':e.get('location','')}

def plan(cfg, target_pairs, events):
    wanted=[]
    warnings=[]
    for m,t in target_pairs:
        if not m.get('date'):
            continue
        body=event_body(m,t,cfg)
        key=private(body)['fmpFixture']
        wanted.append((m,t,body,key))
    choices=[]
    claimed={}
    for m,t,b,key in wanted:
        matches=[]
        for e in events:
            if scope(e)!=(str(m['league_id']),norm(t['name'])): continue
            p=private(e); official=p.get('fmpIdp') or p.get('fmp_idp')
            if p.get('fmpFixture')==key or m['idp'] and official==m['idp'] or legacy_match(e,m):
                matches.append(e)
                claimed[e['id']]=claimed.get(e['id'],0)+1
        choices.append(matches)
    ops=[]
    for (m,t,b,key),candidates in zip(wanted,choices):
        source={'league_id':str(m['league_id']),'group':m['group'],'round':m['round'],
                'home_id':m['home_id'],'away_id':m['away_id'],'team_id':t['team_id'],'fixture':key}
        if len(candidates)>1 or any(claimed[e['id']]>1 for e in candidates):
            warnings.append('Identidad duplicada: '+b['summary']);continue
        if candidates:
            e=candidates[0]; p=private(e); old=p.get('fmpIdp') or p.get('fmp_idp') or ''
            if m['idp'] and old and m['idp']!=old:
                warnings.append('ID oficial contradictorio: '+b['summary']);continue
            # Preserve identity and other private metadata; never replace venue with missing data.
            b['extendedProperties']['private']={**p,**private(b),'fmpIdp':m['idp'] or old,'fmpFixture':p.get('fmpFixture') or key}
            changes=fields(e,b)
            if changes:
                if not e.get('etag'):
                    warnings.append('Evento sin versión: '+b['summary']);continue
                ops.append({'action':'update','id':e['id'],'etag':e['etag'],'fields':changes,'source':source,'before':summary(e),'after':summary({**e,**b}),'body':b})
        else:
            if any(scope(e)==(str(m['league_id']),norm(t['name'])) and e['id'] not in claimed for e in events):
                warnings.append('Evento antiguo sin reconciliar: '+b['summary']);continue
            b['id']=digest([cfg['calendar_id'],str(m['league_id']),norm(t['name']),key])
            ops.append({'action':'create','id':b['id'],'source':source,'after':summary(b),'body':b})
    return ops,warnings

def notice_partition(operations, pairs, all_rows, notices):
    """Hold only fixtures in the verified notice scope; never infer identity by adjacency."""
    def scope_key(m):
        return str(m['league_id']),m['group'],int(m['round'])
    def match_key(m):
        return (*scope_key(m),str(m['home_id']),str(m['away_id']))
    held={}
    annotated=[]
    for n in notices:
        scoped=[m for m in all_rows if scope_key(m)==scope_key(n)]
        if not scoped:
            raise ValueError('Aviso sin ámbito verificable; revisión necesaria')
        official=n.get('official_match_id')
        exact=[m for m in scoped if official and m.get('idp')==official]
        # An ID explicitly attached to the notice is usable only with one matching row.
        candidates=exact if len(exact)==1 else scoped
        annotated.append({**n,'association':'official_id' if len(exact)==1 else 'round_scope',
                          'candidates':[{'home':m['home'],'away':m['away'],'idp':m.get('idp','')} for m in candidates]})
        for m in candidates:
            held.setdefault(match_key(m),[]).append(n['text'])
    deferred=[]
    deferred_keys=set()
    for m,t in pairs:
        if match_key(m) in held:
            key=(fixture(t['season_id'],m),str(t['team_id']))
            if key not in deferred_keys:
                deferred_keys.add(key)
                deferred.append({'fixture':key[0],'team_id':key[1],'league_id':m['league_id'],
                   'round':m['round'],'title':m['home']+' – '+m['away'],'date':m.get('date'),
                   'reasons':held[match_key(m)]})
    eligible=[]
    for op in operations:
        src=op['source']
        if (src['fixture'],str(src['team_id'])) not in deferred_keys:
            eligible.append(op)
    return eligible,deferred,annotated


class GoogleCalendar:
    def __init__(self, path, calendar_id):
        from google.oauth2.service_account import Credentials
        from google.auth.transport.requests import AuthorizedSession
        credentials=Credentials.from_service_account_file(str(path),scopes=['https://www.googleapis.com/auth/calendar.events'])
        self.session=AuthorizedSession(credentials)
        self.url='https://www.googleapis.com/calendar/v3/calendars/'+quote(calendar_id,safe='')+'/events'
    def read(self):
        now=datetime.now(timezone.utc)
        params={'timeMin':(now-timedelta(days=400)).isoformat(),'timeMax':(now+timedelta(days=400)).isoformat(),
                'singleEvents':'true','showDeleted':'false','maxResults':2500}
        out=[]
        while True:
            response=self.session.get(self.url,params=params,timeout=30)
            if response.status_code!=200: raise RuntimeError(f'Google Calendar lectura HTTP {response.status_code}')
            data=response.json()
            out.extend(e for e in data.get('items',[]) if scope(e)[0] and scope(e)[1])
            if not data.get('nextPageToken'): return out
            params['pageToken']=data['nextPageToken']
    def apply(self,op):
        b=op['body']
        if op['action']=='create':
            r=self.session.post(self.url,json=b,timeout=30)
        elif op['action']=='update':
            b=json.loads(json.dumps(b))
            for side in ('start','end'):
                if 'date' in b[side]: b[side].update(dateTime=None,timeZone=None)
                else: b[side]['date']=None
            r=self.session.patch(self.url+'/'+quote(op['id'],safe=''),json=b,headers={'If-Match':op['etag']},timeout=30)
        else:
            raise ValueError('Operación no permitida')
        if r.status_code not in (200,201):
            raise RuntimeError(f'Google Calendar escritura HTTP {r.status_code}; revisar antes de reintentar')
        return r.json()['id']


