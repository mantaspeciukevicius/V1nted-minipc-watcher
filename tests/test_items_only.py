"""Notification preference regressions; no real messages or live navigation."""
import contextlib,io,json,os,tempfile,unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
import monitor as m
class ItemsOnly(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.old=m.ROOT;m.ROOT=Path(self.tmp.name)
  self.env=patch.dict(os.environ,{'NOTIFY_MODE':'deals_only','ENABLE_TELEGRAM':'false','DATABASE_PATH':str(m.ROOT/'state.sqlite')});self.env.start();self.c=m.db()
 def tearDown(self):self.c.close();self.env.stop();m.ROOT=self.old;self.tmp.cleanup()
 def test_no_daily_event_in_schedule(self):
  _,check,summary=m.next_event(datetime(2026,12,15,18,30,tzinfo=m.zone()));self.assertTrue(check);self.assertFalse(summary)
 def test_no_daily_outbox_or_report(self):
  self.assertEqual(m.daily_summary(self.c,datetime(2026,12,15,19,tzinfo=m.zone()))['state'],'DISABLED');self.assertEqual(self.c.execute('select count(*) from outbox').fetchone()[0],0);self.assertEqual(self.c.execute('select count(*) from search_runs').fetchone()[0],0)
 def test_preview_remains_available(self):self.assertIn('body',m.daily_summary(self.c,datetime(2026,12,15,19,tzinfo=m.zone()),preview=True))
 def test_health_incidents_stay_local(self):
  bad={'source':'authorized_browser','state':'ACCESS_BLOCKED','search_term':'N100'}
  with patch.object(m,'sources',return_value=([],[bad],[])),contextlib.redirect_stdout(io.StringIO()):m.check()
  self.assertEqual(self.c.execute('select state from outbox').fetchone()[0],'LOCAL_ONLY');self.assertTrue(json.loads(self.c.execute("select value from app_settings where key='failure_watch:vinted'").fetchone()[0])['alert_open'])
 def test_item_events_still_notify(self):self.assertTrue(m.should_notify([({},'NEW_UNVERIFIED_CANDIDATE',None)]));self.assertFalse(m.should_notify([]))
 def test_status_has_no_next_daily(self):self.assertIsNone(m.status(self.c)['next_daily_report'])

 def test_pending_summary_is_not_delivered_after_switch(self):
  with patch.dict(os.environ,{'NOTIFY_MODE':'deals_and_daily'}),contextlib.redirect_stdout(io.StringIO()):m.daily_summary(self.c,datetime(2026,12,15,19,tzinfo=m.zone()))
  with patch.dict(os.environ,{'ENABLE_TELEGRAM':'true','TELEGRAM_BOT_TOKEN':'fixture','TELEGRAM_CHAT_ID':'fixture'}),patch.object(m,'urlopen') as send:m.flush(self.c);send.assert_not_called()
  self.assertEqual(self.c.execute('select state from outbox').fetchone()[0],'LOCAL_ONLY')
