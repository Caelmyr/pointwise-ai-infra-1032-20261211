from dataclasses import asdict

from ..bitmap.service import arrange, compare_tensor, prove_range, runs_for_expert
from ..fragments.contracts import tag
from ..fragments.service import read
from .contracts import Measurement
from .files import MeasurementLog


def calculate(chunks, window):
    lanes, stats = read(chunks, window)
    return {'shape': asdict(window), 'assembly': stats, 'tensor': arrange(lanes, window.tokens)}


class Repository:
    def __init__(self, path):
        self.store = MeasurementLog(path)

    def ingest(self, label, window, chunks):
        tag(label)
        measure = Measurement.create(label, calculate(chunks, window))
        self.store.pin(measure)
        return measure.verified()

    def get(self, label, revision=None):
        return self.store.load(tag(label), revision).verified()

    def history(self, name):
        return {'name': name, 'revisions': self.store.history(tag(name))}

    def compare(self, label, first, other):
        original = self.get(label, first)['report']['tensor']
        latest = self.get(label, other)['report']['tensor']
        return {'capture': label, **compare_tensor(original, latest)}

    def evidence(self, label, start, stop):
        doc = self.get(label)
        found = prove_range(doc['report']['tensor'], start, stop)
        return {'capture': label, 'revision': doc['revision'], **found}

    def expert(self, label, expert):
        doc = self.get(label)
        if not 0 <= expert < doc['report']['shape']['experts']:
            raise ValueError('expert outside measurement')
        return {'capture': label, 'revision': doc['revision'], **runs_for_expert(doc['report']['tensor'], expert)}

    def verify(self, label):
        history = self.history(label)['revisions']
        checked = []
        faults = []
        for revision in history:
            try:
                self.get(label, revision)
            except (KeyError, ValueError):
                faults.append(revision)
            else:
                checked.append(revision)
        return {'capture': label, 'verified': checked, 'faults': faults}

    def coverage(self, name, revision=None):
        from ..bitmap.service import summarize

        measurement = self.get(name, revision)
        result = summarize(measurement['report']['tensor'])
        return {'capture': name, 'revision': measurement['revision'], **result}

    def density(self, name, stride):
        from ..bitmap.service import density

        measurement = self.get(name)
        report = measurement['report']['tensor']
        return {'capture': name, 'revision': measurement['revision'], 'buckets': density(report, stride)}

    def locate(self, name, low, high):
        from ..bitmap.service import masked_window

        current = self.get(name)
        return {'capture': name, 'revision': current['revision'], **masked_window(current['report']['tensor'], low, high)}

    def revisions_for_expert(self, name, expert):
        revisions = self.history(name)['revisions']
        results = []
        for revision in revisions:
            item = self.get(name, revision)
            if not 0 <= expert < item['report']['shape']['experts']:
                continue
            owned = runs_for_expert(item['report']['tensor'], expert)
            results.append({'revision': revision, 'count': len(owned['tokens']), 'tokens': owned['tokens']})
        return {'capture': name, 'expert': expert, 'measurements': results}

    def catalog(self, limit=100):
        if not 1 <= limit <= 1000:
            raise ValueError('invalid acquisition catalog limit')
        heads = self.store.head_rows(limit)
        return {'captures': [{'name': name, 'head': revision, 'revisions': self.store.revision_count(name)}
                             for name, revision in heads]}
