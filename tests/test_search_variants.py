import unittest
from unittest.mock import patch

import tracking
from monitor import in_buyer_scope


class SearchVariants(unittest.TestCase):
    def setUp(self):
        token = tracking.CURRENT.set(dict(tracking.DEFAULT, terms=list(tracking.WATCH_ALIASES)))
        self.addCleanup(tracking.CURRENT.reset, token)

    def test_title_variants(self):
        for title, expected in {
            'Analog module RapidFire': 'rapidfire',
            'ImmersionRC Rapid-Fire': 'rapidfire',
            'Team Blacksheep Fusion': 'tbs fusion',
            'Fusion VRX': 'tbs fusion',
            'Ford Fusion': None,
            'Pioneer VSXS520': 'vsx s520',
            'VSX S520 D': 'vsx s520d',
            'Onkyo TXL50': 'tx l50',
            'Stokke Trip Trap': 'stokke tripp trapp',
            'TrippTrapp maitinimo kėdutė': 'stokke tripp trapp',
        }.items():
            with self.subTest(title=title):
                self.assertEqual(tracking.term_match(title), expected)

    @patch('tracking.time.time', return_value=0)
    def test_one_extra_query_per_check(self, _time):
        self.assertIn('rapid fire', tracking.queries([]))
        self.assertEqual(len(tracking.queries(['N100'])), len(tracking.WATCH_ALIASES) +
                         len(tracking.WHOOP_FREQUENT) + 3)

    def test_chair_alias_keeps_location_filter(self):
        chair = dict(title='TrippTrapp', id='vinted:1', seller_country='PL')
        self.assertFalse(in_buyer_scope(chair))
