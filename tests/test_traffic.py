import random
from unittest import TestCase

from expertmeter.traffic.examples import long_words, measurement, splits
from expertmeter.traffic.service import bench, cuts, fragment_bytes, fuzz, inspect_samples, loss_boundary
from expertmeter.traffic.service import mask_trace, source_cap, topology_counts


class TestTraffic(TestCase):
    def test_tail_shorter_than_fragment_width_is_retained(self):
        source = topology_counts(199, 7)
        self.assertEqual(source['total'], 199)
        self.assertEqual(source['shards'], 3)
        self.assertEqual(source['expected_padding'], 23)
        self.assertEqual(source['seen_padding'], 23)
        self.assertEqual(source['seen_valid'], 176)
        self.assertEqual(source_cap(17)['removed_masked'], 2)

    def test_seeded_splits_reproduce_and_never_change_global_state(self):
        baseline = random.getstate()
        stream = b''.join(long_words())
        first = list(splits(stream, 6, 8))
        self.assertEqual(first, list(splits(stream, 6, 8)))
        self.assertNotEqual(first, list(splits(stream, 6, 17)))
        self.assertEqual(b''.join(first), stream)
        self.assertEqual(fragment_bytes(6, 8)['sizes'], list(map(len, first)))
        self.assertEqual(random.getstate(), baseline)

    def test_equal_length_samples_hide_different_evidence(self):
        describes = inspect_samples()
        self.assertEqual(describes['bytes'][0], describes['bytes'][1])
        self.assertEqual(describes['frames'], [2, 2])
        self.assertEqual(describes['regular_offsets'], describes['counterexample_offsets'])
        grid = mask_trace(2)
        self.assertEqual(grid['complete'][-1]['pad'], 1)
        self.assertEqual(grid['overlap'][-1]['holes'], 1)

    def test_varint_fault_replay_observes_incomplete_last_record(self):
        a, b = long_words()
        report = cuts([0, len(a), len(a + b) - 1, len(a + b)])
        self.assertEqual(report['reports'][0]['holes'], [[0, 139]])
        self.assertEqual(report['reports'][1]['valid'], 130)
        self.assertEqual(report['reports'][2]['errors'], {'truncated_frame': 1})
        self.assertEqual(report['reports'][3]['holes'], [])
        self.assertEqual(report['reports'][3]['valid'], 137)

    def test_bench_includes_actual_token_count_and_masks(self):
        result = bench(31, 2)
        self.assertEqual(result['tokens'], 31)
        self.assertEqual(result['valid'], 27)
        self.assertEqual(result['pad'], 4)
        self.assertGreater(result['p95_ms'], 0)
        self.assertGreater(result['peak_bytes'], 0)
        self.assertGreater(result['tokens_per_second'], 0)

    def test_fuzz_and_capacity_sample_run_real_routes(self):
        probe = fuzz(4, 9)
        self.assertEqual(probe, {'assertions': 15, 'seed': 9, 'examples': 3})
        self.assertEqual(loss_boundary(1)['drop_positions'], [1, 3])
        self.assertEqual(loss_boundary(2)['drop_positions'], [3])
        self.assertEqual(loss_boundary(3)['overflow'], 0)
