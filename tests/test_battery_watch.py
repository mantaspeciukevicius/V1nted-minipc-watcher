import unittest

import tracking


class BatteryWatch(unittest.TestCase):
    def test_exact_cell_count_and_capacity(self):
        for title in ('CNHL 500mah 1s 75c Lipo', 'Tattu 450 mAh 1S1P', '1S 300mAh PH2.0 LiHV battery'):
            self.assertTrue(tracking.battery_title(title), title)
        for title in ('LAVA 2S 550mAh LiHV', '1S/2S 550mAh LAVA', '1S 450mAh charger',
                      'Mobula7 drone with 1S 550mAh batteries', '1S 650mAh battery'):
            self.assertFalse(tracking.battery_title(title), title)

    def test_generic_titles_require_capacity_evidence_for_match(self):
        for title in ('1S battery', '1S akumuliatorius', '1S baterija'):
            with self.subTest(title=title):
                self.assertTrue(tracking.battery_candidate(title))
                self.assertFalse(tracking.battery_title(title))
                self.assertTrue(tracking.battery_title(title, '450mAh, jungtis BT2.0'))
                self.assertFalse(tracking.battery_title(title, '1S/2S 450mAh'))

    def test_minister_listing_requires_detail_specs(self):
        self.assertTrue(tracking.battery_candidate('Minister'))
        self.assertFalse(tracking.battery_title('Minister'))
        self.assertFalse(tracking.battery_title('MiniStar', 'LiHV 2S 500mAh'))
        self.assertFalse(tracking.battery_title('Minister', '500mAh'))
        self.assertTrue(tracking.battery_title(
            'Minister', 'For sale new ministar battery lihv 1s 500mah 75c 3.8v with bt2.0 connector 7pcs'))

    def test_brand_and_parts_bundles_need_working_1s_evidence(self):
        self.assertTrue(tracking.battery_candidate('Betafpv batteries'))
        self.assertFalse(tracking.battery_title('Betafpv batteries', 'Naudotos, ne visos veikia'))
        self.assertFalse(tracking.battery_title('Betafpv batteries', '1S 550mAh, ne visos veikia'))
        self.assertTrue(tracking.battery_title('Betafpv batteries', '4x 1S 550mAh BT2.0'))
        self.assertTrue(tracking.battery_candidate('Parts for Aira 65'))
        self.assertTrue(tracking.battery_title(
            'Parts for Aira 65', '9 beta FPV LIHV 260mAh batteries.\n5 Tatu 1s LIHV 3.8V 300mAh batteries.'))
        self.assertFalse(tracking.battery_title('Parts for Aira 65', '5 frames and propellers'))
