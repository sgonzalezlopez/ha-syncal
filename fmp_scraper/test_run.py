import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path
import run

class TestRuntime(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.data=Path(self.temp.name)
        self.data_patch=patch.object(run,'DATA',self.data);self.data_patch.start()
        self.state_patch=patch.object(run,'STATE',{'running':False,'next_run':None,'current':None,'recovery_warning':''});self.state_patch.start()
    def tearDown(self):
        self.state_patch.stop();self.data_patch.stop();self.temp.cleanup()
    def save(self,name,value):
        run.write_private(self.data/name,value)
    def test_schedule_disabled(self):
        run.restore_schedule()
        self.assertIsNone(run.STATE['next_run'])
    def test_schedule_resume(self):
        self.save('settings.json',{'schedule_enabled':True,'interval_minutes':120})
        run.schedule_next();due=run.STATE['next_run']
        run.STATE['next_run']=None
        run.restore_schedule()
        self.assertEqual(run.STATE['next_run'],due)
    def test_overdue_resume_once(self):
        self.save('settings.json',{'schedule_enabled':True,'interval_minutes':120})
        self.save('schedule.json',{'next_run':time.time()-1000,'interval_minutes':120})
        run.restore_schedule()
        self.assertGreater(run.STATE['next_run'],time.time())
        self.assertLess(run.STATE['next_run'],time.time()+6)
    def test_uncertain_write_pauses(self):
        self.save('settings.json',{'schedule_enabled':True,'writes_enabled':True,'interval_minutes':120})
        self.save('write-in-progress.json',{'run_id':'unfinished'})
        run.restore_schedule()
        self.assertFalse(run.cfg()['schedule_enabled']);self.assertFalse(run.cfg()['writes_enabled'])
        self.assertTrue(run.STATE['recovery_warning']);self.assertIsNone(run.STATE['next_run'])
    def test_finished_write_not_paused(self):
        self.save('settings.json',{'schedule_enabled':True,'writes_enabled':True})
        self.save('write-in-progress.json',{'run_id':'finished'})
        self.save('history.json',[{'id':'finished','finished':run.now(),'status':'complete','kind':'sync'}])
        run.restore_schedule()
        self.assertTrue(run.cfg()['schedule_enabled'])
    def test_reject_concurrent_run(self):
        run.STATE['running']=True
        with self.assertRaises(ValueError): run.launch('catalog')
    def test_telegram_only_delta(self):
        row={'fixture':'abc','team_id':'42','reasons':['SUSPENDIDO']}
        r={'status':'partial','kind':'sync','applied':[],'deferred':[row]}
        self.assertTrue(run.should_notify(r,{'notify_mode':'changes'},{}))
        self.assertFalse(run.should_notify(r,{'notify_mode':'changes'},r))
        self.assertTrue(run.should_notify(dict(r,deferred=[]),{'notify_mode':'changes'},r))
    def test_telegram_chunks_keep_all(self):
        lines=['🏒'*3000,'fin']
        chunks=run.telegram_chunks(lines)
        self.assertTrue(all(len(c.encode('utf-16-le'))//2<=3500 for c in chunks))
        self.assertEqual(''.join(chunks).replace('\n',''),''.join(lines))
    def test_telegram_all_operations_and_only_actual_fields(self):
        ops=[{'action':'update','fields':['location'],'before':{'title':'PARTIDO','when':'2027-01-16T14:30:00Z','location':''},
              'after':{'title':f'PARTIDO {i}','when':'2027-01-16T15:30:00+01:00','location':'PISTA'}} for i in range(29)]
        r={'status':'complete','kind':'sync','leagues':[],'matches':29,'followed':29,'applied':ops,'error':''}
        text='\n'.join(run.telegram_lines(r,{'timezone':'Europe/Madrid'},{}))
        self.assertIn('PARTIDO 28',text)
        self.assertNotIn('Fecha / hora:',text)
        self.assertEqual(text.count('Pista: Sin ubicación → PISTA'),29)
    def test_timezone_format(self):
        self.assertEqual(run.format_when('2027-01-16T14:30:00Z','Europe/Madrid'),'16/01/2027 15:30')
        self.assertEqual(run.format_when('2027-01-16','Europe/Madrid'),'16/01/2027 (día completo)')
