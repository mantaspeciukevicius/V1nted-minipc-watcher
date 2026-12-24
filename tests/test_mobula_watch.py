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
        for title, model in (('Meteor65 Pro II', 'Meteor65'), ('Meteor75 Pro II', 'Meteor75')):
            self.assertIn(title.removesuffix(' II'), tracking.WHOOP_ROTATING)
            self.assertTrue(tracking.extra_whoop_query(title.removesuffix(' II')))
            self.assertEqual(tracking.mobula_model(title), model)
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

    def test_localized_parts_and_defective_whoops_are_excluded(self):
        for title in (
            'Pudełko FPV BetaFPV Air65 Air75 Meteor65 Meteor75 PRO II Nitros-111 BI-JN',
            'Pudelko do Air65',
            'Walizka transportowa Meteor75 Pro',
            '3D spausdintas lagaminas BetaFPV Air65 II',
            'Dėžutė Air75',
            'Nowe Śmigła FPV Gemfan 35mms-2 1mm Tiny Whoop Meteor65 Pro PC',
            'Smigla do Meteor65',
            'Ładowarka do Mobula7',
            'Akumulatory do Air75',
            'Sraigtai Meteor65',
            'Air65 uszkodzony',
        ):
            with self.subTest(title=title):
                self.assertFalse(candidate_hint(title))
                row = dict(product_type=tracking.MOBULA, title=title,
                           classification='LIKELY_MATCH_UNVERIFIED', asking_eur=70)
                self.assertEqual(assess(row)['deal_state'], 'UNSUITABLE')

        self.assertFalse(tracking.mobula_candidate('BetaFPV Air65', 'Tylko pudełko.'))
        self.assertFalse(tracking.mobula_candidate('Meteor65 Pro', 'Dron nie jest w zestawie.'))
        self.assertFalse(tracking.mobula_candidate('Air75', 'Sprzedaję na części.'))
        self.assertFalse(tracking.mobula_candidate('Betafpv Air75', 'W dronie nie działa kamera.'))
        for title in (
            'BetaFPV Air65 z pudełkiem',
            'Meteor65 Pro + śmigła',
            'Air75 su dėžute',
            'BetaFPV Meteor75 Pro II RTF Kit',
            'Betafpv Air75 – DJI O4 Lite nowy EU + RCinPower 27000KV + 8 baterii LAVA',
        ):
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
