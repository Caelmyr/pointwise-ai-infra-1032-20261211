from unittest import TestCase

from expertmeter.fragments.contracts import Window
from expertmeter.fragments.service import count_sources, fragment_breakdown, fragment_fingerprints, read, selected_runs
from expertmeter.fragments.service import shard_geometry, show_fragment_window, source_index
from expertmeter.rle.service import packet
from expertmeter.traffic.examples import measurement


class TestFragments(TestCase):
    def test_duplicate_frame_retains_first_offset(self):
        rows = list(measurement())
        source, stats = read([rows[0], rows[1], rows[0]], Window(5, 2))
        self.assertEqual(len(source), 4)
        self.assertEqual(stats['duplicated_frames'], 1)
        self.assertEqual(stats['rejected_frames'], {})
        self.assertEqual(source[0].evidence, (0, len(rows[0])))
        self.assertEqual(count_sources(source), {'frames': 2, 'represented_bytes': len(b''.join(rows))})

    def test_conflicting_overlap_marks_slots_ambiguous_with_both_ranges(self):
        one = packet(1, 0, [(2, 1)])
        other = packet(1, 0, [(2, 2)])
        decoded, report = read([one, other], Window(2, 2))
        self.assertEqual(report['rejected_frames'], {})
        self.assertEqual(report['mismatches'][0]['ranges'], [[0, len(one)], [len(one), len(one + other)]])
        self.assertEqual(len(decoded), 2)
        symbols = sorted((lane.low, lane.symbol) for lane in decoded)
        self.assertEqual(symbols, [(0, 1), (0, 2)])
        from expertmeter.bitmap.service import arrange
        tensor = arrange(decoded, 2)
        self.assertEqual(tensor['ambiguous'], 2)
        self.assertEqual(tensor['valid'], 0)
        for slot in tensor['slots']:
            self.assertEqual(slot['state'], 'ambiguous')
            self.assertEqual([claim['proof'] for claim in slot['claims']],
                             [(0, len(one)), (len(one), len(one + other))])
            self.assertIsNone(slot['expert'])

    def test_distinct_extent_overlap_is_ambiguous_only_on_shared_slots(self):
        left = packet(0, 0, [(3, 1)])
        right = packet(1, 1, [(2, 2)])
        decoded, report = read([left, right], Window(4, 2))
        self.assertEqual(report['rejected_frames'], {})
        from expertmeter.bitmap.service import arrange
        tensor = arrange(decoded, 4)
        states = ['gap' if slot is None else slot['state'] for slot in tensor['slots']]
        self.assertEqual(states, ['valid', 'ambiguous', 'ambiguous', 'gap'])
        self.assertEqual(tensor['holes'], [[3, 4]])
        self.assertEqual(tensor['unresolved'], [[1, 4]])
        self.assertEqual(tensor['slots'][0]['expert'], 0)
        self.assertEqual(tensor['slots'][1]['claims'][0]['shard'], 0)

    def test_missing_topology_and_bad_extents_are_independent(self):
        shape = Window(5, 2)
        one = packet(0, 4, [(2, 1)])
        two = packet(1, 0, [(2, 3)])
        good = packet(2, 0, [(2, 2)])
        rows, view = read([one, two, good], shape)
        self.assertEqual(view['rejected_frames'], {'fragment_beyond_window': 1, 'fragment_expert_outside_window': 1})
        self.assertEqual(view['shard_sizes'], [[2, 2]])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].evidence, (len(one + two), len(one + two + good)))

    def test_show_window_uses_half_open_intersections(self):
        rows, brief = read(measurement(), Window(5, 2))
        found = show_fragment_window(rows, 1, 3)
        self.assertEqual([item['intersects'] for item in found], [[1, 2], [2, 3]])
        self.assertEqual([item['shard'] for item in show_fragment_window(rows, 1, 3, 1)], [1])
        self.assertEqual(fragment_breakdown(rows, brief)['accepted_runs'], 4)
        self.assertEqual(shard_geometry(rows)[1]['ranges'], [[2, 5]])

    def test_source_index_uses_actual_quoted_packet_range(self):
        complete = list(measurement())
        captured, _ = read(complete, Window(5, 2))
        source = source_index(captured, len(complete[0]))
        self.assertEqual(source[0]['shard'], 1)
        self.assertEqual(source[0]['token_ranges'], [[2, 3], [3, 4], [4, 5]])
        self.assertEqual(source_index(captured, len(b''.join(complete))), [])
        self.assertEqual(fragment_fingerprints(captured)[0]['runs'], [(2, 1)])

    def test_selected_runs_exclude_padding(self):
        rows, _ = read(measurement(), Window(5, 2))
        self.assertEqual([row['tokens'] for row in selected_runs(rows, 1)], [[2, 3]])
        self.assertEqual([row['tokens'] for row in selected_runs(rows, 0)], [[0, 2], [3, 4]])
        with self.assertRaisesRegex(ValueError, 'expert'):
            selected_runs(rows, -1)
