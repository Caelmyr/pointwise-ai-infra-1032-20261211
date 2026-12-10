from unittest import TestCase

from expertmeter.rle.contracts import MAX_VARINT, RECORD, VERSION
from expertmeter.rle.decode import Leb128, Reader
from expertmeter.rle.service import frames, inspect, packet, varint
from expertmeter.traffic.examples import long_words


class TestRle(TestCase):
    def test_split_at_all_positions_in_multibyte_fields(self):
        data = b''.join(long_words())
        expected = inspect([data])
        self.assertEqual(expected[0]['words'], [[130, 1], [2, 0]])
        self.assertEqual(expected[1]['words'], [[7, 130]])
        for split in range(len(data)):
            with self.subTest(split=split):
                actual = inspect([data[:split], b'', data[split:]])
                self.assertEqual(actual, expected)
        self.assertEqual(expected[1]['range'][-1], len(data))

    def test_invalid_varint_recovers_after_marker(self):
        corrupt = bytes((RECORD, VERSION, 128, 0))
        remainder = packet(1, 0, [(1, 1)])
        results = list(frames([corrupt + remainder[:2], remainder[2:]]))
        self.assertEqual(results[0].reason, 'varint_noncanonical')
        self.assertEqual(results[0].stop, len(corrupt))
        self.assertEqual(results[1].begin, len(corrupt))
        self.assertEqual(results[1].runs[0].symbol, 1)

    def test_marker_is_legal_as_varint_data(self):
        case = packet(31, 31, [(31, 31)])
        [decoded] = frames([case[:3], case[3:]])
        self.assertEqual((decoded.shard, decoded.first), (31, 31))
        self.assertEqual(decoded.runs[0].length, 31)
        self.assertEqual(decoded.runs[0].symbol, 31)

    def test_maximum_value_and_overflow(self):
        parser = Leb128()
        for prefix in varint(MAX_VARINT)[:-1]:
            self.assertIsNone(parser.accept(prefix))
        self.assertEqual(parser.accept(varint(MAX_VARINT)[-1]), MAX_VARINT)
        [issue] = frames([bytes((RECORD, VERSION)) + b'\x80' * 5])
        self.assertEqual(issue.reason, 'varint_overflow')
        self.assertEqual(issue.begin, 0)

    def test_frame_limit_cuts_before_allocating_body(self):
        message = packet(1, 0, [(1, 1), (2, 2)])
        reader = Reader(max_runs=1)
        pieces = list(reader.read(message[:5]))
        self.assertEqual(pieces[0].reason, 'run_count_limit')
        self.assertEqual(reader.values, [])
        self.assertEqual(reader.mode, 'separator')
        self.assertIsNone(reader.finish())

    def test_truncation_preserves_first_complete_frame(self):
        one, two = long_words()
        good, failed = frames([one, two[:-1]])
        self.assertEqual(good.stop, len(one))
        self.assertEqual(failed.begin, len(one))
        self.assertEqual(failed.stop, len(one + two) - 1)
        self.assertEqual(failed.reason, 'truncated_frame')
