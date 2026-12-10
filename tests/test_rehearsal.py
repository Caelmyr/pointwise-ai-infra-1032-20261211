from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from expertmeter.fragments.contracts import Window
from expertmeter.rehearsal.contracts import Reservation
from expertmeter.rehearsal.service import Lab, predict
from expertmeter.repository.service import Repository
from expertmeter.traffic.examples import measurement


class TestRehearsal(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name)
        self.repo = Repository(self.path / 'routes.db')
        self.lab = Lab(self.repo, self.path / 'gpu.db')
        self.snapshot = self.repo.ingest('capture', Window(5, 2), measurement())

    def test_contention_simulation_delivers_actual_overflow(self):
        first = self.lab.launch('first', 'capture', 1)
        self.assertEqual(first['result']['drop_count'], 2)
        self.assertEqual(first['result']['dropped_tokens'], [1, 3])
        self.assertEqual(first['result']['route_count'], 4)
        self.assertIsNone(first['result']['expert_output'])
        self.assertTrue(first['result']['window']['complete'])
        explain = self.lab.explain(first['launch'])
        self.assertEqual(explain['finished'], ['drop_count'])
        self.assertEqual(explain['unknown'], ['expert_output'])
        self.assertEqual(explain['mode'], 'contention')

    def test_retry_in_same_cycle_returns_the_single_reservation(self):
        first = self.lab.launch('incident', 'capture', 1)
        retry = self.lab.launch('incident', 'capture', 1)
        other = self.lab.launch('incident', 'capture', 4, mode='isolated', expert=0)
        self.assertEqual(retry, first)
        self.assertEqual(other, first)
        self.assertEqual(self.lab.history('incident')['launches'], [first['launch']])
        self.assertEqual(self.lab.history('incident')['reservation'],
                         {'launch': first['launch'], 'mode': 'contention',
                          'capture': 'capture', 'revision': self.snapshot['revision']})
        # A different fault cycle is a fresh device reservation.
        second = self.lab.launch('incident-2', 'capture', 1)
        self.assertEqual(second['launch'], first['launch'] + 1)
        self.assertEqual(second['plan']['cycle'], 'incident-2')

    def test_isolated_expert_does_not_claim_contention(self):
        single = self.lab.launch('single', 'capture', 1, mode='isolated', expert=1)
        [vector] = single['result']['expert_output']
        self.assertEqual(vector['token'], 2)
        self.assertEqual(len(vector['activation_digest']), 20)
        self.assertEqual(single['result']['route_count'], 1)
        self.assertIsNone(single['result']['drop_count'])
        self.assertEqual(self.lab.explain(single['launch'])['unknown'], ['drop_count'])

    def test_reopen_retains_original_proof_after_new_window(self):
        result = self.lab.launch('budget', 'capture', 1)
        self.repo.ingest('capture', Window(5, 2), measurement(True))
        reopened = Lab(self.repo, self.path / 'gpu.db')
        self.assertEqual(reopened.receipt(result['launch']), result)
        self.assertEqual(reopened.verify(result['launch']), {'launch': result['launch'],
                                                            'revision': self.snapshot['revision'], 'matches': True})
        self.assertTrue(reopened.source_changed(result['launch'])['changed'])

    def test_explicit_original_revision_can_be_simulated(self):
        self.repo.ingest('capture', Window(5, 2), measurement(True))
        requested = self.lab.launch('two', 'capture', 1, revision=self.snapshot['revision'])
        # The new head has unresolved slots, so its own cycle can only run the
        # isolated instrumentation path, not a full-window contention replay.
        current = self.lab.launch('one', 'capture', 1, mode='isolated', expert=0)
        self.assertEqual(requested['result']['dropped_tokens'], [1, 3])
        summary = self.lab.compare(requested['launch'], current['launch'])
        self.assertFalse(summary['same_input'])
        self.assertFalse(summary['same_cycle'])
        self.assertFalse(summary['same_mode'])
        self.assertTrue(summary['result_changed'])

    def test_wrong_capture_or_expert_does_not_allocate(self):
        invalid = Reservation('cycle', 'different', self.snapshot['revision'], 1, 'contention')
        with self.assertRaisesRegex(ValueError, 'planned capture'):
            predict(invalid, self.snapshot)
        with self.assertRaisesRegex(ValueError, 'does not exist'):
            self.lab.launch('cycle', 'capture', 1, mode='isolated', expert=9)
        with self.assertRaisesRegex(ValueError, 'uses the full'):
            self.lab.launch('cycle', 'capture', 1, expert=1)
        self.assertEqual(self.lab.history('cycle')['launches'], [])

    def test_unresolved_window_refuses_contention_but_allows_isolation(self):
        from expertmeter.traffic.examples import measurement
        self.repo.ingest('overlap', Window(5, 2), measurement(True))
        with self.assertRaisesRegex(ValueError, 'window_unresolved'):
            self.lab.launch('gap', 'overlap', 1)
        self.assertEqual(self.lab.history('gap')['launches'], [])
        isolated = self.lab.launch('gap', 'overlap', 1, mode='isolated', expert=1)
        self.assertEqual(isolated['result']['expert_output'], [])
        self.assertFalse(isolated['result']['window']['complete'])
        self.assertEqual(isolated['result']['window']['unresolved'], [[1, 2], [4, 5]])
        self.assertEqual(isolated['result']['window']['ambiguous_tokens'], [1])
        self.assertTrue(self.lab.validate_cycle('gap')['verified'], [isolated['launch']])

    def test_cycle_summary_conserves_actual_jobs(self):
        a = self.lab.launch('cycle', 'capture', 1)
        # A second mode in the same fault cycle cannot get a second device.
        b = self.lab.launch('cycle', 'capture', 1, mode='isolated', expert=1)
        summary = self.lab.cycle_summary('cycle')
        self.assertEqual(summary['launches'], [a['launch']])
        self.assertEqual(b['launch'], a['launch'])
        self.assertEqual(summary['modes'], {'contention': 1, 'isolated': 0})
        self.assertEqual(summary['source_revisions'], [self.snapshot['revision']])
        self.assertEqual(self.lab.validate_cycle('cycle')['verified'], [a['launch']])
        solo = self.lab.launch('solo-cycle', 'capture', 1, mode='isolated', expert=1)
        self.assertEqual(self.lab.cycle_summary('solo-cycle')['modes'],
                         {'contention': 0, 'isolated': 1})
        self.assertEqual(solo['plan']['revision'], self.snapshot['revision'])
