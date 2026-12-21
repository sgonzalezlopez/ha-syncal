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

FIELD_LABELS={'summary':'Título / resultado','description':'Descripción','reminders':'Recordatorios',
              'colorId':'Color','location':'Ubicación','start':'Fecha / hora','end':'Fin','identity':'Identificación FMP'}

def description_norm(value):
    return '\n'.join(line.rstrip() for line in (value or '').replace('\r\n','\n').replace('\r','\n').split('\n')).strip()

def fields(before,after):
    changed=[]
    for f in ('summary','description','reminders','colorId'):
        if f=='description' and description_norm(before.get(f))==description_norm(after.get(f)):
            continue
        if (before.get(f) or None)!=(after.get(f) or None):
            changed.append(f)
    if after.get('location') and before.get('location')!=after['location']:
        changed.append('location')
    for f in ('start','end'):
        if instant(before.get(f,{}))!=instant(after[f]): changed.append(f)
    if any(private(before).get(k,'')!=v for k,v in private(after).items()):
        changed.append('identity')
    return changed

def local_when(value, zone='Europe/Madrid'):
    if not value or len(value)==10: return value or ''
    dt=datetime.fromisoformat(value.replace('Z','+00:00'))
    return dt.astimezone(ZoneInfo(zone)).isoformat() if dt.tzinfo else value

def summary(e,zone='Europe/Madrid'):
    return {'title':e.get('summary',''),'when':local_when(e.get('start',{}).get('dateTime') or e.get('start',{}).get('date',''),zone),
            'location':e.get('location','')}

def field_changes(before,after,changed,zone):
    details=[]
    for f in changed:
        if f=='identity':
            details.append({'field':f,'label':FIELD_LABELS[f]})
            continue
        def value(e):
            v=e.get(f)
            if f in ('start','end'):
                return local_when((v or {}).get('dateTime') or (v or {}).get('date'),zone)
            if f=='description':
                return (v or '')[:2000]
            return v
        label=FIELD_LABELS.get(f,f)
        if f=='summary':
            old,new=before.get('summary',''),after.get('summary','')
            score=re.compile(r'(?<= )(?:(?:\d+)[–:]\d+|–)(?= )')
            if NOTICE_TITLE.match(old) or NOTICE_TITLE.match(new): label='Estado / título'
            elif score.sub('–',old)==score.sub('–',new) and score.findall(old)!=score.findall(new): label='Resultado'
            else: label='Título / resultado'
        details.append({'field':f,'label':label,'before':value(before),'after':value(after)})
    return details

def update_op(e,b,changed,source,zone):
    return {'action':'update','id':e['id'],'etag':e['etag'],'fields':changed,'source':source,
            'before':summary(e,zone),'after':summary({**e,**b},zone),'details':field_changes(e,b,changed,zone),'body':b}

def patch_body(op):
    # Send exactly the fields that were determined to have changed.
    b=op['body']
    keys={'extendedProperties' if f=='identity' else f for f in op['fields']}
    patch=json.loads(json.dumps({k:b[k] for k in keys}))
    for side in ('start','end'):
        if side in patch:
            if 'date' in patch[side]: patch[side].update(dateTime=None,timeZone=None)
            else: patch[side]['date']=None
    return patch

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
                ops.append(update_op(e,b,changes,source,cfg['timezone']))
        else:
            if any(scope(e)==(str(m['league_id']),norm(t['name'])) and e['id'] not in claimed for e in events):
                warnings.append('Evento antiguo sin reconciliar: '+b['summary']);continue
            b['id']=digest([cfg['calendar_id'],str(m['league_id']),norm(t['name']),key])
            ops.append({'action':'create','id':b['id'],'source':source,'after':summary(b,cfg['timezone']),'body':b})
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
        # A generic round notice is not evidence that a specific completed fixture
        # was suspended. An explicit but unresolvable official ID remains conservative.
        protected=[m for m in candidates if official or m.get('home_score') is None or m.get('away_score') is None]
        def describe(m):
            return {'home':m['home'],'away':m['away'],'idp':m.get('idp','')}
        annotated.append({**n,'association':'official_id' if len(exact)==1 else 'round_scope',
                          'candidates':[describe(m) for m in candidates],
                          'held_candidates':[describe(m) for m in protected],
                          'played_excluded':len(candidates)-len(protected)})
        for m in protected:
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


NOTICE_TITLE=re.compile(r'^⚠️ (?:SUSPENDIDO|APLAZADO|CANCELADO|AVISO FMP) · ')
NOTICE_LINE='Aviso oficial FMP: '

def confirmed_notice_updates(cfg,pairs,events,deferred,annotated):
    """Only mark an existing event when the federation explicitly links the notice to one match ID."""
    ops=[]
    for item in deferred:
        roster=[(m,t) for m,t in pairs if fixture(t['season_id'],m)==item['fixture'] and str(t['team_id'])==str(item['team_id'])]
        if len(roster)!=1: continue
        m,t=roster[0]
        exact=[n for n in annotated if n['association']=='official_id' and n.get('official_match_id')==m.get('idp')
               and str(n['league_id'])==str(m['league_id']) and n['group']==m['group'] and n['round']==m['round']]
        if not exact:
            item['calendar_status']='sin asociación oficial inequívoca'
            continue
        if m.get('home_score') is not None or m.get('away_score') is not None:
            item['calendar_status']='aviso y resultado contradictorios; sin modificar'
            continue
        # A match may also be held by a round-scope notice. Do not assign those notices.
        reasons=list(dict.fromkeys(n['text'] for n in exact))
        candidates=[e for e in events if scope(e)==(str(m['league_id']),norm(t['name'])) and
                    (private(e).get('fmpFixture')==item['fixture'] or
                     (private(e).get('fmpIdp') or private(e).get('fmp_idp'))==m['idp'])]
        if len(candidates)!=1 or not candidates[0].get('etag'):
            item['calendar_status']='evento existente no verificable'
            continue
        e=candidates[0]
        old_id=private(e).get('fmpIdp') or private(e).get('fmp_idp')
        if old_id and old_id!=m['idp']:
            item['calendar_status']='identidad contradictoria'
            continue
        n=norm(' '.join(reasons))
        label='SUSPENDIDO' if 'SUSPEND' in n else 'APLAZADO' if 'APLAZ' in n or 'POSPUEST' in n or 'POSTPONED' in n else 'CANCELADO' if 'CANCEL' in n or 'ANUL' in n else 'AVISO FMP'
        desc='\n'.join(line for line in (e.get('description') or '').splitlines() if not line.startswith(NOTICE_LINE))
        b={'summary':'⚠️ '+label+' · '+NOTICE_TITLE.sub('',e.get('summary','')),
           'description':(desc+'\n' if desc else '')+NOTICE_LINE+'; '.join(reasons)}
        changed=[f for f in b if b[f]!=(e.get(f) or '')]
        item['calendar_status']='aviso confirmado; solo se actualiza estado' if changed else 'aviso confirmado; ya reflejado'
        if changed:
            source={'league_id':str(m['league_id']),'group':m['group'],'round':m['round'],'home_id':m['home_id'],
                    'away_id':m['away_id'],'team_id':t['team_id'],'fixture':item['fixture']}
            op=update_op(e,b,changed,source,cfg['timezone'])
            op['notice_status']=True
            ops.append(op)
    return ops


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
            b=patch_body(op)
            r=self.session.patch(self.url+'/'+quote(op['id'],safe=''),json=b,headers={'If-Match':op['etag']},timeout=30)
        else:
            raise ValueError('Operación no permitida')
        if r.status_code not in (200,201):
            raise RuntimeError(f'Google Calendar escritura HTTP {r.status_code}; revisar antes de reintentar')
        return r.json()['id']


