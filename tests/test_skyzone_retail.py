import unittest

from notifications import skyzone_price_comparison, skyzone_store_price


class SkyzoneRetailTests(unittest.TestCase):
    def test_used_percentage_compares_euros(self):
        record = dict(goggles_model='SKY04X PRO', skyzone_store_eur=500, asking_eur=350)
        self.assertIn('$548 (~€500) · 70% of new', skyzone_price_comparison(record))

    def test_missing_rate_keeps_dollars_only(self):
        self.assertEqual(skyzone_price_comparison(dict(goggles_model='SKY04X PRO', asking_eur=350)),
                         'Skyzone new: $548 before fees')

    def test_cobra_requires_exact_revision(self):
        self.assertIsNone(skyzone_store_price(dict(goggles_model='COBRA X', title='Skyzone Cobra X V3')))
        self.assertEqual(skyzone_store_price(dict(goggles_model='COBRA X', title='Skyzone Cobra X V4')), 292)
