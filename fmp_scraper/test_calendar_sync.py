import unittest
from datetime import date
from calendar_sync import event_body, plan, private, fixture, default_prefix
from probe import attach_ids, parse_calendar

class TestCalendar(unittest.TestCase):
    def setUp(self):
        self.m={'league_id':'42','round':1,'group':'','home':'LOCAL','away':'VISITANTE','home_id':'1','away_id':'2','date':date.today().isoformat(),'time':None,'home_score':None,'away_score':None,'idp':''}
        self.t={'season_id':'41','team_id':'1','name':'LOCAL','prefix':'🏒 '}
        self.cfg={'timezone':'Europe/Madrid','duration_min':90,'reminder_min':30,'pending_color':'6','calendar_id':'test'}
    def test_new_and_idempotent(self):
        ops,w=plan(self.cfg,[(self.m,self.t)],[])
        self.assertEqual(len(ops),1);self.assertEqual(w,[])
        e=ops[0]['body']; self.assertIn('date',e['start']); self.assertEqual(private(e)['fmpFixture'],fixture('41',self.m))
        ops,w=plan(self.cfg,[(self.m,self.t)],[e])
        self.assertEqual(ops,[]);self.assertEqual(w,[])
    def test_existing_time_changed(self):
        e=event_body(self.m,self.t,self.cfg);e.update(id='existing',etag='tag')
        self.m['time']='15:30'
        ops,w=plan(self.cfg,[(self.m,self.t)],[e])
        self.assertEqual(w,[]);self.assertEqual(ops[0]['action'],'update')
        self.assertEqual(ops[0]['id'],'existing');self.assertIn('start',ops[0]['fields'])
    def test_location_create_change_and_idempotence(self):
        self.m['location']='PISTA MUNICIPAL'
        ops,w=plan(self.cfg,[(self.m,self.t)],[])
        self.assertEqual(ops[0]['body']['location'],'PISTA MUNICIPAL')
        e=dict(ops[0]['body'],id='existing',etag='tag')
        self.assertEqual(plan(self.cfg,[(self.m,self.t)],[e]),([],[]))
        self.m['location']='OTRA PISTA'
        ops,w=plan(self.cfg,[(self.m,self.t)],[e])
        self.assertEqual(ops[0]['fields'],['location'])
        self.assertEqual(ops[0]['before']['location'],'PISTA MUNICIPAL')
        self.assertEqual(ops[0]['after']['location'],'OTRA PISTA')
    def test_missing_location_preserved(self):
        e=event_body(self.m,self.t,self.cfg);e.update(id='existing',etag='tag',location='PISTA EXISTENTE')
        self.assertEqual(plan(self.cfg,[(self.m,self.t)],[e]),([],[]))
        self.m['time']='15:30'
        ops,w=plan(self.cfg,[(self.m,self.t)],[e])
        self.assertNotIn('location',ops[0]['body'])
        self.assertEqual(ops[0]['after']['location'],'PISTA EXISTENTE')
    def test_duplicate_blocked(self):
        e=event_body(self.m,self.t,self.cfg)
        ops,w=plan(self.cfg,[(self.m,self.t)],[dict(e,id='one'),dict(e,id='two')])
        self.assertEqual(ops,[]);self.assertTrue(w)
    def test_other_league_ignored(self):
        e=event_body(self.m,self.t,self.cfg);private(e)['fmpLiga']='999';e['id']='other'
        ops,w=plan(self.cfg,[(self.m,self.t)],[e]);self.assertEqual(len(ops),1);self.assertEqual(ops[0]['action'],'create')
    def test_legacy_unmatched_blocks_create(self):
        e=event_body(self.m,self.t,self.cfg);private(e)['fmpFixture']='different';e.update(id='existing',summary='Otro partido')
        ops,w=plan(self.cfg,[(self.m,self.t)],[e]);self.assertEqual(ops,[]);self.assertTrue(w)
    def test_team_ids(self):
        self.m.pop('home_id');self.m.pop('away_id');self.m['bye']=False
        attach_ids([self.m],{'teams':[{'id':'1','name':'LOCAL'},{'id':'2','name':'VISITANTE'}]})
        self.assertEqual((self.m['home_id'],self.m['away_id']),('1','2'))
    def test_selector_not_phase(self):
        rows=[['ROUND 1'],['28/11/2026','12:00','','','LOCAL','','VISITANTE','','6:3','','','']]
        matches=parse_calendar([rows],'VET\nROUND 1\n28/11/2026 12:00\nLOCAL\nVISITANTE 6:3','42',team_labels=['VET'])
        self.assertEqual(matches[0]['group'],'')

    def test_league_and_team_identity(self):
        from run import select_pairs
        target={'league_id':'42','team_id':'1','name':'LOCAL'}
        other=dict(self.m,league_id='99')
        same_name_other_id=dict(self.m,home_id='9')
        result=select_pairs([self.m,other,same_name_other_id],[target],'42')
        self.assertEqual(len(result),1)
        self.assertEqual(result[0][0],self.m)


    def test_default_prefixes(self):
        self.assertEqual(default_prefix('CTO AUT JÚNIOR'), '🏒 Jun: ')
        self.assertEqual(default_prefix('2ª AUTONÓMICA MASCULINA'), '🏒 2 Aut.: ')
        self.assertEqual(default_prefix('1ª AUTONÓMICA FEMENINA'), '🏒 1 Aut. Fem.: ')
        self.assertEqual(default_prefix('CTO AUT PREBENJAMÍN XS'), '🏒 Preben. XS: ')
        self.assertEqual(default_prefix('CTO AUT ALEVÍN - 2ª DIVISIÓN'), '🏒 Alev. 2ª: ')
        self.assertEqual(default_prefix('CTO AUT SUB-13 FEMENINO'), '🏒 Sub-13 Fem.: ')

    def test_prefix_space(self):
        self.t['prefix']='🏒 Jun:'
        self.assertIn('Jun: LOCAL',event_body(self.m,self.t,self.cfg)['summary'])
        self.t['prefix']=''
        self.assertNotIn('🏒',event_body(self.m,self.t,self.cfg)['summary'])


    def test_notice_holds_only_affected_round(self):
        from calendar_sync import notice_partition
        another=dict(self.m,round=2,home_id='1',away_id='3',away='OTRO')
        other_league=dict(self.m,league_id='99')
        other_team=dict(self.t,league_id='99')
        pairs=[(self.m,self.t),(another,self.t),(other_league,other_team)]
        ops,w=plan(self.cfg,pairs,[])
        notice={'league_id':'42','group':'','round':1,'text':'SUSPENDIDO LLUVIA'}
        safe,held,annotated=notice_partition(ops,pairs,[self.m,another,other_league],[notice])
        self.assertEqual(len(safe),2)
        self.assertEqual(len(held),1)
        self.assertEqual(held[0]['title'],'LOCAL – VISITANTE')
        self.assertEqual(annotated[0]['association'],'round_scope')

    def test_notice_id_confines_to_exact_fixture(self):
        from calendar_sync import notice_partition
        published=dict(self.m,idp='123')
        other=dict(self.m,home_id='3',away_id='4',home='OTRO',away='EQUIPO',idp='124')
        pairs=[(published,self.t)]
        ops,w=plan(self.cfg,pairs,[])
        notice={'league_id':'42','group':'','round':1,'text':'SUSPENDIDO LLUVIA','official_match_id':'124'}
        safe,held,annotated=notice_partition(ops,pairs,[published,other],[notice])
        self.assertEqual(len(safe),1)
        self.assertEqual(held,[])
        self.assertEqual(annotated[0]['association'],'official_id')
        self.assertEqual(annotated[0]['candidates'][0]['home'],'OTRO')

    def test_notice_unknown_scope_blocks(self):
        from calendar_sync import notice_partition
        with self.assertRaises(ValueError):
            notice_partition([],[],[self.m],[{'league_id':'42','group':'','round':9,'text':'APLAZADO'}])
