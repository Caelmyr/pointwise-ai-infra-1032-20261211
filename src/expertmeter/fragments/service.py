from collections import Counter, deque
from dataclasses import asdict

from ..rle.contracts import Reject
from ..rle.service import frames
from .collect import Collector


def read(chunks, window):
    rejected = Counter()
    errors = deque(maxlen=24)
    space = Collector(window)
    for frame in frames(chunks):
        if isinstance(frame, Reject):
            reason = frame.reason
        else:
            try:
                space.ingest(frame)
            except ValueError as exc:
                reason = str(exc)
            else:
                continue
        rejected[reason] += 1
        errors.append({'range': [frame.begin, frame.stop], 'reason': reason})
    health = {'duplicated_frames': space.duplicates, 'rejected_frames': dict(rejected),
              'shard_sizes': [[key, length] for key, length in sorted(space.shard_sizes().items())],
              'error_sample': list(errors), 'mismatches': space.mismatches,
              'conflicting_frames': len(space.mismatches)}
    return space.by_shard(), health


def show_fragment_window(rows, low, high, shard=None):
    if not 0 <= low < high:
        raise ValueError('bad token window')
    return [{**asdict(item), 'intersects': [max(low, item.low), min(high, item.high)]}
            for item in rows if item.low < high and item.high > low and (shard is None or shard == item.shard)]


def shard_geometry(rows):
    groups = {}
    for lane in rows:
        decision = groups.setdefault(lane.shard, {'shard': lane.shard, 'first': lane.low,
                                                  'last': lane.high, 'runs': 0, 'words': 0, 'ranges': []})
        decision['first'] = min(decision['first'], lane.low)
        decision['last'] = max(decision['last'], lane.high)
        decision['runs'] += 1
        decision['words'] += lane.high - lane.low
        if decision['ranges'] and lane.low <= decision['ranges'][-1][1]:
            decision['ranges'][-1][1] = max(decision['ranges'][-1][1], lane.high)
        else:
            decision['ranges'].append([lane.low, lane.high])
    return [groups[key] for key in sorted(groups)]


def source_index(rows, checked):
    scopes = {}
    for lane in rows:
        left, right = lane.evidence
        if not left <= checked < right:
            continue
        key = lane.shard, left, right
        saved = scopes.setdefault(key, {'shard': lane.shard, 'offset': [left, right], 'token_ranges': []})
        saved['token_ranges'].append([lane.low, lane.high])
    return [scopes[key] for key in sorted(scopes)]


def fragment_breakdown(rows, stats):
    geometry = shard_geometry(rows)
    invalid = sum(stats['rejected_frames'].values())
    return {'shards': geometry, 'accepted_runs': len(rows), 'bad_frames': invalid,
            'duplicate_frames': stats['duplicated_frames']}


def selected_runs(rows, expert):
    if expert < 0:
        raise ValueError('invalid expert for source inspection')
    return [{'shard': lane.shard, 'tokens': [lane.low, lane.high], 'source': list(lane.evidence)}
            for lane in rows if lane.symbol == expert + 1]


def fragment_fingerprints(rows):
    result = {}
    for lane in rows:
        start, stop = lane.evidence
        key = lane.shard, start, stop
        result.setdefault(key, []).append((lane.high - lane.low, lane.symbol))
    return [{'shard': shard, 'origin': [start, stop], 'runs': result[(shard, start, stop)]}
            for shard, start, stop in sorted(result)]


def count_sources(rows):
    spans = {lane.evidence for lane in rows}
    return {'frames': len(spans), 'represented_bytes': sum(end - start for start, end in spans)}
