"""The user prefers name/price/link and at most five lines per result."""
import unittest
from notifications import compact_alert,notification_body
class CompactAlerts(unittest.TestCase):
 def row(self,**kw):
  r=dict(id='skelbiu:900001',marketplace='skelbiu',title='Skyzone SKY04X Pro FPV goggles',asking_eur=450,price=450,currency='EUR',availability='UNKNOWN',url='https://www.skelbiu.lt/skelbimai/synthetic-900001.html',product_type='fpv_goggles');r.update(kw);return r
 def test_goggles_five_lines(self):
  text=compact_alert(self.row(),'NEW_UNVERIFIED_CANDIDATE');self.assertEqual(len(text.splitlines()),5);self.assertIn('450.00',text);self.assertIn('Skyzone',text);self.assertIn(self.row()['url'],text)
 def test_pc_four_lines(self):
  text=compact_alert(self.row(product_type='mini_pc',title='Mini PC N100 12GB',cpu='N100'),'NEW_UNVERIFIED_CANDIDATE');self.assertEqual(len(text.splitlines()),4);self.assertIn('Mini PC N100',text)
 def test_multiline_titles_cannot_expand_message(self):self.assertEqual(len(compact_alert(self.row(title='Skyzone\n\nSKY04X\nPro'),'NEW_UNVERIFIED_CANDIDATE').splitlines()),5)
 def test_multiple_items_each_at_most_five_lines(self):
  body=notification_body('long local diagnostics',[(self.row(),'NEW_UNVERIFIED_CANDIDATE',None)]*7);self.assertEqual(len(body.split('\n\n')),7);self.assertTrue(all(len(item.splitlines())<=5 for item in body.split('\n\n')))
 def test_unknown_availability_is_explicit(self):self.assertIn('availability unverified',compact_alert(self.row(),'NEW_UNVERIFIED_CANDIDATE'))
 def test_known_sold_status_is_not_invented_available(self):self.assertIn('sold',compact_alert(self.row(availability='SOLD'),'PRICE_DROP'))
 def test_currency_fallback(self):self.assertIn('PLN 899.00',compact_alert(self.row(asking_eur=None,price=899,currency='PLN'),'NEW_UNVERIFIED_CANDIDATE'))
 def test_missing_price_not_zero(self):self.assertIn('Price not stated',compact_alert(self.row(asking_eur=None,price=None),'NEW_UNVERIFIED_CANDIDATE'))
 def test_no_diagnostics_in_item_body(self):
  report='Source skelbiu: ACCESS_BLOCKED\nLong CPU, RAM and delivered-cost diagnostics';text=notification_body(report,[(self.row(),'NEW_UNVERIFIED_CANDIDATE',None)]);self.assertNotIn('ACCESS_BLOCKED',text);self.assertNotIn('diagnostics',text);self.assertIn('diagnostics',report)
 def test_drop_event_is_compact(self):
  text=compact_alert(self.row(),'DISPLAY_PRICE_DECREASE_UNVERIFIED');self.assertIn('Displayed price down',text);self.assertLessEqual(len(text.splitlines()),5)
 def test_long_title_bounded(self):self.assertLessEqual(len(compact_alert(self.row(title='Skyzone '*100),'NEW_UNVERIFIED_CANDIDATE').splitlines()[0]),100)
