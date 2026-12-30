import os
import unittest
from unittest.mock import patch

from monitor import in_buyer_scope


class ChairWatchTests(unittest.TestCase):
    @patch.dict(os.environ, {'BUYER_MARKET': 'LT', 'ALLOWED_SELLER_COUNTRIES': 'LT,PL'})
    def test_chair_requires_lithuanian_location(self):
        chair = dict(id='vinted:1', title='Stokke Tripp-Trapp',
                     source='authorized_browser_detail', url='https://www.vinted.lt/items/1')
        self.assertFalse(in_buyer_scope(chair))
        self.assertFalse(in_buyer_scope(dict(chair, seller_country='PL')))
        self.assertTrue(in_buyer_scope(dict(chair, seller_country='LT')))
        self.assertTrue(in_buyer_scope(dict(chair, id='skelbiu:1', seller_location='Vilnius')))
        self.assertFalse(in_buyer_scope(dict(chair, id='skelbiu:1')))
        self.assertTrue(in_buyer_scope(dict(chair, title='TBS Fusion', seller_country='PL')))
