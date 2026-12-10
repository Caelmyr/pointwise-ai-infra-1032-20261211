from unittest import TestCase

from expertmeter.capacity.contracts import Budget
from expertmeter.capacity.service import adjust_grid, cohort, difference, expert_detail, frontier, hot_fraction
from expertmeter.capacity.service import partition, rate, simulate, squeeze
from expertmeter.fragments.contracts import Window
from expertmeter.repository.service import calculate
from expertmeter.rle.service import packet
from expertmeter.traffic.examples import measurement


class TestCapacity(TestCase):
    def setUp(self):
        self.bitmap = calculate(measurement(), Window(5, 2))['tensor']
        self.minimum = simulate(self.bitmap, Budget(1, 2))

    def test_dispatch_ranks_exclude_invalid_padded_token(self):
        self.assertEqual(self.minimum['valid'], 4)
        self.assertEqual(self.minimum['admitted'], 2)
        self.assertEqual(self.minimum['dropped'], 2)
        self.assertEqual([r['rank'] for r in self.minimum['route']], [1, 2, 1, 3])
        self.assertEqual([r['token'] for r in self.minimum['route'] if not r['included']], [1, 3])
        self.assertEqual(rate(self.minimum), {'status': 'observed', 'acceptance': 0.5, 'rejection': 0.5, 'population': 4})

    def test_all_padded_no_division_and_no_dispatch(self):
        data = calculate([packet(1, 0, [(5, 0)])], Window(5, 2))['tensor']
        empty = simulate(data, Budget(1, 2))
        self.assertEqual(empty['route'], [])
        self.assertEqual(empty['valid'], 0)
        self.assertEqual(rate(empty), {'status': 'empty', 'acceptance': None, 'rejection': None, 'population': 0})
        self.assertEqual(hot_fraction(empty), {'fraction': None, 'expert': None, 'total': 0})

    def test_capacity_increase_removes_one_precise_drop(self):
        next_value = simulate(self.bitmap, Budget(2, 2))
        delta = difference(self.minimum, next_value)
        self.assertEqual(delta['dispatched'], [{'expert': 0, 'delta_dispatched': 1}])
        self.assertEqual(delta['old_capacity'], 1)
        self.assertEqual(delta['new_capacity'], 2)
        self.assertEqual(expert_detail(next_value, 0)['counters']['first_dropped'], 3)
        self.assertEqual(cohort(self.minimum, 1)['experts'][0]['expert'], 0)

    def test_frontier_and_window_follow_global_ranks(self):
        self.assertEqual(frontier(self.minimum), [{'expert': 0, 'last_admitted_token': 0, 'first_drop': 1},
                                                {'expert': 1, 'last_admitted_token': 2, 'first_drop': None}])
        section = squeeze(self.minimum, 1, 4)
        self.assertEqual(section, {'window': [1, 4], 'requested': 3, 'dispatched': 1, 'dropped': 2, 'tokens': [1, 2, 3]})
        self.assertEqual(hot_fraction(self.minimum), {'fraction': .75, 'expert': 0, 'total': 4})

    def test_driver_grid_deduplicates_capacities(self):
        plans = adjust_grid(self.bitmap, (4, 1, 2, 2), 2)
        self.assertEqual([row['capacity'] for row in plans], [1, 2, 4])
        self.assertEqual([row['dropped'] for row in plans], [2, 1, 0])
        self.assertEqual(partition(self.minimum, 2), [{'expert': 0, 'tokens': [0], 'count': 1},
                                                    {'expert': 1, 'tokens': [2], 'count': 1}])
        with self.assertRaisesRegex(ValueError, 'topology'):
            partition(self.minimum, 3)

    def test_order_and_active_expert_invariant(self):
        bad = {**self.bitmap, 'slots': list(reversed(self.bitmap['slots']))}
        with self.assertRaisesRegex(ValueError, 'not strictly increasing'):
            simulate(bad, Budget(1, 2))
        with self.assertRaisesRegex(ValueError, 'outside active'):
            simulate(self.bitmap, Budget(1, 1))
        with self.assertRaisesRegex(ValueError, 'number of local experts'):
            Budget(1, 0)
