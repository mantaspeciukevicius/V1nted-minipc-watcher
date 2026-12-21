import sqlite3, unittest
import tracking
from telegram_menu import authorized_command
from browser_source import candidate_hint
from product_policy import assess
import time

class TrackingTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:')
        self.c.execute('CREATE TABLE app_settings(key TEXT PRIMARY KEY,value TEXT)')
        self.token=tracking.CURRENT.set(tracking.load(self.c))
    def tearDown(self):
        tracking.CURRENT.reset(self.token)
        self.c.close()
    def apply(self,command,arg):
        reply=tracking.edit(self.c,command,arg)
        tracking.CURRENT.set(tracking.load(self.c))
        return reply
    def test_add_and_remove_update_queries_and_candidates(self):
        self.assertIn('Saved',self.apply('add','DJI RC-2'))
        self.assertEqual(tracking.queries(['N100'])[:-1],['dji rc 2','Mobula6','Mobula7','N100','Air65'])
        self.assertTrue(candidate_hint('Used DJI RC-2'))
        self.assertFalse(candidate_hint('Used DJI RC 20'))
        self.apply('remove','DJI RC 2')
        self.assertFalse(candidate_hint('Used DJI RC-2'))
    def test_duplicate_and_maximum_queries(self):
        for phrase in ['radio master','RADIO MASTER','good monitor','third watch']:self.apply('add',phrase)
        self.assertEqual(tracking.current()['terms'],['radio master','good monitor'])
    def test_toggles_preserve_other_queries(self):
        self.apply('settings','pcs off')
        self.assertEqual(tracking.queries(['N100'],['skyzone'])[:-1],['skyzone','Mobula6','Mobula7','Air65'])
        self.assertFalse(candidate_hint('Mini PC N100'))
    def test_skyzone_ceiling_is_independent(self):
        self.apply('settings','skyzone_max 250')
        row=dict(product_type='fpv_goggles',classification='VERIFIED_MATCH',asking_eur=260)
        from unittest.mock import patch
        with patch('product_policy.settings',return_value={'enabled':True}):
            self.assertEqual(assess(row)['deal_state'],'ABOVE_PRODUCT_TARGET')
        self.assertEqual(assess(dict(cpu='N100',classification='VERIFIED_MATCH',asking_eur=119))['deal_state'],'WITHIN_CPU_TARGET')
    def test_owner_arguments_reach_handler(self):
        msg={'message':{'chat':{'id':42,'type':'private'},'from':{'id':42},'date':int(time.time()),'text':'/add DJI RC-2'}}
        self.assertEqual(authorized_command(msg,42,'tracker'),'add DJI RC-2')
        self.assertIsNone(authorized_command(msg,44,'tracker'))
