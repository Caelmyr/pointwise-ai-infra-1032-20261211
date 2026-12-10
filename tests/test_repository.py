from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from expertmeter.fragments.contracts import Window
from expertmeter.repository.service import Repository
from expertmeter.traffic.examples import measurement


class TestRepository(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'archive.db'
        self.repo = Repository(self.path)
        self.shape = Window(5, 2)

    def store(self, name='cap', gap=False):
        return self.repo.ingest(name, self.shape, measurement(gap))

    def test_route_report_idempotent_across_whole_and_bytes(self):
        first = self.store()
        data = b''.join(measurement())
        second = self.repo.ingest('cap', self.shape, (bytes((byte,)) for byte in data))
        self.assertEqual(first, second)
        self.assertEqual(Repository(self.path).get('cap'), first)
        self.assertEqual(self.repo.history('cap')['revisions'], [first['revision']])
        self.assertEqual(self.repo.verify('cap'), {'capture': 'cap', 'verified': [first['revision']], 'faults': []})

    def test_failed_input_cannot_update_active_revision(self):
        first = self.store()

        def quit_read():
            yield next(measurement())
            raise OSError('trace reader closed')

        with self.assertRaisesRegex(OSError, 'reader closed'):
            self.repo.ingest('cap', self.shape, quit_read())
        self.assertEqual(self.repo.get('cap'), first)
        self.assertEqual(self.repo.history('cap')['revisions'], [first['revision']])
        self.assertEqual(self.repo.coverage('cap')['padding'], 1)

    def test_changed_revision_preserves_original_routing_and_head(self):
        old = self.store()
        new = self.store(gap=True)
        self.assertEqual(self.repo.get('cap'), new)
        self.assertEqual(self.repo.get('cap', old['revision']), old)
        self.assertEqual(self.repo.coverage('cap', old['revision'])['missing'], 0)
        self.assertEqual(self.repo.coverage('cap')['missing'], 1)
        diff = self.repo.compare('cap', old['revision'], new['revision'])
        self.assertEqual(diff['changed_slots'][0], {'token': 1, 'old': [True, 0], 'new': [None, None]})
        self.assertIsNone(self.repo.locate('cap', 4, 5)['mask'][0])

    def test_checksum_verification_reports_corrupted_history_only(self):
        old = self.store()
        new = self.store(gap=True)
        with self.repo.store.db() as conn, conn:
            conn.execute('UPDATE measures SET raw=? WHERE revision=?', (b'{}', old['revision']))
        with self.assertRaisesRegex(ValueError, 'checksum'):
            self.repo.get('cap', old['revision'])
        proof = self.repo.verify('cap')
        self.assertEqual(proof['faults'], [old['revision']])
        self.assertEqual(proof['verified'], [new['revision']])
        self.assertEqual(self.repo.get('cap'), new)

    def test_hot_cold_expert_proofs_and_ordered_catalog(self):
        m = self.store('b')
        n = self.store('a')
        latest = self.store('b', True)
        self.assertEqual(self.repo.expert('a', 1)['tokens'], [2])
        self.assertEqual(self.repo.expert('a', 1)['proof'], [(7, 18)])
        self.assertEqual(self.repo.catalog(1)['captures'], [{'name': 'a', 'head': n['revision'], 'revisions': 1}])
        self.assertEqual(self.repo.catalog()['captures'][1]['revisions'], 2)
        histories = self.repo.revisions_for_expert('b', 1)['measurements']
        self.assertEqual(histories, [{'revision': m['revision'], 'count': 1, 'tokens': [2]},
                                     {'revision': latest['revision'], 'count': 0, 'tokens': []}])
        overlap = self.repo.get('b')['report']['tensor']
        self.assertEqual(overlap['slots'][1]['state'], 'ambiguous')
        self.assertEqual(overlap['unresolved'], [[1, 2], [4, 5]])

    def test_density_reconstructs_capture_window(self):
        saved = self.store()
        queried = self.repo.density('cap', 3)
        self.assertEqual(queried['revision'], saved['revision'])
        self.assertEqual(queried['buckets'][-1],
                         {'start': 3, 'stop': 5, 'valid': 1, 'holes': 0, 'pad': 1, 'ambiguous': 0})
        proof = self.repo.evidence('cap', 1, 5)
        self.assertEqual(proof['revision'], saved['revision'])
        self.assertEqual(proof['valid'], 3)
        self.assertEqual(proof['covered'], 4)
