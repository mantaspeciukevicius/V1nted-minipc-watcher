import unittest

import tracking
from browser_source import candidate_hint
from product_policy import assess


class MobulaWatchTests(unittest.TestCase):
    def test_search_and_filter(self):
        for name in ('Mobula6', 'Mobula7'):
            self.assertIn(name, tracking.queries([]))
        self.assertTrue(candidate_hint('Happymodel Mobula 7 HD with batteries'))
        self.assertTrue(candidate_hint('Mobula6 HDZero'))
        self.assertFalse(candidate_hint('Mobula7 replacement frame'))
        self.assertFalse(candidate_hint('Motors for Mobula6'))
        self.assertFalse(tracking.mobula_candidate('Mobula7', 'neveikia'))

    def test_toggle_and_uncapped_price(self):
        row = dict(product_type=tracking.MOBULA, classification='LIKELY_MATCH_UNVERIFIED', asking_eur=250)
        self.assertEqual(assess(row)['deal_state'], 'WATCH_MATCH')
        token = tracking.CURRENT.set(dict(tracking.DEFAULT, mobula=False))
        try:
            self.assertFalse(candidate_hint('Happymodel Mobula6'))
            self.assertNotIn('Mobula6', tracking.queries([]))
            self.assertEqual(assess(row)['deal_state'], 'UNSUITABLE')
        finally:
            tracking.CURRENT.reset(token)
