"""End-to-end regressions for cross-shard windows and one device task per cycle."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import TestCase

from expertmeter.bitmap.service import arrange, masked_window
from expertmeter.fragments.contracts import Window
from expertmeter.rle.contracts import MAX_FRAME_BYTES, Reject
from expertmeter.rle.decode import Reader, Leb128
from expertmeter.rle.service import frames, packet, varint
from expertmeter.repository.service import Repository, calculate
from expertmeter.rehearsal.service import Lab, window_status
from expertmeter.server import api
from expertmeter.traffic.examples import long_words, measurement

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / 'examples'
WORKER = Path(__file__).resolve().parent / 'replay_worker.py'


def example_bytes(name):
    return (EXAMPLES / f'{name}.routes').read_bytes()


class TestCrossShardWindow(TestCase):
    def test_examples_are_invariant_under_arbitrary_chunking(self):
        cases = {('complete', Window(5, 2)), ('overlap', Window(5, 2)),
                 ('wide-varints', Window(139, 130))}
        for name, window in cases:
            with self.subTest(example=name):
                payload = example_bytes(name)
                whole = calculate([payload], window)
                for width in (1, 2, 3, 7, len(payload)):
                    cuts = [payload[i:i + width] for i in range(0, len(payload), width)]
                    self.assertEqual(calculate(cuts, window), whole)

    def test_wide_varints_decode_multibyte_lengths_runs_and_experts(self):
        data = example_bytes('wide-varints')
        decoded = [f for f in frames([data]) if not isinstance(f, Reject)]
        self.assertEqual([[w.length for w in decoded[0].runs]], [[130, 2]])
        self.assertEqual(decoded[1].runs[0].symbol, 130)
        tensor = calculate([data], Window(139, 130))['tensor']
        self.assertEqual(tensor['valid'], 137)
        self.assertEqual(tensor['padding'], 2)
        self.assertEqual(tensor['holes'], [])
        self.assertEqual(tensor['slots'][0]['state'], 'valid')
        self.assertEqual(tensor['slots'][129]['state'], 'valid')
        self.assertEqual(tensor['slots'][130]['state'], 'padding')
        self.assertEqual(tensor['slots'][138]['expert'], 129)

    def test_overlap_conflict_and_tail_hole_never_register_as_routes(self):
        window = Window(5, 2)
        payload = example_bytes('overlap')
        for width in (1, len(payload)):
            with self.subTest(chunk=width):
                tensor = calculate([payload[i:i + width] for i in range(0, len(payload), width)],
                                   window)['tensor']
                states = ['gap' if s is None else s['state'] for s in tensor['slots']]
                self.assertEqual(states, ['valid', 'ambiguous', 'valid', 'padding', 'gap'])
                conflict = tensor['slots'][1]
                self.assertIsNone(conflict['expert'])
                self.assertEqual(sorted(tuple(c['proof']) for c in conflict['claims']),
                                 [(0, 7), (7, 18)])
                self.assertEqual(tensor['holes'], [[4, 5]])
                self.assertEqual(tensor['unresolved'], [[1, 2], [4, 5]])
                self.assertEqual(tensor['valid'], 2)
                self.assertEqual(tensor['padding'], 1)
                self.assertEqual(tensor['ambiguous'], 1)
                view = masked_window(tensor, 0, 5)
                self.assertEqual(view['ambiguous'], [1])
                self.assertEqual(view['state'][1], 'ambiguous')

    def test_byte_identical_resend_is_adopted_once_even_from_another_offset(self):
        window = Window(5, 2)
        first, second = measurement()
        shifted = b'\x00' + first  # same shard, start and content, new byte range
        rows, stats = calculate_raw(first + shifted + second, window)
        self.assertEqual(stats['duplicated_frames'], 1)
        self.assertEqual(stats['mismatches'], [])
        tensor = arrange(rows, window.tokens)
        self.assertEqual(tensor['ambiguous'], 0)
        self.assertEqual(tensor['valid'], 4)

    def test_truncated_frame_is_diagnostic_and_leaves_holes(self):
        one, two = long_words()
        results = list(frames([one, two[:-1]]))
        self.assertIsInstance(results[1], Reject)
        self.assertEqual(results[1].reason, 'truncated_frame')
        tensor = calculate([one + two[:-1]], Window(139, 130))['tensor']
        self.assertEqual(tensor['holes'], [[132, 139]])
        self.assertEqual(tensor['unresolved'], [[132, 139]])
        self.assertEqual(tensor['valid'], 130)

    def test_half_frame_byte_cap_bounds_retained_state(self):
        reader = Reader()
        reader.mode = 'fields'
        reader.begin = 1
        reader.shard = reader.first = 0
        reader.run_count = 4096
        reader.run_length = None
        reader.values = []
        reader.word = Leb128()
        reader.frame_bytes = MAX_FRAME_BYTES
        events = list(reader.read(b'\x01'))
        self.assertEqual([e.reason for e in events if isinstance(e, Reject)], ['frame_too_large'])
        self.assertEqual(reader.mode, 'separator')
        self.assertEqual(reader.frame_bytes, 0)
        self.assertIsNone(reader.finish())

    def test_conflict_evidence_survives_ingest_and_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Repository(Path(tmp) / 'm.db')
            saved = repo.ingest('ov', Window(5, 2), [example_bytes('overlap')])
            report = repo.get('ov')
            self.assertEqual(report['revision'], saved['revision'])
            evidence = repo.evidence('ov', 0, 5)
            self.assertEqual(evidence['ambiguous'], [1])
            self.assertEqual(evidence['valid'], 2)
            self.assertEqual(evidence['padding'], 1)
            self.assertEqual([list(span) for span in evidence['proof']], [[0, 7], [7, 18]])


def calculate_raw(stream, window):
    from expertmeter.fragments.service import read
    return read([stream], window)


class TestReplayWindowGate(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.repo = Repository(self.path / 'windows.db')
        self.lab = Lab(self.repo, self.path / 'replay.db')
        self.repo.ingest('full', Window(5, 2), measurement())
        self.repo.ingest('ov', Window(5, 2), measurement(True))

    def test_contention_requires_full_verified_window(self):
        with self.assertRaisesRegex(ValueError, 'window_unresolved'):
            self.lab.launch('blocked', 'ov', 1)
        self.assertEqual(self.lab.history('blocked')['launches'], [])
        receipt = self.lab.launch('ok', 'full', 1)
        self.assertEqual(receipt['result']['dropped_tokens'], [1, 3])
        self.assertTrue(receipt['result']['window']['complete'])

    def test_isolated_replay_reports_unresolved_without_filling_it(self):
        receipt = self.lab.launch('cold', 'ov', 1, mode='isolated', expert=1)
        self.assertEqual(receipt['result']['expert_output'], [])
        self.assertFalse(receipt['result']['window']['complete'])
        self.assertEqual(receipt['result']['window']['unresolved'], [[1, 2], [4, 5]])
        self.assertEqual(receipt['result']['window']['ambiguous_tokens'], [1])
        self.assertEqual(self.lab.explain(receipt['launch'])['unknown'], ['drop_count'])

    def test_window_status_classifies_all_four_slot_kinds(self):
        status = window_status(self.repo.get('ov')['report']['tensor'])
        self.assertFalse(status['complete'])
        self.assertEqual(status['ambiguous_tokens'], [1])


class TestLegacyReopen(TestCase):
    def test_legacy_journal_migrates_while_receipts_stay_readable(self):
        import sqlite3
        from expertmeter.rehearsal.queue import PlaybackJournal
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = Path(tmp.name) / 'replay.db'
        # Build a legacy log with the old schema: no UNIQUE on cycle, two
        # launches in one cycle plus a second cycle.
        with sqlite3.connect(db) as conn:
            conn.execute('''CREATE TABLE replay (
                launch INTEGER PRIMARY KEY AUTOINCREMENT,
                cycle TEXT NOT NULL,
                immutable TEXT NOT NULL
            )''')
            conn.execute("INSERT INTO replay VALUES (1,'incident','{\"a\":1}')")
            conn.execute("INSERT INTO replay VALUES (2,'incident','{\"a\":2}')")
            conn.execute("INSERT INTO replay VALUES (3,'other','{\"a\":3}')")
        journal = PlaybackJournal(db)
        # Both old receipts remain readable, including the duplicated cycle.
        self.assertEqual(journal.fetch(1), {'launch': 1, 'a': 1})
        self.assertEqual(journal.fetch(2), {'launch': 2, 'a': 2})
        self.assertEqual(journal.fetch(3), {'launch': 3, 'a': 3})
        self.assertEqual(journal.history('incident'), [1, 2])
        # New reservations enforce one device task per cycle.
        receipt, committed = journal.reserve('incident', {'a': 9})
        self.assertFalse(committed)
        self.assertEqual(receipt, {'launch': 1, 'a': 1})
        receipt, committed = journal.reserve('fresh', {'a': 4})
        self.assertTrue(committed)
        with sqlite3.connect(db) as conn:
            self.assertTrue(any(row[0] == 'replay_legacy' for row in
                                conn.execute("SELECT name FROM sqlite_master WHERE type='table'")))
        # Reopening the already-migrated log does not migrate twice.
        again = PlaybackJournal(db)
        self.assertEqual(again.fetch(2), {'launch': 2, 'a': 2})
        self.assertEqual(again.history('fresh'), [receipt['launch']])

    def test_legacy_measurements_and_receipts_reopen_through_lab(self):
        from expertmeter.rehearsal.service import Lab
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name)
        repo = Repository(path / 'windows.db')
        lab = Lab(repo, path / 'replay.db')
        saved = repo.ingest('capture', Window(5, 2), measurement())
        launch = lab.launch('incident', 'capture', 1)
        reopened_repo = Repository(path / 'windows.db')
        reopened_lab = Lab(reopened_repo, path / 'replay.db')
        self.assertEqual(reopened_repo.get('capture')['revision'], saved['revision'])
        self.assertEqual(reopened_lab.receipt(launch['launch']), launch)
        self.assertEqual(reopened_lab.verify(launch['launch'])['matches'], True)
        # Same-cycle retry after reopen still shares the reservation.
        retry = reopened_lab.launch('incident', 'capture', 1)
        self.assertEqual(retry, launch)


class TestCrossProcessReservation(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.repo = Repository(self.state / 'windows.db')
        self.first = self.repo.ingest('stream', Window(5, 2), measurement())
        self.repo.ingest('stream2', Window(5, 2),
                        [packet(0, 0, [(4, 1)]), packet(1, 4, [(1, 0)])])

    def worker(self, *args):
        env = {**os.environ, 'PYTHONPATH': str(ROOT / 'src'), 'PYTHONDONTWRITEBYTECODE': '1'}
        return subprocess.run([sys.executable, '-I', str(WORKER), '--state', str(self.state), *args],
                              capture_output=True, text=True, env=env, cwd=ROOT)

    def test_retry_and_concurrent_retry_share_one_reservation(self):
        env = {'cycle': 'incident', 'capture': 'stream'}
        first = self.worker('--cycle', 'incident', '--capture', 'stream')
        self.assertEqual(first.returncode, 0, first.stderr)
        launch = json.loads(first.stdout)
        # Replace the same-named capture with another legal measurement while
        # the fault cycle stays open.
        self.repo.ingest('stream', Window(5, 2),
                         [packet(0, 0, [(5, 1)])])
        changed = self.repo.get('stream')
        self.assertNotEqual(changed['revision'], launch['plan']['revision'])
        # Sequential retry in the same fault cycle.
        retry = self.worker('--cycle', 'incident', '--capture', 'stream')
        self.assertEqual(json.loads(retry.stdout), launch)
        # Simulated concurrent retries from separate processes.
        procs = [subprocess.Popen([sys.executable, '-I', str(WORKER), '--state', str(self.state),
                                   '--cycle', 'incident', '--capture', 'stream'],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  env={**os.environ, 'PYTHONPATH': str(ROOT / 'src'),
                                       'PYTHONDONTWRITEBYTECODE': '1'}, cwd=ROOT)
                 for _ in range(4)]
        outputs = [json.loads(p.communicate()[0]) for p in procs]
        self.assertTrue(all(p.returncode == 0 for p in procs))
        self.assertEqual({doc['launch'] for doc in outputs}, {launch['launch']})
        self.assertEqual({json.dumps(doc, sort_keys=True) for doc in outputs},
                         {json.dumps(launch, sort_keys=True)})
        journal = Lab(self.repo, self.state / 'replay.db')
        self.assertEqual(journal.history('incident')['launches'], [launch['launch']])
        self.assertEqual(journal.history('incident')['reservation']['revision'],
                         self.first['revision'])
        self.assertEqual(journal.receipt(launch['launch']), launch)
        # A new fault cycle may reserve against the newer measurement.
        later = self.worker('--cycle', 'incident-2', '--capture', 'stream')
        self.assertEqual(later.returncode, 0, later.stderr)
        second = json.loads(later.stdout)
        self.assertNotEqual(second['launch'], launch['launch'])
        self.assertEqual(second['plan']['revision'], changed['revision'])
        self.assertEqual(second['result']['route_count'], 5)
        self.assertEqual(second['result']['dropped_tokens'], [1, 2, 3, 4])

    def test_reopened_log_keeps_historical_receipts_readable_over_http(self):
        first = self.worker('--cycle', 'incident', '--capture', 'stream')
        launch = json.loads(first.stdout)['launch']
        saved = Repository(self.state / 'windows.db')
        runs = Lab(saved, self.state / 'replay.db')
        status, body = api(saved, runs, 'GET', f'/receipt?id={launch}', b'')
        self.assertEqual(status, 200)
        self.assertEqual(body['plan']['revision'], self.first['revision'])
        status, listing = api(saved, runs, 'GET', '/replays?cycle=incident', b'')
        self.assertEqual(status, 200)
        self.assertEqual(listing['launches'], [launch])
        self.assertEqual(listing['reservation']['mode'], 'contention')
        # A second POST /replay for the same cycle returns the same receipt.
        payload = json.dumps({'cycle': 'incident', 'capture': 'stream', 'capacity': 2}).encode()
        status, duplicate = api(saved, runs, 'POST', '/replay', payload)
        self.assertEqual(status, 201)
        self.assertEqual(duplicate['launch'], launch)
        self.assertEqual(duplicate['result']['drop_count'], 2)
