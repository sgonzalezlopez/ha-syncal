import unittest
from probe import parse_calendar

class CalendarTest(unittest.TestCase):
    def setUp(self):
        self.table=[['ROUND 1'],['28/11/2026','12:00','','','LOCAL','','VISITANTE','','6:3','','',''],
                    ['ROUND 2'],['00/00/0000','00:00','','','LOCAL','','DESCANSO 1','','','','',''],
                    ['ROUND 3'],['09/01/2027','','','','VISITANTE','','LOCAL','','','','','']]
        self.body='GRUPO A\nROUND 1\n28/11/2026 12:00\nLOCAL\nVISITANTE 6:3\nROUND 2\n00/00/0000 00:00\nLOCAL\nDESCANSO 1\nROUND 3\n09/01/2027\nVISITANTE\nLOCAL'

    def test_calendar(self):
        rows=parse_calendar([self.table],self.body,'42')
        self.assertEqual(len(rows),3)
        self.assertEqual(rows[0]['home_score'],6)
        self.assertTrue(rows[1]['bye'])
        self.assertIsNone(rows[1]['date'])
        self.assertIsNone(rows[2]['time'])
        self.assertIsNone(rows[2]['away_score'])
        self.assertEqual(rows[2]['idp'],'')

    def test_suspension_notice(self):
        self.table.insert(2,['SUSPENDIDO LLUVIA'])
        body=self.body.replace('VISITANTE 6:3','VISITANTE 6:3\nSUSPENDIDO LLUVIA')
        notices=[]
        rows=parse_calendar([self.table],body,'42',notices)
        self.assertEqual(len(rows),3)
        self.assertEqual(notices,[{'league_id':'42','round':1,'text':'SUSPENDIDO LLUVIA',
                                   'after_match_in_group':1,'group':'GRUPO A'}])

    def test_unknown_row(self):
        self.table.insert(2,['FILA DESCONOCIDA'])
        with self.assertRaises(ValueError):
            parse_calendar([self.table],self.body,'42')

    def test_missing_table(self):
        with self.assertRaises(ValueError):
            parse_calendar([self.table],self.body+'\nROUND 4','42')

    def test_mismatch(self):
        with self.assertRaises(ValueError):
            parse_calendar([self.table],self.body.replace('6:3','7:3'),'42')

class AgendaTest(unittest.TestCase):
    def setUp(self):
        from probe import parse_agenda
        self.snap={'competition':'hp-42','club':'','venue':'','search':'','period':['Whole season'],
            'count':'1 match','cards':[{'href':'https://www.hockeypatines.fmp.es/?liga=42&vista=calendar&filtro=1',
            'group':'GRUPO A','home':'LOCAL','away':'VISITANTE','day':'Saturday, 16 January 2027',
            'time':'15:30','location':'PISTA MUNICIPAL'}]}
        self.agenda=parse_agenda(self.snap,'42')
        self.m={'league_id':'42','group':'GRUPO A','home':'LOCAL','away':'VISITANTE',
            'date':'2027-01-16','time':'15:30','home_score':None,'away_score':None}
    def test_date_languages(self):
        from probe import agenda_date
        self.assertEqual(agenda_date('SÁBADO, 16 DE ENERO DE 2027'),'2027-01-16')
        self.assertEqual(agenda_date('Saturday, 16 January 2027'),'2027-01-16')
    def test_complete_source(self):
        from probe import parse_agenda
        self.snap['count']='2 matches'
        with self.assertRaises(ValueError): parse_agenda(self.snap,'42')
    def test_wrong_league(self):
        from probe import parse_agenda
        self.snap['cards'][0]['href']=self.snap['cards'][0]['href'].replace('liga=42','liga=43')
        with self.assertRaises(ValueError): parse_agenda(self.snap,'42')
    def test_unique_match_and_preserve_fields(self):
        from probe import enrich_venues
        old=self.m.copy()
        stats=enrich_venues([self.m],self.agenda,'2026-12-21')
        self.assertEqual(stats['locations'],1)
        self.assertEqual(self.m['location'],'PISTA MUNICIPAL')
        self.assertTrue(all(self.m[k]==v for k,v in old.items()))
    def test_duplicate_primary_or_secondary(self):
        from probe import enrich_venues
        self.assertEqual(enrich_venues([self.m,self.m.copy()],self.agenda,'2026-12-21')['ambiguous'],1)
        self.assertEqual(enrich_venues([self.m],self.agenda*2,'2026-12-21')['ambiguous'],2)
        self.assertNotIn('location',self.m)
    def test_inconsistent_fixture(self):
        from probe import enrich_venues
        for changes in ({'date':'2027-01-23'},{'time':'16:00'},{'group':'GRUPO B'},{'home':'VISITANTE','away':'LOCAL'},{'league_id':'43'}):
            m=dict(self.m,**changes)
            self.assertEqual(enrich_venues([m],self.agenda,'2026-12-21')['locations'],0)
            self.assertNotIn('location',m)
    def test_missing_time_and_empty_location(self):
        from probe import enrich_venues,parse_agenda
        self.m['time']=None
        self.snap['cards'][0]['time']='--:--'
        a=parse_agenda(self.snap,'42')
        self.assertEqual(enrich_venues([self.m],a,'2026-12-21')['locations'],1)
        self.m['location']='EXISTENTE'
        a[0]['location']=''
        self.assertEqual(enrich_venues([self.m],a,'2026-12-21')['without_location'],1)
        self.assertEqual(self.m['location'],'EXISTENTE')
    def test_past_and_played_not_enriched(self):
        from probe import enrich_venues
        self.assertEqual(enrich_venues([self.m],self.agenda,'2027-01-17')['locations'],0)
        self.m.update(home_score=3,away_score=1)
        self.assertEqual(enrich_venues([self.m],self.agenda,'2026-12-21')['locations'],0)

if __name__=='__main__':
    unittest.main()
