from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from expertmeter.__main__ import main
from expertmeter.rehearsal.service import Lab
from expertmeter.repository.service import Repository
from expertmeter.server import api
from expertmeter.traffic.examples import measurement


class TestOps(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        self.source = self.state / 'route.bin'
        self.source.write_bytes(b''.join(measurement()))

    def invoke(self, *items, code=0):
        stdout, stderr = StringIO(), StringIO()
        with redirect_stderr(stderr), redirect_stdout(stdout):
            result = main(['--state', str(self.state), *map(str, items)])
        self.assertEqual(result, code, stderr.getvalue())
        self.assertFalse(stdout.getvalue() if code else stderr.getvalue())
        return json.loads(stderr.getvalue() if code else stdout.getvalue())

    def ingest(self, name='window', block=8192):
        return self.invoke('ingest', name, self.source, '--tokens', 5, '--experts', 2, '--chunk', block)

    def request(self, method, route, content=b''):
        saved = Repository(self.state / 'api.db')
        runs = Lab(saved, self.state / 'api-runs.db')
        status, body = api(saved, runs, method, route, content)
        return status, json.loads(json.dumps(body))

    def test_normal_import_routing_replay_receipt(self):
        original = self.ingest(block=1)
        self.assertEqual(self.invoke('report', 'window'), original)
        counters = self.invoke('capacity', 'window', 1)
        result = self.invoke('replay', 'first', 'window', 1)
        self.assertEqual(counters['valid'], 4)
        self.assertEqual(result['result']['dropped_tokens'], [1, 3])
        self.assertEqual(result['result']['drop_count'], counters['dropped'])
        self.assertEqual(self.invoke('receipt', result['launch']), result)
        self.assertTrue(self.invoke('verify-replay', result['launch'])['matches'])
        self.assertEqual(self.invoke('cycle-audit', 'first')['verified'], [result['launch']])

    def test_range_view_identifies_the_byte_window(self):
        raw = self.invoke('wire', self.source, '--chunk', 1)
        self.assertEqual(self.invoke('wire', self.source, '--chunk', 7), raw)
        self.assertEqual(len(raw), 2)
        self.assertEqual(self.invoke('locate-fragments', self.source, 1, 3,
                                     '--tokens', 5, '--experts', 2)['rows'][0]['intersects'], [1, 2])
        self.ingest()
        self.assertEqual(self.invoke('evidence', 'window', 2, 3)['proof'], [raw[1]['range']])
        self.assertEqual(self.invoke('expert', 'window', 1)['tokens'], [2])
        self.assertEqual(self.invoke('coverage', 'window')['missing'], 0)

    def test_comparison_retains_two_revisions(self):
        old = self.ingest()
        self.source.write_bytes(b''.join(measurement(True)))
        new = self.ingest(block=1)
        self.assertNotEqual(old['revision'], new['revision'])
        self.assertEqual(self.invoke('report', 'window', '--revision', old['revision']), old)
        self.assertEqual(self.invoke('history', 'window')['revisions'], [old['revision'], new['revision']])
        self.assertEqual(self.invoke('catalog')['captures'][0]['head'], new['revision'])
        report = self.invoke('compare', 'window', old['revision'], new['revision'])
        self.assertEqual([item['token'] for item in report['changed_slots']], [1, 2, 3, 4])
        self.assertEqual(self.invoke('verify', 'window')['faults'], [])

    def test_capacity_probes_return_distinct_dispatch_rates(self):
        self.ingest()
        self.assertEqual(self.invoke('capacity-change', 'window', 1, 2)['dispatched'],
                         [{'expert': 0, 'delta_dispatched': 1}])
        self.assertEqual(self.invoke('capacity', 'window', 2, '--rate')['acceptance'], .75)
        self.assertEqual(self.invoke('capacity', 'window', 1, '--drop-threshold', 1)['experts'][0]['dropped'], 2)
        invalid = self.invoke('capacity', 'window', 0, code=1)
        self.assertIn('outside bounds', invalid['error'])
        self.assertEqual(self.invoke('replays', 'first')['launches'], [])

    def test_http_active_routes_operate_on_the_same_report(self):
        self.assertEqual(self.request('GET', '/healthz'), (200, {'status': 'ok'}))
        endpoints = self.request('GET', '/routes')[1]['routes']
        self.assertTrue({'POST /measure', 'GET /evidence', 'POST /replay'}.issubset(endpoints))
        args = '/measure?capture=input&tokens=5&experts=2'
        status, saved = self.request('POST', args, self.source.read_bytes())
        self.assertEqual(status, 201)
        self.assertEqual(self.request('GET', '/measure?capture=input'), (200, saved))
        launch = {'cycle': 'cycle', 'capture': 'input', 'capacity': 1, 'mode': 'isolated', 'expert': 1}
        created, result = self.request('POST', '/replay', json.dumps(launch).encode())
        self.assertEqual(created, 201)
        self.assertEqual(result['result']['expert_output'][0]['token'], 2)
        self.assertEqual(self.request('GET', '/receipt?id=1'), (200, result))
        self.assertEqual(self.request('GET', '/replays?cycle=cycle')[1]['launches'], [1])

    def test_invalid_http_inputs_do_not_change_archive(self):
        raw = self.source.read_bytes()
        self.assertEqual(self.request('POST', '/measure?capture=a&capture=b&tokens=5&experts=2', raw)[0], 422)
        self.assertEqual(self.request('POST', '/measure?capture=a&tokens=0&experts=2', raw)[0], 422)
        self.assertEqual(self.request('GET', '/measure?capture=a')[0], 404)
        self.assertEqual(self.request('GET', '/receipt?id=0')[0], 422)
        self.assertEqual(self.request('GET', '/absent')[0], 404)

    def test_offline_replay_can_explain_which_metric_was_measured(self):
        self.ingest()
        solo = self.invoke('replay', 'alone', 'window', 1, '--mode', 'isolated', '--expert', 1)
        explain = self.invoke('explain-replay', solo['launch'])
        self.assertTrue(explain['source_valid'])
        self.assertEqual(explain['finished'], ['expert_output'])
        self.assertEqual(explain['unknown'], ['drop_count'])
        self.assertEqual(self.invoke('topology', 17, 3)['expected_padding'], 2)
        self.assertEqual(self.invoke('mask-trace', 2)['complete'][-1]['pad'], 1)

    def test_cli_reports_unknown_routes_after_short_read(self):
        complete = self.ingest()
        stream = self.source.read_bytes()
        self.source.write_bytes(stream[:-1])
        partial = self.ingest(block=1)
        self.assertNotEqual(partial['revision'], complete['revision'])
        self.assertEqual(partial['report']['assembly']['rejected_frames'], {'truncated_frame': 1})
        self.assertEqual(partial['report']['tensor']['holes'], [[2, 5]])
        self.assertEqual(self.invoke('evidence', 'window', 2, 5)['covered'], 0)
        self.assertEqual(self.invoke('history', 'window')['revisions'], [complete['revision'], partial['revision']])

    def test_http_replay_parameters_reject_unknown_expert_without_launch(self):
        target = '/measure?capture=case&tokens=5&experts=2'
        self.assertEqual(self.request('POST', target, self.source.read_bytes())[0], 201)
        call = {'cycle': 'incident', 'capture': 'case', 'capacity': 1, 'mode': 'isolated', 'expert': 2}
        status, data = self.request('POST', '/replay', json.dumps(call).encode())
        self.assertEqual(status, 422)
        self.assertEqual(data, {'error': 'isolated expert does not exist in topology'})
        self.assertEqual(self.request('GET', '/replays?cycle=incident')[1]['launches'], [])
        call['expert'] = 1
        self.assertEqual(self.request('POST', '/replay', json.dumps(call).encode())[1]['launch'], 1)

    def test_starting_at_old_revision_preserves_the_original_dispatch_number(self):
        original = self.ingest()
        self.source.write_bytes(b''.join(measurement(True)))
        current = self.ingest()
        recovery = self.invoke('replay', 'custom', 'window', 1, '--revision', original['revision'])
        self.assertEqual(recovery['plan']['revision'], original['revision'])
        self.assertEqual(recovery['result']['dropped_tokens'], [1, 3])
        self.assertEqual(self.invoke('report', 'window')['revision'], current['revision'])
        self.assertTrue(self.invoke('verify-replay', recovery['launch'])['matches'])
        self.assertEqual(self.invoke('receipt', recovery['launch']), recovery)

    def test_unknown_revision_leaves_valid_head_intact(self):
        data = self.ingest()
        error = self.invoke('report', 'window', '--revision', 'bad', code=1)
        self.assertIn('window', error['error'])
        self.assertEqual(self.invoke('report', 'window'), data)
        self.assertEqual(len(self.invoke('history', 'window')['revisions']), 1)

    def test_shapes_include_unserved_experts_without_spill(self):
        self.invoke('ingest', 'window', self.source, '--tokens', 5, '--experts', 3)
        summary = self.invoke('capacity', 'window', 4)
        self.assertEqual(summary['dropped'], 0)
        self.assertEqual(summary['experts'][-1], {'expert': 2, 'requested': 0, 'dropped': 0,
                                                'first_dropped': None, 'dispatched': 0})
        self.assertEqual(self.invoke('expert', 'window', 2)['tokens'], [])

    def test_probe_reaches_final_varint_boundary(self):
        markers = self.invoke('sample-index')
        self.assertEqual(markers['bytes'][0], markers['bytes'][1])
        cuts = self.invoke('fault-replay', 0, 3, 19)
        self.assertEqual(cuts['reports'][0]['valid'], 0)
        self.assertEqual(cuts['reports'][1]['errors'], {'truncated_frame': 1})
        self.assertEqual(cuts['reports'][2]['valid'], 137)
