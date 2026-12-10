from dataclasses import asdict

from .dispatch import Counters


def simulate(bitmap, budget):
    tally = Counters(budget)
    deliveries = []
    for record in bitmap['slots']:
        if record is not None:
            outcome = tally.route(record)
            if outcome is not None:
                deliveries.append(asdict(outcome))
    dropped = sum(tally.spill)
    if sum(tally.total) != bitmap['valid']:
        raise ValueError('validity accounting differs from route mask')
    return {'limit': budget.per_expert, 'valid': sum(tally.total), 'admitted': sum(tally.total) - dropped,
            'dropped': dropped, 'experts': tally.counts(), 'route': deliveries}


def cohort(audit, minimum):
    if minimum < 0:
        raise ValueError('cohort threshold must be nonnegative')
    rows = sorted(audit['experts'], key=lambda row: (-row['dropped'], row['expert']))
    return {'threshold': minimum, 'experts': [row for row in rows if row['dropped'] >= minimum]}


def difference(old, new):
    if old['valid'] != new['valid'] or len(old['experts']) != len(new['experts']):
        raise ValueError('cannot compare capacity across different active routes')
    deltas = []
    for left, right in zip(old['experts'], new['experts']):
        if left['requested'] != right['requested']:
            raise ValueError('cannot compare expert fractions for changed routes')
        change = right['dispatched'] - left['dispatched']
        if change:
            deltas.append({'expert': left['expert'], 'delta_dispatched': change})
    return {'old_capacity': old['limit'], 'new_capacity': new['limit'], 'dispatched': deltas}


def frontier(audit):
    last = {}
    for datum in audit['route']:
        if datum['included']:
            last[datum['expert']] = datum['token']
    return [{'expert': row['expert'], 'last_admitted_token': last.get(row['expert']),
             'first_drop': row['first_dropped']} for row in audit['experts']]


def squeeze(audit, low, high):
    if not 0 <= low < high:
        raise ValueError('invalid route diagnostic window')
    selected = [row for row in audit['route'] if low <= row['token'] < high]
    requested = len(selected)
    accepted = sum(row['included'] for row in selected)
    return {'window': [low, high], 'requested': requested, 'dispatched': accepted,
            'dropped': requested - accepted, 'tokens': [row['token'] for row in selected]}


def adjust_grid(bitmap, slots, experts):
    from .contracts import Budget

    if not slots or len(slots) > 20:
        raise ValueError('invalid forecast capacity grid')
    values = []
    for position in sorted(set(slots)):
        summary = simulate(bitmap, Budget(position, experts))
        values.append({'capacity': position, 'included': summary['admitted'],
                       'dropped': summary['dropped'], 'span': frontier(summary)})
    return values


def hot_fraction(audit):
    total = audit['valid']
    if total == 0:
        return {'fraction': None, 'expert': None, 'total': 0}
    chosen = max(audit['experts'], key=lambda row: (row['requested'], -row['expert']))
    return {'fraction': chosen['requested'] / total, 'expert': chosen['expert'], 'total': total}


def partition(report, supported):
    groups = {index: [] for index in range(supported)}
    if supported != len(report['experts']):
        raise ValueError('partition topology differs from capacity trace')
    for datum in report['route']:
        if datum['included']:
            groups[datum['expert']].append(datum['token'])
    result = []
    for index, rows in groups.items():
        exact = report['experts'][index]['dispatched']
        if len(rows) != exact:
            raise ValueError('route dispatch list disagrees with expert counts')
        result.append({'expert': index, 'tokens': rows, 'count': exact})
    return result


def expert_detail(summary, expert):
    if not 0 <= expert < len(summary['experts']):
        raise ValueError('expert outside capacity record')
    rows = [datum for datum in summary['route'] if datum['expert'] == expert]
    return {'counters': summary['experts'][expert], 'route': rows}


def rate(report):
    count = report['valid']
    if count < 1:
        return {'status': 'empty', 'acceptance': None, 'rejection': None, 'population': count}
    dispatched = report['admitted']
    dropped = report['dropped']
    if dispatched + dropped != count:
        raise ValueError('capacity totals inconsistent')
    return {'status': 'observed', 'acceptance': dispatched / count,
            'rejection': dropped / count, 'population': count}
