import unittest

import tracking
from browser_source import candidate_hint


class ReceiverVariants(unittest.TestCase):
    def test_spacing_punctuation_and_suffixes(self):
        token = tracking.CURRENT.set(dict(tracking.DEFAULT, pcs=False, terms=list(tracking.RECEIVER_MODELS)))
        self.addCleanup(tracking.CURRENT.reset, token)
        for title, expected in {
            'Pioneer VSX534': 'vsx 534',
            'Pioneer VSX – 5 3 4': 'vsx 534',
            'Pioneer VSX.535 D A B': 'vsx 535',
            'VSX535DAB': 'vsx 535',
            'Onkyo TXSR494': 'tx sr494',
            'Onkyo TX - S R 4 9 4': 'tx sr494',
            'VSX S 5 2 0 D': 'vsx s520d',
            'Onkyo TX.L 50': 'tx l50',
            'Integra D S X 3': 'dsx 3',
            'Remote for Pioneer VSX-534': None,
            'Onkyo TX-SR494 pultas': None,
            'VSX5340': None,
        }.items():
            with self.subTest(title=title):
                self.assertEqual(tracking.term_match(title), expected)
                self.assertEqual(candidate_hint(title), expected is not None)
