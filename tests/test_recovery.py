"""Deterministic recovery simulations; never send real Telegram or network traffic."""
import contextlib,io,json,os,sqlite3,tempfile,unittest
from pathlib import Path
from datetime import datetime,timezone,timedelta
from unittest.mock import Mock,patch
from recovery import fetch,RunBudgetExceeded,remaining_ms,transient,update_health,format_health
import monitor as m

class Clock:
    def __init__(self):self.now=0
    def __call__(self):return self.now
    def sleep(self,seconds):self.now+=seconds

class RetryTests(unittest.TestCase):
    def setUp(self):self.clock=Clock();self.events=[]
    def invoke(self,op,deadline=100,**kwargs):return fetch(op,deadline,events=self.events,clock=self.clock,sleep=self.clock.sleep,**kwargs)
    def test_success_not_retried(self):
        op=Mock(return_value={'problem':None});self.invoke(op);self.assertEqual(op.call_count,1);self.assertEqual(self.events,[])
    def test_timeout_then_success(self):
        op=Mock(side_effect=[TimeoutError('temporary'),{'problem':None}]);self.invoke(op);self.assertEqual(op.call_count,2);self.assertTrue(self.events[0]['recovered'])
    def test_network_reset_retry(self):
        op=Mock(side_effect=[RuntimeError('net::ERR_CONNECTION_RESET'),{'problem':None}]);self.invoke(op);self.assertEqual(op.call_count,2)
    def test_http_server_retry(self):
        op=Mock(side_effect=[{'problem':'SEARCH_PROVIDER_FAILURE'},{'problem':None}]);self.invoke(op);self.assertTrue(self.events[0]['recovered'])
    def test_two_failures_stop(self):
        op=Mock(side_effect=TimeoutError('temporary'))
        with self.assertRaises(TimeoutError):self.invoke(op)
        self.assertEqual(op.call_count,2);self.assertFalse(self.events[0]['recovered'])
    def test_no_retry_for_access_restriction(self):
        for state in ['ACCESS_BLOCKED','RATE_LIMIT','LOGIN_REQUIRED','SOURCE_UNAVAILABLE']:
            op=Mock(return_value={'problem':state});self.invoke(op);self.assertEqual(op.call_count,1)
    def test_no_retry_for_parser_error(self):
        op=Mock(side_effect=ValueError('selector parser'))
        with self.assertRaises(ValueError):self.invoke(op)
        self.assertEqual(op.call_count,1)
    def test_no_retry_for_budget_error(self):
        op=Mock(side_effect=RunBudgetExceeded('budget'))
        with self.assertRaises(RunBudgetExceeded):self.invoke(op)
        self.assertEqual(op.call_count,1)
    def test_no_retry_when_budget_short(self):
        op=Mock(side_effect=TimeoutError('temporary'))
        with self.assertRaises(TimeoutError):self.invoke(op,deadline=8)
        self.assertEqual(op.call_count,1);self.assertEqual(self.events,[])
    def test_never_start_after_deadline(self):
        op=Mock()
        with self.assertRaises(RunBudgetExceeded):self.invoke(op,deadline=0)
        op.assert_not_called()
    def test_retry_limit_hard_cap(self):
        op=Mock(return_value={'problem':'SEARCH_PROVIDER_FAILURE'});self.invoke(op,cfg={'navigation_retries':99});self.assertEqual(op.call_count,2)
    def test_disabled_retry(self):
        op=Mock(return_value={'problem':'SEARCH_PROVIDER_FAILURE'});self.invoke(op,cfg={'navigation_retries':0});self.assertEqual(op.call_count,1)
    def test_browser_crash_restart_once(self):
        op=Mock(side_effect=[RuntimeError('Page crashed'),{'problem':None}]);reset=Mock();self.invoke(op,restart=reset);reset.assert_called_once();self.assertEqual(self.events[0]['action'],'restart browser')
    def test_timeout_does_not_restart_browser(self):
        op=Mock(side_effect=[TimeoutError(),{'problem':None}]);reset=Mock();self.invoke(op,restart=reset);reset.assert_not_called()
    def test_retry_can_find_access_block_and_stop(self):
        op=Mock(side_effect=[{'problem':'SEARCH_PROVIDER_FAILURE'},{'problem':'ACCESS_BLOCKED'}]);self.assertEqual(self.invoke(op)['problem'],'ACCESS_BLOCKED');self.assertFalse(self.events[0]['recovered'])
    def test_goto_timeout_respects_remaining(self):self.assertEqual(remaining_ms(5,40000,self.clock),5000)

class IncidentTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:');self.c.execute('create table app_settings(key text primary key,value text)');self.at=datetime.now(timezone.utc)
    def tearDown(self):self.c.close()
    def status(self,state='SEARCH_PROVIDER_FAILURE',term='n100',market='vinted',**kwargs):
        result=dict(marketplace=market,source='authorized_browser' if market=='vinted' else 'skelbiu',state=state)
        if term:result['search_term']=term
        result.update(kwargs);return result
    def update(self,status):return update_health(self.c,status,at=self.at)
    def test_single_transient_failure_quiet(self):self.assertEqual(self.update([self.status()]),[])
    def test_persistent_alert_after_three(self):
        self.update([self.status()]);self.update([self.status()]);events=self.update([self.status()]);self.assertEqual(events[0]['event'],'persistent_failure')
    def test_dedup_long_outage(self):
        events=[]
        for _ in range(8):events.extend(self.update([self.status()]))
        self.assertEqual(len(events),1)
    def test_recovery_notifies_once(self):
        for _ in range(3):self.update([self.status()])
        success=self.status('AUTHORIZED_BROWSER_CHECK');self.assertEqual(self.update([success])[0]['event'],'recovered');self.assertEqual(self.update([success]),[])
    def test_no_recovery_spam_for_unalerted_error(self):
        self.update([self.status()]);self.assertEqual(self.update([self.status('AUTHORIZED_BROWSER_CHECK')]),[])
    def test_unrelated_term_does_not_resolve(self):
        for _ in range(3):self.update([self.status()])
        self.assertEqual(self.update([self.status('AUTHORIZED_BROWSER_CHECK','n150')]),[]);state=json.loads(self.c.execute('select value from app_settings').fetchone()[0]);self.assertTrue(state['alert_open'])
    def test_disabled_source_does_not_resolve(self):
        for _ in range(3):self.update([self.status()])
        self.assertEqual(self.update([self.status('DISABLED')]),[]);self.assertTrue(json.loads(self.c.execute('select value from app_settings').fetchone()[0])['alert_open'])
    def test_blocked_source_alerts_immediately(self):self.assertEqual(self.update([self.status('ACCESS_BLOCKED')])[0]['event'],'persistent_failure')
    def test_new_access_pause_escalates_an_open_ordinary_incident(self):
        ordinary = self.status(term='n100')
        for _ in range(3):
            events = self.update([ordinary])
        self.assertIn('PERSISTENT SOURCE FAILURE', format_health(events))
        blocked = self.status('ACCESS_BLOCKED', term='n150')
        events = self.update([blocked])
        self.assertIn('SOURCE ACCESS PAUSED', format_health(events))
        gate = self.status('ACCESS_BLOCKED', term=None)
        self.assertEqual(self.update([gate]), [])
        self.assertEqual(self.update([gate]), [])
        self.assertEqual(self.update([self.status('AUTHORIZED_BROWSER_CHECK', term='n150')]), [])
        self.assertIn('SOURCE ACCESS PAUSED', format_health(self.update([blocked])))

    def test_marketplaces_independent(self):
        for _ in range(3):events=self.update([self.status(),self.status('AUTHORIZED_BROWSER_CHECK',market='skelbiu')])
        self.assertEqual([e['marketplace'] for e in events],['vinted'])
    def test_failed_term_reset_by_actual_success(self):
        self.update([self.status()]);self.update([self.status('AUTHORIZED_BROWSER_CHECK')]);self.assertEqual(self.update([self.status()]),[])
    def test_detail_needs_same_detail_success(self):
        bad=self.status(term=None,query='https://www.vinted.lt/items/123-mini')
        for _ in range(3):self.update([bad])
        self.assertEqual(self.update([self.status('AUTHORIZED_BROWSER_CHECK')]),[])
        self.assertEqual(self.update([self.status('AUTHORIZED_BROWSER_CHECK',detail_success_ids=['vinted:123'])])[0]['event'],'recovered')
    def test_source_wide_error_can_recover(self):
        for _ in range(3):self.update([self.status(term=None)])
        self.assertEqual(self.update([self.status('AUTHORIZED_BROWSER_CHECK')])[0]['event'],'recovered')
    def test_source_failure_with_null_query_tracks_source_incident(self):
        bad = self.status(term=None, query=None)
        for _ in range(3):
            events = self.update([bad])
        self.assertEqual(set(events[0]['issues']), {'source'})
        good = self.status('AUTHORIZED_BROWSER_CHECK')
        self.assertEqual(self.update([good])[0]['event'], 'recovered')

    def test_multiple_pending_terms_all_must_recover(self):
        for _ in range(3):self.update([self.status(),self.status(term='n150')])
        self.assertEqual(self.update([self.status('AUTHORIZED_BROWSER_CHECK')]),[]);self.assertEqual(self.update([self.status('AUTHORIZED_BROWSER_CHECK','n150')])[0]['event'],'recovered')
    def test_transaction_rollback_preserves_alert_eligibility(self):
        self.update([self.status()]);self.update([self.status()]);self.c.commit()
        with self.assertRaises(RuntimeError):
            with self.c:self.update([self.status()]);raise RuntimeError('outbox insert failed')
        self.assertEqual(self.update([self.status()])[0]['event'],'persistent_failure')
    def test_restart_persists_incident_state(self):
        for _ in range(3):self.update([self.status()])
        # State is entirely serializable, rather than an in-memory retry flag.
        state=self.c.execute('select key,value from app_settings').fetchone();other=sqlite3.connect(':memory:');other.execute('create table app_settings(key text primary key,value text)');other.execute('insert into app_settings values(?,?)',state)
        self.assertEqual(update_health(other,[self.status('AUTHORIZED_BROWSER_CHECK')],at=self.at)[0]['event'],'recovered');other.close()
    def test_message_omits_raw_error(self):
        events=self.update([self.status('ACCESS_BLOCKED',error='sensitive diagnostic should remain local')]);body=format_health(events);self.assertNotIn('sensitive diagnostic',body);self.assertIn('no automatic bypass',body)

class OutboxTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.old=m.ROOT;m.ROOT=Path(self.temp.name);self.env=patch.dict(os.environ,{'DATABASE_PATH':str(m.ROOT/'state.sqlite'),'ENABLE_TELEGRAM':'false','NOTIFY_MODE':'deals_and_daily'});self.env.start();self.c=m.db()
    def tearDown(self):self.c.close();self.env.stop();m.ROOT=self.old;self.temp.cleanup()
    def check(self,status):
        with patch.object(m,'sources',return_value=([],[status],[])),contextlib.redirect_stdout(io.StringIO()):m.check()
    def test_incident_and_recovery_use_persistent_outbox(self):
        bad=dict(source='authorized_browser',search_term='n100',state='SEARCH_PROVIDER_FAILURE')
        for _ in range(4):self.check(bad)
        self.check(dict(source='authorized_browser',search_term='n100',state='AUTHORIZED_BROWSER_CHECK'))
        pending=self.c.execute("select body from outbox where state='PENDING' order by rowid").fetchall();self.assertEqual(len(pending),2);self.assertIn('PERSISTENT SOURCE FAILURE',pending[0][0]);self.assertIn('SOURCE RECOVERED',pending[1][0])
        self.assertEqual(self.c.execute('select count(*) from listings').fetchone()[0],0)

class AdapterRecoveryTests(unittest.TestCase):
    @patch.dict('tracking.DEFAULT', {'mobula': False})
    def exercise(self, market, blocked=False, *, block_on_page_two=False, detail_failure=None, card_duplicate=False):
        import sys,types
        from contextlib import ExitStack,nullcontext
        import browser_source,skelbiu_source
        with tempfile.TemporaryDirectory() as directory,ExitStack() as stack:
            root=Path(directory);config=root/'config';config.mkdir();(config/'direct-authorization.json').write_text('{}')
            (config/'browser.json').write_text(json.dumps({
                'markets':['lt'], 'queries':['N100','N150'] if card_duplicate else ['N100'],
                'rotating_queries':[], 'max_details':0,
            }))
            (config/'skelbiu.json').write_text(json.dumps({
                'frequent_queries':['n100'], 'rotating_queries':[], 'max_details':0,
                'max_search_pages':2 if block_on_page_two else 1,
            }))
            c=sqlite3.connect(':memory:');c.execute('create table app_settings(key text primary key,value text)');c.execute('create table listings(id text,current_json text)')
            history=[];pages=[];navigation=[]
            item_urls = {
                'vinted': ['https://www.vinted.lt/items/10-mini-pc', 'https://www.vinted.lt/items/20-mini-pc'],
                'skelbiu': ['https://www.skelbiu.lt/skelbimai/mini-pc-10.html', 'https://www.skelbiu.lt/skelbimai/mini-pc-20.html'],
            }[market]
            selected = [{'id':f'{market}:{ident}', 'url':url} for ident,url in zip((10,20),item_urls)]
            second_page = 'https://www.skelbiu.lt/paieska/n100/2/'
            class Locator:
                def __init__(self,page,selector):self.page=page;self.selector=selector
                def inner_text(self,**kw):self.page.body_reads+=1;return 'No results found\nPagal Jūsų paiešką nieko neradome'
                def count(self):return 0
                def evaluate_all(self,*a):
                    if not card_duplicate:
                        return []
                    return [{
                        'url': item_urls[0],
                        'title': 'Mini PC N150 16GB' if 'N150' in self.page.url else '',
                        'price': '€110',
                    }]
            class Page:
                def __init__(self,index):self.index=index;self.url='';self.body_reads=0
                def goto(self,url,**kw):
                    self.url=url
                    navigation.append(url)
                    if detail_failure is not None:
                        if url == item_urls[0] and detail_failure == 'timeout':
                            raise TimeoutError('detail timed out')
                        return types.SimpleNamespace(status=404 if url in item_urls else 200)
                    if card_duplicate:
                        return types.SimpleNamespace(status=200)
                    if block_on_page_two:
                        return types.SimpleNamespace(status=403 if url == second_page else 200)
                    if self.index==1 and not blocked:raise RuntimeError('Page crashed')
                    return types.SimpleNamespace(status=403 if blocked else 200)
                def locator(self,selector):return Locator(self,selector)
                def get_by_role(self,*args,**kw):return Locator(self,'button')
                def wait_for_timeout(self,*a):pass
                def screenshot(self,**kw):pass
                def content(self):return '<html></html>'
            class Browser:
                def __init__(self,index):self.index=index
                def new_page(self):p=Page(self.index);pages.append(p);return p
                def close(self):history.append('close'+str(self.index))
            def launch(**kw):
                index=1+sum(x.startswith('open') for x in history);history.append('open'+str(index));return Browser(index)
            p=types.SimpleNamespace(chromium=types.SimpleNamespace(launch=launch));fake=types.ModuleType('playwright.sync_api');fake.sync_playwright=lambda:nullcontext(p)
            stack.enter_context(patch.dict(sys.modules,{'playwright':types.ModuleType('playwright'),'playwright.sync_api':fake}))
            stack.enter_context(patch.object(browser_source,'display',lambda:nullcontext()));stack.enter_context(patch.object(skelbiu_source,'display',lambda:nullcontext()));stack.enter_context(patch('time.sleep',lambda _:None))
            # Override only the test delay; production retains its configured backoff.
            import recovery
            stack.enter_context(patch.object(recovery,'fetch',lambda operation,deadline,cfg,restart,events:fetch(operation,deadline,cfg,restart,events,sleep=lambda _:None)))
            if block_on_page_two:
                stack.enter_context(patch('enhancements.page_link', return_value=second_page))
            detail_plan = stack.enter_context(patch('detail_policy.plan', return_value=(selected if detail_failure or blocked or block_on_page_two else [], {})))
            adapter=browser_source if market=='vinted' else skelbiu_source
            def normalize(c, raw, source):
                return dict(raw, id=f'{market}:10')
            records,statuses=adapter.collect(root,normalize,c,config)
            if card_duplicate:
                self.assertEqual([r['title'] for r in records], ['Mini PC N150 16GB'])
                self.assertEqual([s['count'] for s in statuses], [1,0])
                self.assertEqual([s['duplicate_count'] for s in statuses], [0,1])
                self.assertEqual([s['listing_ids'] for s in statuses], [['vinted:10'],['vinted:10']])
                c.close()
                return
            if block_on_page_two:
                self.assertEqual(navigation, ['https://www.skelbiu.lt/paieska/n100/', second_page])
                self.assertEqual(statuses[-1]['state'], 'ACCESS_BLOCKED')
                self.assertEqual(statuses[-1]['search_term'], 'n100')
                detail_plan.assert_not_called()
            elif detail_failure is not None:
                item_visits = [url for url in navigation if url in item_urls]
                self.assertEqual(item_visits, ([item_urls[0]] if detail_failure == 'timeout' else []) + item_urls)
                self.assertEqual(statuses[-1]['details_attempted'], 2)
                item_statuses = {s['query']: s['state'] for s in statuses if s.get('query') in item_urls}
                self.assertEqual(item_statuses[item_urls[0]], 'SEARCH_PROVIDER_FAILURE' if detail_failure == 'timeout' else 'SOURCE_UNAVAILABLE')
                self.assertEqual(item_statuses[item_urls[1]], 'SOURCE_UNAVAILABLE')
                self.assertTrue(list(root.glob('*evidence/*/item-10.txt')))
            elif blocked:
                detail_plan.assert_not_called()
                self.assertEqual(statuses[-1]['state'],'ACCESS_BLOCKED');self.assertEqual(history,['open1','close1']);self.assertEqual(pages[0].body_reads,0);self.assertTrue((root/('browser-access-paused.json' if market=='vinted' else 'skelbiu-access-paused.json')).exists())
            else:
                self.assertEqual(statuses[-1]['state'],'NO_USABLE_RESULTS');self.assertEqual(history,['open1','close1','open2','close2']);self.assertTrue(statuses[-1]['navigation_retry_events'][0]['recovered'])
            self.assertEqual(records,[]);c.close()
    def test_vinted_crash_restarts_before_extraction(self):self.exercise('vinted')
    def test_skelbiu_crash_restarts_before_extraction(self):self.exercise('skelbiu')
    def test_vinted_http_block_never_retries(self):self.exercise('vinted',True)
    def test_skelbiu_http_block_never_retries(self):self.exercise('skelbiu',True)

    def test_skelbiu_second_page_block_prevents_detail_checks(self):
        self.exercise('skelbiu', block_on_page_two=True)

    def test_skelbiu_item_http_error_does_not_prevent_next_detail(self):
        self.exercise('skelbiu', detail_failure='http')

    def test_skelbiu_exhausted_item_timeout_does_not_prevent_next_detail(self):
        self.exercise('skelbiu', detail_failure='timeout')

    def test_vinted_exhausted_item_timeout_does_not_prevent_next_detail(self):
        self.exercise('vinted', detail_failure='timeout')

    def test_vinted_titled_duplicate_replaces_placeholder_without_double_counting(self):
        self.exercise('vinted', card_duplicate=True)
