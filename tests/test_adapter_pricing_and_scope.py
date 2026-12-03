import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import ExitStack, closing, nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

import browser_source
import monitor
import skelbiu_source
from browser_source import access_problem, listing_availability, price_from_text, same_vinted_item
from enhancements import next_page
from detail_policy import due, mark_attempt, plan, price_crossed, priority, with_history


class PriceAndAvailabilityTests(unittest.TestCase):
    def test_grouped_currency_tokens_keep_their_full_amounts(self):
        for text, expected in (
            ('€1,234.56', ('1234.56', 'EUR')),
            ('€1.234,56', ('1234.56', 'EUR')),
            ('1.234,56 €', ('1234.56', 'EUR')),
            ('2\u202f100,00 Kč', ('2100.00', 'CZK')),
        ):
            with self.subTest(text=text):
                self.assertEqual(price_from_text(text), expected)

    def test_invalid_or_negative_tokens_are_not_partially_parsed(self):
        for text in ('€129.999', '€1,,234', '1,,234 €', '€100,00,00', '- €100', '- 100 €', '€−100', '−100 €'):
            with self.subTest(text=text):
                self.assertEqual(price_from_text(text), (None, None))

    def test_multiline_prices_are_read_as_independent_tokens(self):
        self.assertEqual(price_from_text('€135.67\n4'), ('135.67', 'EUR'))
        self.assertEqual(price_from_text('€135.67\n€143.15 incl.'), (None, None))
        self.assertEqual(price_from_text('95.00 €\n€95'), ('95.00', 'EUR'))

    def test_vinted_related_availability_cannot_change_current_item(self):
        body = "Mini PC\nBuy now\nMember's items\nSold"
        self.assertEqual(listing_availability(body, 'Mini PC', '', True), 'AVAILABLE_CONFIRMED')
        body = 'Mini PC\nPanašios prekės\nPirkti'
        self.assertEqual(listing_availability(body, 'Mini PC', '', True), 'UNKNOWN')
        body = "Mini PC\nN100\nSold\nBuy now"
        self.assertEqual(listing_availability(body, 'Mini PC', 'N100\nSold', True), 'AVAILABLE_CONFIRMED')

    def test_vinted_explicit_status_above_title_is_preserved(self):
        body = 'Catalogue\nParduota\nMini PC\nPanašios prekės\nPirkti'
        self.assertEqual(listing_availability(body, 'Mini PC', '', True), 'SOLD')

    def test_captcha_words_in_listing_copy_do_not_trigger_pause(self):
        url = 'https://www.vinted.lt/items/100-mini-pc'
        self.assertIsNone(access_problem(200, 'I made a home lab for CAPTCHA access testing', url))
        self.assertEqual(access_problem(503, 'Checking your browser', url), 'ACCESS_BLOCKED')
        self.assertEqual(access_problem(404, 'Complete the CAPTCHA', url), 'ACCESS_BLOCKED')
        self.assertEqual(access_problem(503, 'Server temporarily unavailable', url), 'SEARCH_PROVIDER_FAILURE')

    def test_pagination_requires_same_search_and_actual_next_page(self):
        vinted = 'https://www.vinted.lt/catalog?search_text=N150&order=newest_first'
        links = [
            {'href':'/catalog?search_text=N97&order=newest_first&page=2', 'label':'2'},
            {'href':'/catalog?search_text=N150&order=price_low_to_high&page=2', 'label':'2'},
            {'href':'/catalog?search_text=N150&order=newest_first#page2', 'label':'2'},
            {'href':'/catalog?page=2&order=newest_first&search_text=N150', 'label':'2'},
        ]
        self.assertEqual(next_page(links, vinted), 'https://www.vinted.lt/catalog?page=2&order=newest_first&search_text=N150')
        skelbiu = 'https://www.skelbiu.lt/paieska/n100/'
        links = [
            {'href':'/paieska/n97/2/', 'label':'Kitas'},
            {'href':'/paieska/n100/3/', 'rel':'next'},
            {'href':'/paieska/n100/2/', 'rel':'next'},
        ]
        self.assertEqual(next_page(links, skelbiu), 'https://www.skelbiu.lt/paieska/n100/2/')

    def test_same_item_can_have_a_new_slug_or_www_alias(self):
        self.assertTrue(same_vinted_item('https://www.vinted.lt/items/100-mini-pc', 'https://vinted.lt/items/100-renamed'))
        self.assertFalse(same_vinted_item('https://www.vinted.lt/items/100-mini-pc', 'https://www.vinted.pl/items/100-renamed'))


class DetailPricePlanningTests(unittest.TestCase):
    def setUp(self):
        self.c = sqlite3.connect(':memory:')
        self.addCleanup(self.c.close)
        self.c.execute('CREATE TABLE app_settings(key TEXT PRIMARY KEY, value TEXT)')
        policy = patch.dict(os.environ, {'NEGOTIATION_MARGIN_PERCENT':'20', 'MAX_ASKING_PRICE_EUR':'175'})
        policy.start()
        self.addCleanup(policy.stop)
        self.at = datetime.now(timezone.utc)

    def row(self, ident, asking, *, details_confirmed=False):
        return dict(id=str(ident), asking_eur=asking, ram_gb=12, cpu='N150', currency='EUR',
                    classification='LIKELY_MATCH_UNVERIFIED', availability='UNKNOWN',
                    details_confirmed=details_confirmed, observed_at=self.at.isoformat())

    def test_negotiation_uses_regular_details_and_watch_options_are_capped(self):
        candidates = [self.row(ident, asking) for ident, asking in enumerate((131,132,133,134,135,160,161), 1)]
        selected, _ = plan(self.c, {row['id']:row for row in candidates}, {},
                           {'max_details':12, 'max_above_target_details':1}, self.at)
        self.assertEqual([row['asking_eur'] for row in selected], [131,132,133,134,135,160])

    def test_entering_negotiation_triggers_detail_before_regular_cooldown(self):
        old = self.row(1, 160, details_confirmed=True)
        mark_attempt(self.c, old, self.at - timedelta(seconds=1))
        card = self.row(1, 150)
        self.assertTrue(price_crossed(card, old))
        self.assertTrue(due(self.c, old, {}, self.at + timedelta(minutes=30), card))
        self.assertEqual(priority(card, old)[0], 0)
        self.assertFalse(price_crossed(self.row(1, 159), old))

    def test_price_bands_use_the_configured_cap_and_margin(self):
        with patch.dict(os.environ, {'NEGOTIATION_MARGIN_PERCENT':'10', 'MAX_ASKING_PRICE_EUR':'140'}):
            self.assertEqual(priority(self.row(1, 139))[0], 2)
            self.assertGreater(priority(self.row(2, 141))[0], 2)
        with patch.dict(os.environ, {'NEGOTIATION_MARGIN_PERCENT':'5'}):
            self.assertGreater(priority(self.row(3, 140))[0], 2)


class LegacyCardHistoryTests(unittest.TestCase):
    def test_latest_detail_by_utc_preserves_newer_card_evidence(self):
        with tempfile.TemporaryDirectory() as work, ExitStack() as stack:
            root = Path(work)
            stack.enter_context(patch.dict(os.environ, {'ENABLE_AUTHORIZED_DIRECT_CHECKS':'true', 'DATABASE_PATH':str(root/'test.sqlite')}))
            stack.enter_context(patch.object(monitor, 'ROOT', root))
            c = stack.enter_context(closing(monitor.db()))
            url = 'https://www.vinted.lt/items/100-mini-pc'
            base = {'url':url, 'title':'Mini PC N150 12 GB RAM', 'price':100, 'details_confirmed':True,
                    'evidence_source':'Rendered fixture', 'observed_at':'2026-11-29T10:00:00+00:00'}
            latest = monitor.normalize(c, base, 'authorized_browser_detail')
            older = dict(latest, title='Mini PC N97 16 GB RAM', cpu='N97', ram_gb=16,
                         observed_at='2026-11-29T11:55:00+02:00', specs_observed_at='2026-11-29T11:55:00+02:00')
            card = dict(latest, source='authorized_browser_card', title='Mini PC', details_confirmed=False,
                        observed_at='2026-11-29T10:30:00+00:00', specs_observed_at=None,
                        availability='REMOVED', availability_evidence='Later explicit removal',
                        availability_observed_at='2026-11-29T10:25:00+00:00',
                        delivery='UNKNOWN', delivery_evidence=None, delivery_observed_at=None,
                        cost_complete=False, costs=[], delivered_eur=None, tier=None)
            c.execute('INSERT INTO listings VALUES(?,?,?,?,?)', (card['id'], url, latest['observed_at'], card['observed_at'], json.dumps(card)))
            for detail in (latest, older):
                stamp = detail['observed_at']
                c.execute('INSERT INTO listing_observations(listing_id, observed_at, source, digest, body) VALUES(?,?,?,?,?)',
                          (card['id'], stamp, detail['source'], stamp, json.dumps(detail)))

            enriched = with_history(c, card)
            self.assertEqual((enriched['cpu'], enriched['ram_gb'], enriched['specs_observed_at']),
                             ('N150', 12, latest['specs_observed_at']))
            snapshot_fields = ('availability', 'availability_evidence', 'availability_observed_at',
                               'delivery', 'delivery_evidence', 'delivery_observed_at',
                               'cost_complete', 'costs', 'delivered_eur', 'tier')
            self.assertEqual({key:enriched[key] for key in snapshot_fields}, {key:card[key] for key in snapshot_fields})


class AdapterRedirectTests(unittest.TestCase):
    def exercise(self, adapter, requested, redirected, detail_status):
        with tempfile.TemporaryDirectory() as work, ExitStack() as stack:
            root = Path(work)
            config = root / 'config'
            config.mkdir()
            (config / 'direct-authorization.json').write_text('{}')
            (config / 'browser.json').write_text('{"rotating_queries": [], "queries": ["N100"]}')
            (config / 'skelbiu.json').write_text('{"rotating_queries": []}')
            stack.enter_context(patch.dict(os.environ, {'ENABLE_AUTHORIZED_DIRECT_CHECKS':'true', 'DATABASE_PATH':str(root/'test.sqlite'), 'BUYER_MARKET':'LT'}))
            stack.enter_context(patch.object(monitor, 'ROOT', root))
            c = stack.enter_context(closing(monitor.db()))
            old = monitor.normalize(c, {'url':requested, 'title':'Mini PC N100 12 GB RAM', 'price':100}, 'manual_import')

            class Locator:
                def inner_text(self, **kwargs):
                    if browser.url != redirected:
                        return 'No results found\nPagal Jūsų paiešką nieko neradome'
                    if detail_status == 404:
                        return 'Page not found'
                    raise AssertionError('The redirected detail page must not be extracted')

                def count(self):
                    return 0

                def evaluate_all(self, *_):
                    return []

            class Browser:
                url = ''

                def goto(self, url, **kwargs):
                    self.url = redirected if url == requested else url
                    return SimpleNamespace(status=detail_status if url == requested else 200)

                def locator(self, name):
                    if self.url == redirected and detail_status == 200 and name != 'body' and name != 'h1' and not name.startswith('iframe'):
                        raise AssertionError('The redirected detail page must not be inspected')
                    if name == 'body' and self.url == redirected and detail_status == 200:
                        return SimpleNamespace(inner_text=lambda **kwargs: 'Mini PC N150 16 GB RAM\nBuy now')
                    return Locator()

                def get_by_role(self, *_args, **_kwargs):
                    return Locator()

                def wait_for_timeout(self, _):
                    pass

                def screenshot(self, **kwargs):
                    pass

                def content(self):
                    return '<html></html>'

                def close(self):
                    pass

            browser = Browser()
            playwright = SimpleNamespace(chromium=SimpleNamespace(launch=lambda **kw: SimpleNamespace(new_page=lambda: browser, close=browser.close)))
            fake = ModuleType('playwright.sync_api')
            fake.sync_playwright = lambda: nullcontext(playwright)
            stack.enter_context(patch.dict(sys.modules, {'playwright':ModuleType('playwright'), 'playwright.sync_api':fake}))
            stack.enter_context(patch.object(adapter, 'display', nullcontext))
            stack.enter_context(patch('time.sleep', lambda _: None))
            stack.enter_context(patch('detail_policy.plan', return_value=([old], {})))
            records, statuses = adapter.collect(root, monitor.normalize, c, config)
            self.assertEqual(records, [])
            self.assertEqual(statuses[-1]['query'], requested)
            self.assertEqual(statuses[-1]['state'], 'SOURCE_UNAVAILABLE' if detail_status == 404 else 'PARSING_FAILURE')
            self.assertEqual(statuses[-1]['detail_success_ids'], [])

    def test_vinted_detail_redirect_cannot_overwrite_original_item(self):
        self.exercise(browser_source, 'https://www.vinted.lt/items/100-mini-pc', 'https://vinted.lt/items/200-other', 200)

    def test_vinted_missing_redirect_cannot_retire_original_item(self):
        self.exercise(browser_source, 'https://www.vinted.lt/items/100-mini-pc', 'https://vinted.lt/items/200-other', 404)

    def test_skelbiu_detail_redirect_cannot_overwrite_original_item(self):
        self.exercise(skelbiu_source, 'https://www.skelbiu.lt/skelbimai/mini-pc-100.html',
                      'https://www.skelbiu.lt/skelbimai/other-200.html', 200)
