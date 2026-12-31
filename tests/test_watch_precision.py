import unittest

import tracking
from browser_source import candidate_hint


class WatchPrecision(unittest.TestCase):
    def setUp(self):
        token = tracking.CURRENT.set(dict(tracking.DEFAULT, pcs=False, terms=[
            'rapidfire', 'tbs fusion', 'stokke tripp trapp', 'vsx s520',
        ]))
        self.addCleanup(tracking.CURRENT.reset, token)

    def test_false_positives_are_excluded_from_discovery_and_existing_matches(self):
        for title in (
            'Parkside rapidfire 2.2 screwdriver', 'Corsair K65 Rapidfire RGB',
            'Shimano SLX Rapidfire Plus', 'Rapidfire Jeans Spodnie',
            'Rapidfire tamsiai mėlynas dryžuotas megztinis XXL',
            'Automobilinė kėdutė Stokke Tripp Trapp', 'Stokke Tripp Trapp car seat ISOFIX',
            'Stokke Tripp Trapp gultukas', 'Stokke Tripp Trapp Newborn Set',
            'Parduodu maitinimo kėdutę. Tripp Trapp tipo', 'Pioneer VSX-S520 pultas',
        ):
            with self.subTest(title=title):
                self.assertFalse(candidate_hint(title))
                self.assertFalse(tracking.enabled(dict(product_type=tracking.CUSTOM, title=title)))

    def test_genuine_titles_still_match(self):
        for title in (
            'ImmersionRC RapidFire', 'Analog module Rapid Fire', 'Rapid-fire FPV',
            'TBS Fusion', 'Stokke Tripp Tarpp kėdutė',
            'Stokke Tripp Trapp Extended Gliders V3',
            'Stokke Tripp Trapp su padėklu', 'Pioneer VSX-S520 with remote',
        ):
            with self.subTest(title=title):
                self.assertTrue(candidate_hint(title))
