"""Independent local watchdog, diagnostic retention and MQTT discovery."""
import json
import os
import re
import shutil
from datetime import datetime, timezone

STALE_SECONDS=24*3600
RETRY_SECONDS=15*60


def timestamp(value):
    if not value: return None
    try: return datetime.fromisoformat(value).timestamp()
    except (ValueError,TypeError): return None


def iso(value):
    return datetime.fromtimestamp(value,timezone.utc).isoformat() if value is not None else None


def watchdog_state(state,last_success,now):
    """Keep the most recent real success even if it ages out of bounded history."""
    out=dict(state)
    last=max((x for x in (timestamp(last_success),timestamp(out.get('last_success'))) if x is not None),default=None)
    if last is not None:
        out['last_success']=iso(last)
    out.setdefault('baseline',now)
    reference=last if last is not None else out['baseline']
    if out.get('reference')!=reference:
        out.update(reference=reference,alerted=False,last_attempt=None)
    return out, max(0,now-reference), last


def alert_due(state,age,now):
    return age>=STALE_SECONDS and not state.get('alerted') and (state.get('last_attempt') is None or now-state['last_attempt']>=RETRY_SECONDS)


def clean_diagnostics(root,now,days=30,limit=100,active=None):
    """Only remove recognized run folders; keep active and newest diagnostic."""
    if root.is_symlink() or not root.is_dir(): return 0
    dirs=[]
    for p in root.iterdir():
        if re.fullmatch(r'[0-9a-f]{32}',p.name) and not p.is_symlink() and p.is_dir():
            dirs.append((p.stat().st_mtime,p))
    dirs.sort(key=lambda x:x[0],reverse=True)
    removed=0
    for index,(mtime,p) in enumerate(dirs):
        if index==0 or p.name==active: continue
        if index>=limit or now-mtime>days*86400:
            shutil.rmtree(p);removed+=1
    return removed


# Stable entity IDs, independent of the visible device name or language.
SENSORS={
    'status':('sensor','Estado',{'icon':'mdi:hockey-sticks'}),
    'last_success':('sensor','Última sincronización correcta',{'device_class':'timestamp'}),
    'next_run':('sensor','Próxima sincronización',{'device_class':'timestamp'}),
    'hours_since_success':('sensor','Horas sin sincronizar',{'device_class':'duration','unit_of_measurement':'h'}),
    'followed_matches':('sensor','Partidos seguidos',{'icon':'mdi:hockey-puck'}),
    'applied_changes':('sensor','Cambios aplicados',{'icon':'mdi:calendar-sync'}),
    'duration':('sensor','Duración última sincronización',{'device_class':'duration','unit_of_measurement':'s'}),
    'last_result':('sensor','Resultado última sincronización',{'icon':'mdi:clipboard-check-outline'}),
    'running':('binary_sensor','En ejecución',{'icon':'mdi:sync'}),
    'stale':('binary_sensor','Más de 24 horas sin sincronizar',{'device_class':'problem'}),
    'schedule_enabled':('binary_sensor','Programación activa',{'icon':'mdi:calendar-clock'}),
    'last_cleanup':('sensor','Última limpieza',{'device_class':'timestamp'}),
    'cleaned_files':('sensor','Diagnósticos eliminados',{'icon':'mdi:folder-remove-outline'}),
}
BASE='hockey_sync'
AVAIL=BASE+'/availability'


def discovery():
    for key,(domain,name,extra) in SENSORS.items():
        ident=BASE+'_'+key
        yield f'homeassistant/{domain}/{BASE}/{key}/config',dict(name=name,unique_id=ident,
            default_entity_id=domain+'.'+ident,state_topic=f'{BASE}/state/{key}',availability_topic=AVAIL,
            expire_after=180,device={'identifiers':[BASE+'_fmp_scraper'],'name':'Hockey Sync','manufacturer':'Hockey Sync'},**extra)


def payload(value):
    if isinstance(value,bool): return 'ON' if value else 'OFF'
    return 'None' if value is None else str(value)


class NativeMQTT:
    def __init__(self): self.client=None
    @property
    def connected(self): return bool(self.client and self.client.is_connected())
    def _on_connect(self,client,userdata,flags,rc):
        if rc==0:
            for topic,config in discovery(): client.publish(topic,json.dumps(config,ensure_ascii=False),qos=1,retain=True)
            client.publish(AVAIL,'online',qos=1,retain=True)
    def start(self):
        if self.client: return
        import requests
        import paho.mqtt.client as mqtt
        token=os.environ.get('SUPERVISOR_TOKEN')
        if not token: return
        response=requests.get('http://supervisor/services/mqtt',headers={'Authorization':'Bearer '+token},timeout=5,allow_redirects=False)
        response.raise_for_status();info=response.json()['data']
        if info.get('protocol','3.1.1') not in ('3.1','3.1.1'): raise ValueError('Protocolo MQTT no compatible')
        client=mqtt.Client(client_id=BASE+'_fmp_scraper',protocol=mqtt.MQTTv31 if info.get('protocol')=='3.1' else mqtt.MQTTv311)
        if info.get('username'): client.username_pw_set(info['username'],info.get('password'))
        if info.get('ssl'): client.tls_set()
        client.will_set(AVAIL,'offline',qos=1,retain=True)
        client.on_connect=self._on_connect
        client.reconnect_delay_set(min_delay=2,max_delay=60)
        client.connect_async(info['host'],int(info['port']),keepalive=30)
        client.loop_start();self.client=client
    def publish(self,values):
        if not self.connected: return
        for key in SENSORS: self.client.publish(f'{BASE}/state/{key}',payload(values.get(key)),qos=0,retain=False)
