"""Synthetic goggles listings; no real messages, prices or marketplace claims."""
import contextlib,io,json,os,tempfile,unittest
from datetime import datetime,timezone,timedelta
from pathlib import Path
from unittest.mock import patch
import monitor as m
from product_policy import assess,parse,candidate,search_terms,GOGGLES,settings
from detail_policy import with_history,plan,due,price_crossed,priority
from browser_source import candidate_hint
from skelbiu_source import search_plan
from notifications import format_alert
from search_quality import useful
from daily_reporting import reason,funnel

class SkyzoneTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.old=m.ROOT;m.ROOT=self.root
  self.config=self.root/'config';self.config.mkdir();self.policy=self.config/'skyzone.json';self.write_policy()
  self.env=patch.dict(os.environ,{'DATABASE_PATH':str(self.root/'watcher.sqlite'),'SKYZONE_POLICY_PATH':str(self.policy),'ENABLE_TELEGRAM':'false','NOTIFY_MODE':'deals_only','ENABLE_AUTHORIZED_DIRECT_CHECKS':'true','BUYER_MARKET':'LT','MIN_RAM_GB':'12','NEGOTIATION_MARGIN_PERCENT':'0'});self.env.start();self.c=m.db();self.at=datetime.now(timezone.utc)
 def tearDown(self):self.c.close();self.env.stop();m.ROOT=self.old;self.tmp.cleanup()
 def write_policy(self,**kw):
  p=dict(enabled=True,models=[],max_asking_eur=None,model_max_asking_eur={},search_term='skyzone');p.update(kw);self.policy.write_text(json.dumps(p))
 def row(self,ident='900001',price=450,title='Skyzone SKY04X Pro FPV goggles',description='Used FPV goggles, fully working.',source='skelbiu_detail',**kw):
  url=f'https://www.skelbiu.lt/skelbimai/skyzone-{ident}.html' if source.startswith('skelbiu') else f'https://www.vinted.lt/items/{ident}-skyzone-goggles'
  raw=dict(url=url,title=title,description=description,price=price,currency='EUR',details_confirmed=source.endswith('detail'),evidence_source='Synthetic unit fixture',observed_at=self.at.isoformat());raw.update(kw);return m.normalize(self.c,raw,source)
 def test_model_aliases(self):
  for title,expected in [('Skyzone SKY04X Pro','SKY04X PRO'),('Skyzone SKY04XPRO','SKY04X PRO'),('Skyzone04X','SKY04X'),('Skyzone 04X Pro','SKY04X PRO'),('SKY04XPro FPV goggles','SKY04X PRO'),('Sky Zone SKY 04 L FPV','SKY04L'),('Skyzone SKYO4X','SKY04X'),('Skyzone SKY02O','SKY02O'),('Skyzone SKY02S','SKY02S'),('Skyzone SKY03O','SKY03O'),('Skyzone SKY03S','SKY03S'),('Skyzone Cobra X','COBRA X'),('Skyzone CobraX','COBRA X')]:
   with self.subTest(title=title):self.assertEqual(parse(title)['goggles_model'],expected)
 def test_all_models_including_unknown_revision(self):self.assertEqual(self.row(title='Skyzone new FPV goggles')['deal_state'],'WATCH_MATCH')
 def test_no_pc_ram_requirement(self):
  r=self.row();self.assertIsNone(r['ram_gb']);self.assertIsNone(r['cpu']);self.assertEqual(r['classification'],'VERIFIED_MATCH')
 def test_no_pc_175_limit(self):self.assertEqual(self.row(price=900)['deal_state'],'WATCH_MATCH')
 def test_no_cpu_price_ceiling(self):self.assertIsNone(self.row()['cpu_max_asking_eur'])
 def test_pc_limits_unchanged(self):
  r=m.normalize(self.c,dict(url='https://www.skelbiu.lt/skelbimai/mini-pc-123.html',title='Mini PC N100 12 GB RAM',price=160,currency='EUR'),'skelbiu_card');self.assertEqual(r['deal_state'],'ABOVE_CPU_TARGET')
 def test_price_unknown_still_discovery_match_without_ceiling(self):self.assertEqual(self.row(price=None)['deal_state'],'WATCH_MATCH')
 def test_optional_general_ceiling(self):self.write_policy(max_asking_eur=300);self.assertEqual(self.row(price=450)['deal_state'],'ABOVE_PRODUCT_TARGET')
 def test_optional_model_ceiling(self):self.write_policy(model_max_asking_eur={'SKY04X PRO':500});self.assertEqual(self.row()['deal_state'],'WITHIN_PRODUCT_TARGET')
 def test_model_filter(self):self.write_policy(models=['SKY04L']);self.assertEqual(self.row()['deal_state'],'MODEL_FILTERED')
 def test_category_disable(self):self.write_policy(enabled=False);self.assertEqual(self.row()['deal_state'],'CATEGORY_DISABLED')
 def test_accessories_excluded(self):
  for title in ['Skyzone SKY04X receiver module','Replacement foam for Skyzone SKY04X goggles','Skyzone SKY04X antenna','Skyzone goggles case','Cable for SKY04X FPV goggles']:
   with self.subTest(title=title):self.assertEqual(self.row(title=title)['classification'],'REJECTED')
 def test_goggles_bundle_with_accessories_allowed(self):self.assertEqual(self.row(title='Skyzone SKY04X goggles + antennas + battery')['classification'],'VERIFIED_MATCH')
 def test_without_receiver_still_goggles(self):self.assertEqual(self.row(title='Skyzone SKY04X goggles without receiver')['product_type'],GOGGLES);self.assertNotEqual(self.row(title='Skyzone SKY04X goggles without receiver')['classification'],'REJECTED')
 def test_defective_excluded(self):
  for text in ['broken','for parts','neveikia','uszkodzone']:
   with self.subTest(text=text):self.assertEqual(self.row(description=text)['classification'],'REJECTED')
 def test_unrelated_brand_not_goggles(self):self.assertFalse(candidate('Fat Shark Dominator goggles'))
 def test_cobra_alone_not_skyzone(self):self.assertFalse(candidate('Cobra X motorcycle helmet'))
 def test_missing_model_stays_unverified(self):self.assertEqual(self.row(title='Skyzone FPV goggles')['classification'],'LIKELY_MATCH_UNVERIFIED')
 def test_conflicting_models_no_guess(self):
  r=self.row(description='SKY04L or SKY04O');self.assertIsNone(r['goggles_model']);self.assertEqual(r['classification'],'NEEDS_MANUAL_REVIEW')
 def test_candidate_hint_accepts_both_categories(self):self.assertTrue(candidate_hint('Skyzone SKY04X PRO FPV goggles'));self.assertTrue(candidate_hint('Mini PC N100 12GB'))
 def test_candidate_hint_rejects_accessory(self):self.assertFalse(candidate_hint('Skyzone SKY04X receiver module'))
 def test_skyzone_search_precedes_pc_queries(self):self.assertEqual(search_terms(['N100','N97'],self.config)[:-2],['skyzone','Mobula6','Mobula7','N100','N97'])
 def test_search_deduplicates_case(self):self.assertEqual(search_terms(['Skyzone','N100'],self.config)[:-2],['skyzone','Mobula6','Mobula7','N100'])
 def test_disabled_searches_leave_pc_queries(self):self.write_policy(enabled=False);self.assertEqual(search_terms(['N100'],self.config)[:-2],['Mobula6','Mobula7','N100'])
 def test_skelbiu_search_preserves_cpu_and_rotating_slots(self):
  terms=search_plan({'rotating_queries':['beelink','5500u'],'frequent_queries':['n100']},self.c,self.config);self.assertEqual(terms[:-2],['skyzone','Mobula6','Mobula7','n100','beelink','5500u'])
 def test_legacy_config_without_skyzone_remains_unchanged(self):
  empty=self.root/'empty';empty.mkdir();self.assertEqual(search_terms(['N100'],empty)[:-2],['Mobula6','Mobula7','N100'])
 def test_first_discovery_alert(self):self.assertEqual(m.observe(self.c,self.row(),'first')[0],'NEW_UNVERIFIED_CANDIDATE')
 def test_no_repeat_when_unchanged(self):m.observe(self.c,self.row(),'first');self.assertEqual(m.observe(self.c,self.row(observed_at=(self.at+timedelta(seconds=1)).isoformat()),'second')[0],'NO_CHANGE')
 def test_refreshed_ad_no_duplicate_new_event(self):m.observe(self.c,self.row(),'first');self.assertEqual(m.observe(self.c,self.row(refreshed_at='today',observed_at=(self.at+timedelta(seconds=1)).isoformat()),'refresh')[0],'NO_CHANGE')
 def test_sold_never_notifies_new(self):self.assertEqual(m.observe(self.c,self.row(availability='SOLD',availability_evidence='Sold banner'),'sold')[0],'NO_CHANGE')
 def test_price_drop_shared_history(self):
  m.observe(self.c,self.row(),'first');self.assertEqual(m.observe(self.c,self.row(price=400,observed_at=(self.at+timedelta(seconds=1)).isoformat()),'drop')[0],'PRICE_DROP');self.assertEqual(self.c.execute('select count(*) from price_history').fetchone()[0],2)
 def test_product_price_crossing(self):
  self.write_policy(max_asking_eur=400);m.observe(self.c,self.row(),'first');self.assertEqual(m.observe(self.c,self.row(price=350,observed_at=(self.at+timedelta(seconds=1)).isoformat()),'cross')[0],'CROSSED_PRODUCT_TARGET')
 def test_card_does_not_refresh_detail_evidence(self):
  old=self.row(observed_at=(self.at-timedelta(days=2)).isoformat());m.observe(self.c,old,'first');card=self.row(description='',source='skelbiu_card');m.observe(self.c,card,'card');self.assertEqual(card['specs_observed_at'],old['specs_observed_at']);self.assertNotEqual(card['classification'],'VERIFIED_MATCH');self.assertEqual(card['product_type'],GOGGLES)
 def test_model_conflict_card_downgrades(self):
  m.observe(self.c,self.row(),'first');card=self.row(title='Skyzone SKY04L FPV goggles',description='',source='skelbiu_card');m.observe(self.c,card,'card');self.assertEqual(card['classification'],'NEEDS_MANUAL_REVIEW')
 def test_history_recovery_retains_category(self):
  r=self.row();m.observe(self.c,r,'first');card=self.row(source='skelbiu_card',description='');recovered=with_history(self.c,card);self.assertEqual(recovered['goggles_model'],'SKY04X PRO');self.assertEqual(recovered['deal_state'],'WATCH_MATCH')
 def test_no_ram_penalty_in_detail_priority(self):self.assertEqual(priority(self.row())[0],1)
 def test_no_24h_penalty_without_ceiling(self):self.assertTrue(due(self.c,self.row(observed_at=(self.at-timedelta(hours=3)).isoformat()),{},self.at))
 def test_goggles_get_detail_slot(self):
  r=self.row(source='skelbiu_card',description='');selected,_=plan(self.c,{r['id']:r},{},{'max_details':1},self.at);self.assertEqual(selected[0]['product_type'],GOGGLES)
 def test_separate_price_crossing(self):
  self.write_policy(max_asking_eur=400);self.assertTrue(price_crossed(self.row(price=350),self.row(price=450)))
 def test_alert_is_for_goggles_not_pc(self):
  body=format_alert(self.row(),'NEW_UNVERIFIED_CANDIDATE');self.assertIn('SKYZONE FPV WATCHER',body);self.assertIn('no ceiling',body)
  for word in ['CPU maximum','RAM:','idle power','power loss','Storage:']:self.assertNotIn(word,body)
 def test_alert_unknown_costs_preserved(self):self.assertIn('unknown fees/shipping are not zero',format_alert(self.row(),'NEW_UNVERIFIED_CANDIDATE'))
 def test_alert_missing_model_not_fabricated(self):self.assertIn('UNKNOWN — verify model',format_alert(self.row(title='Skyzone FPV goggles'),'NEW_UNVERIFIED_CANDIDATE'))
 def test_useful_goggles_do_not_require_ram(self):self.assertTrue(useful(self.row(),self.at))
 def test_metrics_keep_mini_pc_matches_separate(self):
  f=funnel([], [self.row()],self.at)['skelbiu'];self.assertEqual(f['goggles_matches'],1);self.assertEqual(f['hardware_matches'],0)
 def test_review_reason_no_missing_cpu(self):self.assertEqual(reason(self.row(),self.at),'QUALIFIED')
 def test_shared_id_namespace(self):self.assertEqual(self.row()['id'],'skelbiu:900001');self.assertEqual(self.row(source='authorized_browser_detail')['id'],'vinted:900001')
 def test_goggles_still_require_delivery_evidence_to_be_fully_confirmed(self):self.assertFalse(m.confirmed(self.row()))
 def test_pc_global_limit_does_not_change_with_goggles(self):
  from cpu_policy import assessment
  self.assertEqual(assessment('N100',200,'VERIFIED_MATCH')['deal_state'],'ABOVE_HARD_LIMIT')
 def test_items_only_outbox_accepts_goggles(self):
  r=self.row()
  with patch.object(m,'sources',return_value=([r],[{'source':'skelbiu','state':'AUTHORIZED_BROWSER_CHECK'}],[])),contextlib.redirect_stdout(io.StringIO()):m.check()
  row=self.c.execute('select state,body from outbox').fetchone();self.assertEqual(row['state'],'PENDING');self.assertIn('Skyzone SKY04X Pro FPV goggles',row['body']);self.assertLessEqual(len(row['body'].splitlines()),5)
 def test_accessory_cannot_create_item_alert(self):
  r=self.row(title='Skyzone SKY04X goggles replacement foam');self.assertEqual(m.observe(self.c,r,'fixture')[0],'NO_CHANGE')

 def test_above_goggles_cap_on_watchlist_without_ram(self):
  self.write_policy(max_asking_eur=300);m.observe(self.c,self.row(),'fixture');self.assertEqual(m.watchlist(self.c)[0]['product_type'],GOGGLES)
 def test_explicit_unknown_price_not_replaced_by_old_price(self):
  self.write_policy(max_asking_eur=300);self.assertEqual(assess(self.row(),None)['deal_state'],'PRICE_UNKNOWN')

 def test_accessory_bundle_is_not_goggles(self):self.assertEqual(self.row(title='Skyzone SKY04X receiver + antennas')['classification'],'REJECTED')
 def test_disabled_category_does_not_recheck_old_goggles(self):
  r=self.row(observed_at=(self.at-timedelta(days=2)).isoformat());self.write_policy(enabled=False);self.assertEqual(plan(self.c,{}, {r['id']:r},{'max_details':5},self.at)[0],[])
 def test_fully_confirmed_goggles_do_not_need_ram(self):
  r=self.row(availability='AVAILABLE_CONFIRMED',availability_evidence='Synthetic enabled purchase button',delivery='DIRECT_LT_CONFIRMED',delivery_evidence='Synthetic explicit item shipping evidence');self.assertTrue(m.confirmed(r))

 def test_fpv_monitor_is_not_goggles(self):
  title='Monitor FPV Skyzone 9 cali 800x480 z diversity 32 kanaly'
  self.assertFalse(candidate(title));self.assertFalse(candidate_hint(title));self.assertEqual(self.row(title=title)['classification'],'REJECTED')
 def test_brand_and_fpv_alone_do_not_prove_goggles(self):self.assertFalse(candidate('Skyzone FPV receiver'));self.assertFalse(candidate('Skyzone FPV'))

 def test_old_monitor_false_positive_is_downgraded(self):
  from detail_policy import reassess
  r=self.row();r['title']='Monitor FPV Skyzone 9 cali';r['description']='FPV video monitor';self.assertEqual(reassess(r)['classification'],'REJECTED')
