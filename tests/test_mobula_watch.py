import unittest
from unittest.mock import patch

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

    def test_added_models_and_rotation(self):
        for title in ('BETAFPV Air 65 II', 'Air75 Wisp', 'Meteor65 Pro', 'Meteor75 Pro',
                      'Meteor85', 'Mobula8 HDZero', 'Mobeetle 6'):
            self.assertTrue(candidate_hint(title), title)
        self.assertFalse(candidate_hint('Air65 replacement canopy'))
        self.assertFalse(candidate_hint('Meteor75 Pro frame'))
        self.assertFalse(candidate_hint('Air650'))
        for index, term in enumerate(tracking.WHOOP_ROTATING):
            with patch('tracking.time.time', return_value=1800 * index):
                self.assertEqual(tracking.queries([])[-2:], ['Air65', term])

    def test_standalone_cases_and_frames_are_excluded(self):
        for title in ('Air65 dėklas', 'Mobula7 etui', 'Futerał do Meteor75',
                      'Meteor65 rama', 'Air75 korpusas', 'Mobula8 chassis',
                      'Air65 rėmelis', 'Air65 case with lid'):
            self.assertFalse(candidate_hint(title), title)
        self.assertFalse(tracking.mobula_candidate('Air65', 'Tik dėklas, dronas nepridedamas.'))
        self.assertFalse(tracking.mobula_candidate('Mobula7', 'Frame only.'))
        self.assertTrue(candidate_hint('Air65 su dėklu'))
        self.assertTrue(candidate_hint('Mobula7 with spare frame'))
        self.assertTrue(candidate_hint('Meteor75 Pro z etui'))

    def test_air75_keyboard_and_motor_listings_are_excluded(self):
        for title in (
            'Nuphy Air75 V1',
            'NuPhy Air75 V3',
            'Nuphy Air75 V3 bezprzewodowa klawiatura mechaniczna, Hot Swap aluminiowa',
            'Nuphy Air75 klaviatūra',
            'Klawiatura mechaniczna Air75',
            '2x silnik BetaFPV 0802 28000KV – Air75 II Champion',
            'Silniki do Air75',
        ):
            with self.subTest(title=title):
                self.assertFalse(candidate_hint(title))
                row = dict(product_type=tracking.MOBULA, title=title,
                           classification='LIKELY_MATCH_UNVERIFIED', asking_eur=70)
                self.assertEqual(assess(row)['deal_state'], 'UNSUITABLE')

        for title in ('Air75', 'BetaFPV Air75 II Champion',
                      'BetaFPV Air75 II Champion z zapasowymi silnikami'):
            self.assertTrue(candidate_hint(title), title)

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
