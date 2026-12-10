from unittest import TestCase

from expertmeter.bitmap.service import compare_tensor, density, exact_window, masked_window, prove_range
from expertmeter.bitmap.service import runs_for_expert, summarize, validate_bitmap
from expertmeter.fragments.contracts import Window
from expertmeter.repository.service import calculate
from expertmeter.traffic.examples import measurement


class TestBitmap(TestCase):
    def setUp(self):
        self.window = Window(5, 2)
        self.full = calculate(measurement(), self.window)['tensor']
        self.overlap = calculate(measurement(True), self.window)['tensor']

    def test_zero_value_is_a_present_padding_slot(self):
        self.assertEqual(self.full['valid'], 4)
        self.assertEqual(self.full['padding'], 1)
        self.assertEqual(self.full['holes'], [])
        self.assertEqual(self.full['slots'][-1]['expert'], None)
        self.assertFalse(self.full['slots'][-1]['mask'])
        self.assertEqual(self.full['mask_ranges'], [{'begin': 0, 'stop': 4, 'state': 'valid'},
                                                   {'begin': 4, 'stop': 5, 'state': 'padding'}])

    def test_present_padding_and_missing_slot_have_different_semantics(self):
        found = masked_window(self.overlap, 3, 5)
        self.assertEqual(found['values'], [None, None])
        self.assertEqual(found['present'], [True, False])
        self.assertEqual(found['mask'], [False, None])
        self.assertEqual(found['state'], ['padding', 'gap'])
        self.assertEqual(self.overlap['overwrites'], 1)
        self.assertEqual(self.overlap['ambiguous'], 1)
        self.assertEqual(self.overlap['holes'], [[4, 5]])
        self.assertEqual(self.overlap['unresolved'], [[1, 2], [4, 5]])
        conflict = self.overlap['slots'][1]
        self.assertEqual(conflict['state'], 'ambiguous')
        self.assertIsNone(conflict['expert'])
        self.assertIsNone(conflict['mask'])
        self.assertEqual([claim['proof'] for claim in conflict['claims']], [(0, 7), (7, 18)])
        self.assertEqual({claim['symbol'] for claim in conflict['claims']}, {1, 2})

    def test_proof_locates_expert_after_mask_filtering(self):
        overview = runs_for_expert(self.full, 1)
        self.assertEqual(overview['tokens'], [2])
        proof = prove_range(self.full, 2, 4)
        self.assertEqual(proof['proof'], overview['proof'])
        self.assertEqual(proof['valid'], 2)
        self.assertEqual(proof['covered'], 2)
        with self.assertRaises(ValueError):
            prove_range(self.full, 4, 6)

    def test_compare_reports_semantics_without_physical_source_noise(self):
        delta = compare_tensor(self.full, self.overlap)
        self.assertEqual([item['token'] for item in delta['changed_slots']], [1, 2, 3, 4])
        first, *_, last = delta['changed_slots']
        self.assertEqual(first, {'token': 1, 'old': [True, 0], 'new': [None, None]})
        self.assertEqual(last, {'token': 4, 'old': [False, None], 'new': None})
        self.assertEqual(compare_tensor(self.full, self.full)['changed_slots'], [])
        with self.assertRaisesRegex(ValueError, 'different window'):
            compare_tensor(self.full, {'tokens': 2})

    def test_density_counts_short_tail_and_gaps(self):
        rows = density(self.overlap, 2)
        self.assertEqual(rows[0], {'start': 0, 'stop': 2, 'valid': 1, 'holes': 0, 'pad': 0, 'ambiguous': 1})
        self.assertEqual(rows[1], {'start': 2, 'stop': 4, 'valid': 1, 'holes': 0, 'pad': 1, 'ambiguous': 0})
        self.assertEqual(rows[2], {'start': 4, 'stop': 5, 'valid': 0, 'holes': 1, 'pad': 0, 'ambiguous': 0})
        self.assertEqual(summarize(self.overlap)['missing'], 1)
        self.assertEqual(summarize(self.overlap)['ambiguous'], 1)

    def test_bitmap_audits_detect_counter_error(self):
        self.assertEqual(validate_bitmap(self.full)['valid'], 4)
        with self.assertRaisesRegex(ValueError, 'population'):
            validate_bitmap({**self.full, 'valid': 5})
        self.assertEqual(exact_window(self.full, 1, 4)['mask'], [True] * 3)
        with self.assertRaisesRegex(ValueError, 'missing or ambiguous'):
            exact_window(self.overlap, 3, 5)
