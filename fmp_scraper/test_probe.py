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

if __name__=='__main__':
    unittest.main()
