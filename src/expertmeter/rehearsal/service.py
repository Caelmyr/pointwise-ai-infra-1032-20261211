from dataclasses import asdict

from ..capacity.contracts import Budget
from ..capacity.service import simulate
from ..fragments.contracts import tag
from .contracts import Reservation, activation_key
from .queue import PlaybackJournal


def predict(plan, measurement):
    report = measurement['report']
    route = report['tensor']
    if plan.revision != measurement['revision'] or plan.capture != measurement['name']:
        raise ValueError('replay input does not match the planned capture')
    count = report['shape']['experts']
    if plan.mode == 'contention':
        dispatch = simulate(route, Budget(plan.slots, count))
        return {'drop_count': dispatch['dropped'], 'dropped_tokens': [r['token'] for r in dispatch['route'] if not r['included']],
                'expert_output': None, 'route_count': dispatch['valid']}
    if not 0 <= plan.expert < count:
        raise ValueError('isolated expert does not exist in topology')
    vectors = []
    for current in route['slots']:
        if current is not None and current['expert'] == plan.expert:
            token = current['token']
            vectors.append({'token': token, 'activation_digest': activation_key(plan.revision, plan.expert, token)})
    return {'drop_count': None, 'dropped_tokens': None,
            'expert_output': vectors, 'route_count': len(vectors)}


class Lab:
    def __init__(self, repository, file):
        self.repository = repository
        self.work = PlaybackJournal(file)

    def launch(self, cycle, capture, capacity, *, mode='contention', expert=None, revision=None):
        measure = self.repository.get(capture, revision)
        plan = Reservation(cycle, capture, measure['revision'], capacity, mode, expert)
        result = predict(plan, measure)
        return self.work.append(cycle, {'plan': asdict(plan), 'result': result})

    def receipt(self, launch):
        if type(launch) is not int or launch < 1:
            raise ValueError('invalid replay launch identity')
        return self.work.fetch(launch)

    def history(self, cycle):
        return {'cycle': tag(cycle), 'launches': self.work.history(cycle)}

    def verify(self, launch):
        run = self.receipt(launch)
        plan = Reservation(**run['plan'])
        snapshot = self.repository.get(plan.capture, plan.revision)
        result = predict(plan, snapshot)
        return {'launch': launch, 'revision': plan.revision, 'matches': result == run['result']}

    def explain(self, launch):
        run = self.receipt(launch)
        plan = Reservation(**run['plan'])
        check = self.verify(launch)
        routes = run['result']
        supplied = ['drop_count'] if routes['drop_count'] is not None else ['expert_output']
        missing = ['expert_output'] if routes['expert_output'] is None else ['drop_count']
        return {'launch': launch, 'cycle': plan.cycle, 'reference': check['revision'], 'source_valid': check['matches'],
                'finished': supplied, 'unknown': missing, 'route_count': routes['route_count']}

    def cycle_summary(self, cycle):
        counts = {'contention': 0, 'isolated': 0}
        revisions = set()
        history = self.history(cycle)
        for launch in history['launches']:
            receipt = self.receipt(launch)
            counts[receipt['plan']['mode']] += 1
            revisions.add(receipt['plan']['revision'])
        return {**history, 'modes': counts, 'source_revisions': sorted(revisions)}

    def source_changed(self, launch):
        previous = self.receipt(launch)['plan']
        original = previous['revision']
        latest = self.repository.get(previous['capture'])['revision']
        return {'launch': launch, 'pinned': original, 'head': latest, 'changed': original != latest}

    def compare(self, first, second):
        earlier = self.receipt(first)
        newer = self.receipt(second)
        return {'launches': [first, second], 'same_input': earlier['plan']['revision'] == newer['plan']['revision'],
                'same_cycle': earlier['plan']['cycle'] == newer['plan']['cycle'],
                'same_mode': earlier['plan']['mode'] == newer['plan']['mode'],
                'result_changed': earlier['result'] != newer['result']}

    def validate_cycle(self, cycle):
        all_runs = self.history(cycle)['launches']
        checked = []
        failures = []
        for launch in all_runs:
            status = self.verify(launch)
            (checked if status['matches'] else failures).append(launch)
        return {'cycle': cycle, 'verified': checked, 'failures': failures}
