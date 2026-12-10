from dataclasses import asdict
import json

from ..capacity.contracts import Budget
from ..capacity.service import simulate
from ..fragments.contracts import tag
from .contracts import Reservation, activation_key
from .queue import PlaybackJournal


def window_status(route):
    """Evidence quality of the route window a replay can rely on."""
    pending = None
    weak_ranges = []
    ambiguous = []
    slots = route['slots']
    for token, row in enumerate(slots):
        weak = row is None or row.get('state') == 'ambiguous'
        if row is not None and row.get('state') == 'ambiguous':
            ambiguous.append(token)
        if weak and pending is None:
            pending = token
        elif not weak and pending is not None:
            weak_ranges.append([pending, token])
            pending = None
    if pending is not None:
        weak_ranges.append([pending, len(slots)])
    return {'complete': not weak_ranges, 'unresolved': weak_ranges, 'ambiguous_tokens': ambiguous}


def predict(plan, measurement):
    report = measurement['report']
    route = report['tensor']
    if plan.revision != measurement['revision'] or plan.capture != measurement['name']:
        raise ValueError('replay input does not match the planned capture')
    count = report['shape']['experts']
    status = window_status(route)
    if plan.mode == 'contention':
        # A contention replay claims a full-window device result; holes and
        # ambiguous slots can neither be filled nor picked for an expert.
        if not status['complete']:
            raise ValueError('window_unresolved:' + json.dumps(status['unresolved'], separators=(',', ':')))
        dispatch = simulate(route, Budget(plan.slots, count))
        return {'drop_count': dispatch['dropped'], 'dropped_tokens': [r['token'] for r in dispatch['route'] if not r['included']],
                'expert_output': None, 'route_count': dispatch['valid'], 'window': status}
    if not 0 <= plan.expert < count:
        raise ValueError('isolated expert does not exist in topology')
    vectors = []
    for current in route['slots']:
        if current is not None and current.get('state') == 'valid' and current['expert'] == plan.expert:
            token = current['token']
            vectors.append({'token': token, 'activation_digest': activation_key(plan.revision, plan.expert, token)})
    return {'drop_count': None, 'dropped_tokens': None,
            'expert_output': vectors, 'route_count': len(vectors), 'window': status}


class Lab:
    def __init__(self, repository, file):
        self.repository = repository
        self.work = PlaybackJournal(file)

    def launch(self, cycle, capture, capacity, *, mode='contention', expert=None, revision=None):
        measure = self.repository.get(capture, revision)
        plan = Reservation(cycle, capture, measure['revision'], capacity, mode, expert)
        result = predict(plan, measure)
        receipt, committed = self.work.reserve(cycle, {'plan': asdict(plan), 'result': result})
        # Reads on a retried call come back byte-identical to the first one;
        # the single committed receipt itself carries no mutable retry state.
        return receipt

    def receipt(self, launch):
        if type(launch) is not int or launch < 1:
            raise ValueError('invalid replay launch identity')
        return self.work.fetch(launch)

    def history(self, cycle):
        tag(cycle)
        launches = self.work.history(cycle)
        records = [self.receipt(launch) for launch in launches]
        return {'cycle': cycle, 'launches': launches,
                'reservation': ({'launch': launches[0], 'mode': records[0]['plan']['mode'],
                                 'capture': records[0]['plan']['capture'],
                                 'revision': records[0]['plan']['revision']}
                                if launches else None)}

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
                'mode': plan.mode, 'finished': supplied, 'unknown': missing,
                'route_count': routes['route_count'], 'window': routes.get('window', {'complete': True})}

    def cycle_summary(self, cycle):
        history = self.history(cycle)
        if not history['launches']:
            return {**history, 'modes': {'contention': 0, 'isolated': 0}, 'source_revisions': []}
        receipt = self.receipt(history['launches'][0])
        return {**history, 'modes': {'contention': 1 if receipt['plan']['mode'] == 'contention' else 0,
                                     'isolated': 1 if receipt['plan']['mode'] == 'isolated' else 0},
                'source_revisions': [receipt['plan']['revision']]}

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
