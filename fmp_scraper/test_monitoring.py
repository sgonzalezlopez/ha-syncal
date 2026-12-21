import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import monitoring as m
import run

class MonitorTests(unittest.TestCase):
    def test_exact_threshold(self):
        state,age,_=m.watchdog_state({},None,1000)
        state,age,_=m.watchdog_state(state,None,1000+86400)
        self.assertTrue(m.alert_due(state,age,87400))
        self.assertFalse(m.alert_due(state,age-1,87399))
    def test_restart_no_duplicate(self):
        state,age,_=m.watchdog_state({},m.iso(1000),90000)
        state['alerted']=True
        state,age,_=m.watchdog_state(state,None,100000)
        self.assertFalse(m.alert_due(state,age,100000))
        self.assertEqual(state['last_success'],m.iso(1000))
    def test_success_resets(self):
        state,_,_=m.watchdog_state({},m.iso(1000),100000)
        state.update(alerted=True,last_attempt=100000)
        state,age,_=m.watchdog_state(state,m.iso(100001),100002)
        self.assertEqual(age,1)
        self.assertFalse(state['alerted'])
        self.assertIsNone(state['last_attempt'])
    def test_retry_cooldown(self):
        state,age,_=m.watchdog_state({},m.iso(1000),90000)
        state['last_attempt']=90000
        self.assertFalse(m.alert_due(state,age,90899))
        self.assertTrue(m.alert_due(state,age,90900))
    def test_cleanup_safe(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'diagnostics'; root.mkdir()
            now=time.time()
            for i,age in [(0,40),(1,50),(2,0)]:
                p=root/f'{i:032x}';p.mkdir();(p/'out.json').write_text('{}')
                os.utime(p,(now-age*86400,now-age*86400))
            unknown=root/'manual';unknown.mkdir()
            secret=Path(d)/'google.json';secret.write_text('secret')
            (root/('f'*32)).symlink_to(unknown,target_is_directory=True)
            self.assertEqual(m.clean_diagnostics(root,now,active=f'{1:032x}'),1)
            self.assertTrue(secret.exists() and unknown.exists() and (root/('f'*32)).is_symlink())
            self.assertTrue((root/f'{1:032x}').exists() and (root/f'{2:032x}').exists())
    def test_cleanup_count(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for i in range(5): (root/f'{i:032x}').mkdir()
            self.assertEqual(m.clean_diagnostics(root,time.time(),limit=3),2)
    def test_discovery_unique_ids_and_expiry(self):
        items=list(m.discovery());self.assertEqual(len(items),13)
        self.assertEqual(len({x[1]['unique_id'] for x in items}),13)
        for t,c in items:
            self.assertTrue(t.startswith('homeassistant/'))
            self.assertEqual(c['expire_after'],180)
            self.assertEqual(c['availability_topic'],m.AVAIL)
        self.assertEqual(m.payload(False),'OFF')
        self.assertEqual(m.payload(None),'None')
    def test_preview_not_success(self):
        with tempfile.TemporaryDirectory() as d,patch.object(run,'DATA',Path(d)):
            run.write_private(Path(d)/'history.json',[{'kind':'preview','status':'complete','finished':m.iso(time.time())}])
            self.assertIsNone(run.health()['last_success'])
    def test_maintenance_persists_alert(self):
        with tempfile.TemporaryDirectory() as d,patch.object(run,'DATA',Path(d)),patch.object(run.MQTT,'start'),patch.object(run.MQTT,'publish'),patch.object(run,'send_stale_alert',return_value=True) as send:
            run.write_private(Path(d)/'history.json',[{'kind':'sync','status':'complete','finished':m.iso(time.time()-90000)}])
            run.maintenance_once();run.maintenance_once()
            self.assertEqual(send.call_count,1)
            self.assertTrue(run.health()['alerted'])

if __name__=='__main__': unittest.main()
