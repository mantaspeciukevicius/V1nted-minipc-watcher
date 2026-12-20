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
        reply = manual_check_reply(lambda: {
            'outcome': 'PARTIAL_CHECK', 'new_candidates': 0,
            'recent_matches': 3, 'confirmed_available': 1,
        })
        self.assertIn('New candidates found: 0', reply)
        self.assertIn('Recent matches: 3 (1 confirmed available)', reply)
        self.assertIn('Scan status: partial check', reply)

    def test_worker_starts_first_check_and_handles_repeat(self):
        from telegram_menu import worker

        class EndPolling(BaseException):
            pass

        updates = [
            dict(self.message(text='/check'), update_id=1),
            dict(self.message(text='/check'), update_id=2),
        ]
        with patch.dict('os.environ', {
            'ENABLE_TELEGRAM': 'true', 'TELEGRAM_CHAT_ID': '42',
            'TELEGRAM_BOT_TOKEN': 'test-token',
        }), patch('telegram_menu.register', return_value='WatchBot'), \
             patch('telegram_menu.api', side_effect=[updates, EndPolling]), \
             patch('telegram_menu.Thread') as thread, \
             patch('telegram_menu.send_reply') as reply:
            thread.return_value.is_alive.return_value = True
            with self.assertRaises(EndPolling):
                worker(None, None, lambda: {'outcome': 'AUTHORIZED_BROWSER_CHECK'})

        thread.return_value.start.assert_called_once_with()
        self.assertEqual([call.args[1] for call in reply.call_args_list], [
            'Running a marketplace check now.',
            'A manual check is already running.',
        ])
