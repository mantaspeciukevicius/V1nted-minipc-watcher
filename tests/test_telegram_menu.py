import time
import unittest
from unittest.mock import patch
from telegram_menu import authorized_command, register

class MenuTests(unittest.TestCase):
    def message(self, **kw):
        return {'message':dict({'chat':{'id':42,'type':'private'},'from':{'id':42},'date':int(time.time()),'text':'/goggles@WatchBot'},**kw)}
    def test_owner_command(self):
        self.assertEqual(authorized_command(self.message(),42,'watchbot'),'goggles')
    def test_other_sender_group_misdirected_or_old_ignored(self):
        for changes in [{'from':{'id':43}}, {'chat':{'id':42,'type':'group'}},
                        {'text':'/goggles@OtherBot'}, {'date':1}, {'text':'/restart'}]:
            with self.subTest(changes=changes):
                self.assertIsNone(authorized_command(self.message(**changes),42,'watchbot'))
    def test_menu_scoped_to_private_chat(self):
        with patch('telegram_menu.api',side_effect=[{}, {'username':'WatchBot'}, True, True, {'type':'commands'}]) as call:
            self.assertEqual(register(42),'WatchBot')
        self.assertEqual(call.call_args_list[2].kwargs['scope'],{'type':'chat','chat_id':42})
        self.assertEqual(call.call_args_list[3].kwargs['chat_id'],42)
    def test_existing_webhook_left_alone(self):
        with patch('telegram_menu.api',return_value={'url':'existing'}) as call:
            with self.assertRaises(RuntimeError):register(42)
        call.assert_called_once_with('getWebhookInfo')

    def test_on_demand_check_authorized_and_reports_busy(self):
        from telegram_menu import manual_check_reply
        self.assertEqual(authorized_command(self.message(text='/check'), 42, 'WatchBot'), 'check')
        self.assertEqual(manual_check_reply(lambda: {'state': 'BUSY'}), 'A marketplace check is already running.')
        self.assertIn('partial check', manual_check_reply(lambda: {'outcome': 'PARTIAL_CHECK'}))
