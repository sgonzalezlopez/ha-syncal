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
    def test_equivalent_timezone_and_redundant_description(self):
        from calendar_sync import patch_body
        self.m['time']='15:30'
        e=event_body(self.m,self.t,self.cfg);e.update(id='existing',etag='tag')
        from datetime import datetime,timezone
        for side in ('start','end'):
            e[side]['dateTime']=datetime.fromisoformat(e[side]['dateTime']).astimezone(timezone.utc).isoformat().replace('+00:00','Z')
        e['description']=e['description'].replace('\n','\r\n')+'  '
        self.assertEqual(plan(self.cfg,[(self.m,self.t)],[e]),([],[]))
        self.m['location']='PISTA'
        ops,w=plan(self.cfg,[(self.m,self.t)],[e]);op=ops[0]
        self.assertEqual(op['fields'],['location'])
        self.assertEqual(patch_body(op),{'location':'PISTA'})
        self.assertEqual(op['before']['when'],op['after']['when'])
        self.assertEqual(op['details'][0]['after'],'PISTA')
    def test_patch_changed_day_and_time(self):
        from calendar_sync import patch_body
        e=event_body(self.m,self.t,self.cfg);e.update(id='existing',etag='tag')
        self.m['time']='15:30'
        ops,w=plan(self.cfg,[(self.m,self.t)],[e])
        patch=patch_body(ops[0])
        self.assertIsNone(patch['start']['date'])
        self.assertNotIn('extendedProperties',patch)
        self.assertNotIn('location',patch)
    def test_confirmed_notice_and_recovery(self):
        from calendar_sync import notice_partition,confirmed_notice_updates,patch_body
        self.m['idp']='123';self.m['time']='15:30'
        pairs=[(self.m,self.t)]
        e=event_body(self.m,self.t,self.cfg);e.update(id='existing',etag='tag',location='PISTA')
        notice={'league_id':'42','group':'','round':1,'text':'SUSPENDIDO LLUVIA','official_match_id':'123'}
        ops,w=plan(self.cfg,pairs,[e]);safe,held,annotated=notice_partition(ops,pairs,[self.m],[notice])
        marked=confirmed_notice_updates(self.cfg,pairs,[e],held,annotated)
        self.assertEqual(len(marked),1)
        self.assertTrue(marked[0]['after']['title'].startswith('⚠️ SUSPENDIDO'))
        patch=patch_body(marked[0])
        self.assertEqual(set(patch),{'summary','description'})
        next_event={**e,**patch}
        self.assertEqual(confirmed_notice_updates(self.cfg,pairs,[next_event],held,annotated),[])
        restored,w=plan(self.cfg,pairs,[next_event])
        self.assertEqual(restored[0]['after']['title'],e['summary'])
        self.assertEqual(restored[0]['after']['location'],'PISTA')
    def test_unassociated_notice_does_not_mark(self):
        from calendar_sync import notice_partition,confirmed_notice_updates
        self.m['idp']='123'
        e=event_body(self.m,self.t,self.cfg);e.update(id='existing',etag='tag')
        pairs=[(self.m,self.t)]
        safe,held,annotated=notice_partition([],pairs,[self.m],[{'league_id':'42','group':'','round':1,'text':'SUSPENDIDO LLUVIA'}])
        self.assertEqual(confirmed_notice_updates(self.cfg,pairs,[e],held,annotated),[])
    def test_result_change_label(self):
        e=event_body(self.m,self.t,self.cfg);e.update(id='existing',etag='tag')
        self.m.update(home_score=3,away_score=1)
        ops,w=plan(self.cfg,[(self.m,self.t)],[e])
        self.assertEqual(ops[0]['details'][0]['label'],'Resultado')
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

    def test_unassociated_notice_completed_matches_not_held(self):
        from calendar_sync import notice_partition
        played=dict(self.m,home_score=8,away_score=4,idp='123')
        pending=dict(self.m,home='OTRO',home_id='3',away='LOCAL',away_id='1',idp='124')
        pairs=[(played,self.t),(pending,self.t)]
        ops,w=plan(self.cfg,pairs,[])
        safe,held,annotated=notice_partition(ops,pairs,[played,pending],[{'league_id':'42','group':'','round':1,'text':'SUSPENDIDO LLUVIA'}])
        self.assertEqual(len(safe),1)
        self.assertIn('8–4',safe[0]['after']['title'])
        self.assertEqual(len(held),1)
        self.assertEqual(held[0]['title'],'OTRO – LOCAL')
        self.assertEqual(annotated[0]['played_excluded'],1)
        self.assertEqual(len(annotated[0]['held_candidates']),1)
    def test_generic_notice_zero_zero_is_result(self):
        from calendar_sync import notice_partition
        played=dict(self.m,home_score=0,away_score=0)
        pairs=[(played,self.t)]
        ops,w=plan(self.cfg,pairs,[])
        safe,held,annotated=notice_partition(ops,pairs,[played],[{'league_id':'42','group':'','round':1,'text':'SUSPENDIDO LLUVIA'}])
        self.assertEqual(len(safe),1)
        self.assertEqual(held,[])
    def test_explicit_notice_with_score_still_held(self):
        from calendar_sync import notice_partition,confirmed_notice_updates
        played=dict(self.m,home_score=8,away_score=4,idp='123')
        pairs=[(played,self.t)]
        e=event_body(played,self.t,self.cfg);e.update(id='existing',etag='tag')
        safe,held,annotated=notice_partition([],pairs,[played],[{'league_id':'42','group':'','round':1,'text':'SUSPENDIDO LLUVIA','official_match_id':'123'}])
        self.assertEqual(len(held),1)
        self.assertEqual(confirmed_notice_updates(self.cfg,pairs,[e],held,annotated),[])
        self.assertIn('contradictorios',held[0]['calendar_status'])
    def test_unknown_explicit_id_is_still_conservative(self):
        from calendar_sync import notice_partition
        played=dict(self.m,home_score=8,away_score=4,idp='123')
        pairs=[(played,self.t)]
        safe,held,annotated=notice_partition([],pairs,[played],[{'league_id':'42','group':'','round':1,'text':'SUSPENDIDO LLUVIA','official_match_id':'999'}])
        self.assertEqual(len(held),1)
        self.assertEqual(annotated[0]['played_excluded'],0)
    def test_notice_unknown_scope_blocks(self):
        from calendar_sync import notice_partition
        with self.assertRaises(ValueError):
            notice_partition([],[],[self.m],[{'league_id':'42','group':'','round':9,'text':'APLAZADO'}])
