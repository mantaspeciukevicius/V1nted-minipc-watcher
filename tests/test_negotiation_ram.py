import os, unittest
from unittest.mock import patch
from cpu_policy import parse, assessment
from configuration import evidence
from notifications import format_alert
class NegotiationRamTests(unittest.TestCase):
 def test_compact_m2_storage(self):
  self.assertEqual(parse('NiPoGi Mini PC N100 16GB RAM+256GB M.2 SSD')[0:2],('N100',16))
 def test_storage_variants(self):
  for storage in ['256GB M.2 SSD','256 GB M2 NVMe','256GB SSD']:
   self.assertEqual(parse('N100 16GB RAM+'+storage)[1],16)
 def test_insufficient_installed(self):
  self.assertEqual(parse('N100 8GB RAM+256GB M.2 SSD supports up to 16GB')[2],'REJECTED')
 def test_conflicting_memory(self):
  self.assertIsNone(parse('N100 8GB RAM or 16GB RAM 256GB M.2 SSD')[1])
 def test_supported_memory_layout_is_not_installed_ram(self):
  for specs in ('supports 2x8GB RAM', 'supports DDR5 16 GB RAM',
                'supports 8GB or 16GB RAM', 'palaiko iki 8GB + 8GB RAM',
                'RAM upgradable to 32 GB', 'Memory: 16 GB (maximum)', '16GB (upgradable)'):
   with self.subTest(specs=specs):
    self.assertEqual(parse(f'N100 {specs}'), ('N100', None, 'NEEDS_MANUAL_REVIEW'))

 def test_upgradable_limit_preserves_installed_capacity(self):
  self.assertEqual(parse('N100 8 GB installed RAM, expandable to 16 GB'),
                   ('N100', 8, 'REJECTED'))
  self.assertEqual(parse('N100 16 GB RAM (upgradable to 32 GB)')[:2], ('N100', 16))

 def test_excluded_ram_and_shortened_choices_require_review(self):
  for specs in ('RAM 16 GB not included', 'RAM: 2x8 GB (not installed)',
                '16/32 GB RAM', '16–32 GB RAM', '16 or 32 GB RAM'):
   with self.subTest(specs=specs):
    self.assertEqual(parse(f'N100 {specs}'), ('N100', None, 'NEEDS_MANUAL_REVIEW'))

 def test_storage_label_on_next_line_preserves_ram(self):
  self.assertEqual(parse('N100\n16 GB\nStorage: 256 GB')[:2], ('N100', 16))

 def test_defect_denial_does_not_remove_other_defect_evidence(self):
  self.assertNotIn('DEFECTIVE', evidence('The computer is not defective.'))
  self.assertIn('DEFECTIVE', evidence('The computer is not defective, but the power connector is broken.'))

 def test_non_ram_capacity_does_not_qualify(self):
  for specs in ('256 GB PCIe 3.0 NVMe SSD', 'SSD M.2 256GB', '16 GB VRAM', '2x8 GB SSD',
                '16 GB shared graphics memory', '16 GB USB flash drive', 'SSD 128/256 GB'):
   with self.subTest(specs=specs):
    self.assertEqual(parse(f'N100 {specs}'), ('N100', None, 'NEEDS_MANUAL_REVIEW'))
    self.assertEqual(parse(f'N100 16GB RAM; {specs}')[:2], ('N100', 16))

 def test_other_cpu_family_can_conflict_with_approved_model(self):
  for other_cpu in ('Celeron N5105', 'Core i5-6500T', 'Ryzen 5 3500U', 'Ryzen 5 2400GE', 'Ryzen 7 7840HS'):
   with self.subTest(other_cpu=other_cpu):
    self.assertEqual(parse(f'Mini PC Intel N100 / {other_cpu}, 16GB RAM'),
                     (None, 16, 'NEEDS_MANUAL_REVIEW'))

 def test_configuration_options_with_prefixed_euros(self):
  self.assertEqual(parse('N100 16GB RAM; €110 / €150')[2], 'NEEDS_MANUAL_REVIEW')
  self.assertEqual(parse('N100 16GB RAM; €110 / 110.00 EUR')[2], 'LIKELY_MATCH_UNVERIFIED')

 def test_variant_prices_keep_current_asking_amounts_only(self):
  self.assertIn('MULTIPLE_CONFIGURATION_PRICES', evidence('16GB RAM EUR 110 / EUR 150'))
  self.assertIn('MULTIPLE_CONFIGURATION_PRICES', evidence('16GB RAM 110,00\u00a0€ / 150,00\u00a0€'))
  self.assertIn('MULTIPLE_CONFIGURATION_PRICES',
                evidence('16GB RAM €110 + shipping €5, or 32GB RAM €150'))
  self.assertNotIn('MULTIPLE_CONFIGURATION_PRICES',
                   evidence('16GB RAM, paid €180 originally, now €110 plus Shipping: from €5'))

 def test_vinted_fee_total_is_not_a_second_configuration_price(self):
  for display in ('€135.67\n\n€143.15incl. Vinted fee',
                  '135,67 €\n\n143,15 €įsk. Vinted mokestį',
                  '135,67\u00a0€\n143,15\u00a0€inkl. Vinted-Gebühr',
                  '€\u00a0135,67\n€\u00a0143,15incl. Vinted-kosten'):
   with self.subTest(display=display):
    self.assertEqual(parse(f'Mini PC\n{display}\nIntel N150\n12 GB RAM DDR5'),
                     ('N150', 12, 'LIKELY_MATCH_UNVERIFIED'))

 def test_negotiation_band(self):
  with patch.dict(os.environ,{'NEGOTIATION_MARGIN_PERCENT':'20','MAX_ASKING_PRICE_EUR':'175'}):
   for amount,state in [(120,'WITHIN_CPU_TARGET'),(140,'NEGOTIATION_CANDIDATE'),(144,'NEGOTIATION_CANDIDATE'),(145,'ABOVE_CPU_TARGET'),(180,'ABOVE_HARD_LIMIT')]:
    self.assertEqual(assessment('N100',amount,'VERIFIED_MATCH')['deal_state'],state)
 def test_uncertain_not_promoted(self):
  self.assertEqual(assessment('N100',140,'NEEDS_MANUAL_REVIEW')['deal_state'],'CONFIGURATION_REVIEW')
 def test_alert_explains_negotiation(self):
  with patch.dict(os.environ,{'NEGOTIATION_MARGIN_PERCENT':'20'}): body=format_alert({'cpu':'N100','ram_gb':16,'asking_eur':140,'classification':'VERIFIED_MATCH'},'NEW_UNVERIFIED_CANDIDATE')
  self.assertIn('NEGOTIATION OPTION',body)

 def test_near_target_alert_once_and_sold_excluded(self):
  import tempfile
  from pathlib import Path
  import monitor as m
  with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{'DATABASE_PATH':tmp+'/test.sqlite','NEGOTIATION_MARGIN_PERCENT':'20','ENABLE_AUTHORIZED_DIRECT_CHECKS':'true','MAX_ASKING_PRICE_EUR':'175'}), patch.object(m,'ROOT',Path(tmp)):
   c=m.db()
   try:
    def row(availability='UNKNOWN'):
     return m.normalize(c,dict(url='https://www.skelbiu.lt/skelbimai/nipogi-mini-pc-88410680.html',title='NiPoGi Mini PC',description='Intel N100 16GB RAM+256GB M.2 SSD',price=140,currency='EUR',availability=availability),'skelbiu_detail')
    self.assertEqual(m.observe(c,row(),'1')[0],'NEW_UNVERIFIED_CANDIDATE')
    self.assertEqual(m.observe(c,row(),'2')[0],'NO_CHANGE')
    self.assertEqual(m.observe(c,row('SOLD'),'3')[0],'NO_CHANGE')
   finally: c.close()
