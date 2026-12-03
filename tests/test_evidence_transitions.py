import contextlib
import fcntl
import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import monitor


class EvidenceTransitionTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temp)
        self.enterContext(patch.object(monitor, 'ROOT', self.root))
        self.enterContext(patch.dict(os.environ, {
            'DATABASE_PATH': str(self.root / 'watcher.sqlite'),
            'BUYER_MARKET': 'LT',
            'CHECK_SOURCE': 'all',
            'ENABLE_AUTHORIZED_DIRECT_CHECKS': 'true',
            'ENABLE_TELEGRAM': 'false',
            'MIN_RAM_GB': '12',
            'TIMEZONE': 'Europe/Vilnius',
            'VERIFICATION_TTL_HOURS': '24',
        }))
        self.database = self.enterContext(contextlib.closing(monitor.db()))
        self.at = datetime.now(timezone.utc) - timedelta(minutes=5)

    def observation(self, source, at=None, **fields):
        raw = {
            'url': 'https://www.vinted.lt/items/123-mini-pc',
            'title': 'Mini PC Intel N150 16 GB RAM 512 GB SSD',
            'price': '120',
            'observed_at': (at or self.at).isoformat(),
            'availability': 'AVAILABLE_CONFIRMED',
            'availability_evidence': 'Listing showed an enabled buy button',
            'evidence_source': 'Listing details',
            'details_confirmed': True,
        }
        raw.update(fields)
        return monitor.normalize(self.database, raw, source)

    def current(self):
        return json.loads(self.database.execute('SELECT current_json FROM listings').fetchone()[0])

    def check_records(self, records):
        with patch.object(monitor, 'sources', return_value=(records, [], [])), contextlib.redirect_stdout(io.StringIO()):
            return monitor.check()

    def test_old_manual_import_cannot_hide_newer_sold_details(self):
        old = self.observation('manual_import', delivery='DIRECT_LT_CONFIRMED',
                               delivery_evidence='Checkout confirmed to LT')
        sold = self.observation('authorized_browser_detail', self.at + timedelta(minutes=1),
                                availability='SOLD', availability_evidence='Listing showed Sold')
        self.check_records([old, sold])
        self.assertEqual(self.current()['availability'], 'SOLD')

    def test_new_card_keeps_recent_manual_details_and_checkout(self):
        manual = self.observation('manual_import', delivery='DIRECT_LT_CONFIRMED',
                                  delivery_evidence='Checkout offered destination')
        card = self.observation('authorized_browser_card', self.at + timedelta(minutes=1),
                                title='Vinted listing 123')
        self.check_records([manual, card])
        saved = self.current()
        self.assertEqual(saved['specs_observed_at'], manual['observed_at'])
        self.assertEqual(saved['delivery_observed_at'], manual['observed_at'])
        self.assertTrue(monitor.confirmed(saved, self.at + timedelta(minutes=2)))

    def test_checkout_and_costs_have_independent_freshness(self):
        costs = {name: {'amount': value, 'currency': 'EUR', 'status': 'confirmed',
                        'source': 'Manual checkout', 'timestamp': self.at.isoformat()}
                 for name, value in [('buyer_fee', 5), ('seller_shipping', 4), ('additional_charges', 0)]}
        manual = self.observation('manual_import', delivery='DIRECT_LT_CONFIRMED',
                                  delivery_evidence='Checkout offered destination', costs=costs)
        monitor.observe(self.database, manual, 'manual')
        fresh = self.observation('authorized_browser_detail', self.at + timedelta(minutes=1))
        monitor.observe(self.database, fresh, 'fresh')
        self.assertEqual(fresh['delivery_observed_at'], manual['observed_at'])
        self.assertTrue(fresh['cost_complete'])
        self.assertEqual(fresh['delivered_eur'], 129)
        changed = self.observation('authorized_browser_detail', self.at + timedelta(minutes=2), price='118')
        monitor.observe(self.database, changed, 'price_change')
        self.assertEqual(changed['delivery'], 'DIRECT_LT_CONFIRMED')
        self.assertFalse(changed['cost_complete'])
        # At this instant the newer specs are still fresh, but the original checkout has expired.
        self.assertFalse(monitor.confirmed(changed, self.at + timedelta(days=1, minutes=1)))

    def test_legacy_offset_observation_appears_in_correct_daily_snapshot(self):
        slot = (datetime.now(monitor.zone()) - timedelta(days=1)).replace(
            hour=19, minute=0, second=0, microsecond=0)
        local_stamp = (slot - timedelta(minutes=1)).isoformat()
        row = self.observation('manual_import', datetime.fromisoformat(local_stamp))
        self.assertTrue(row['observed_at'].endswith('+00:00'))
        row['observed_at'] = local_stamp
        monitor.observe(self.database, row, 'legacy')
        stats = monitor.daily_summary(self.database, slot, preview=True)['counts']
        self.assertEqual(stats['stored_candidates'], 1)

    def test_manual_check_reports_busy_with_nonzero_exit(self):
        with (self.root / 'execution.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            error = io.StringIO()
            with (patch('sys.argv', ['monitor.py', 'check']), contextlib.redirect_stderr(error),
                  self.assertRaises(SystemExit) as stopped):
                monitor.main()
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn('Another scheduled or manual check', error.getvalue())

    def test_ambiguous_search_card_lowers_confidence_in_historical_details(self):
        detail = self.observation('authorized_browser_detail', price='115')
        monitor.observe(self.database, detail, 'first')
        card = self.observation('authorized_browser_card', self.at + timedelta(minutes=1),
                                price='100', title='Mini PC Intel N150 16GB 100€ / €150')
        event, _ = monitor.observe(self.database, card, 'variant')
        self.assertEqual(event, 'NO_CHANGE')
        self.assertEqual(card['classification'], 'NEEDS_MANUAL_REVIEW')
