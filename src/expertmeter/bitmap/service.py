from dataclasses import asdict

from .merge import compress_masks, flatten, holes


def arrange(lanes, tokens):
    report = flatten(lanes, tokens)
    return {'tokens': tokens, 'valid': report.valid, 'padding': report.pad, 'overwrites': report.overwritten,
            'holes': holes(report), 'mask_ranges': compress_masks(report.slots),
            'slots': [asdict(slot) if slot is not None else None for slot in report.slots]}


def prove_range(report, start, stop):
    if not 0 <= start < stop <= report['tokens']:
        raise ValueError('route evidence bounds outside token window')
    interior = report['slots'][start:stop]
    proof = sorted({tuple(item['proof']) for item in interior if item is not None})
    return {'window': [start, stop], 'covered': sum(item is not None for item in interior),
            'valid': sum(item is not None and item['mask'] for item in interior), 'proof': proof}


def compare_tensor(first, next_doc):
    if first['tokens'] != next_doc['tokens']:
        raise ValueError('cannot compare different window lengths')
    modifications = []
    for cursor, (before, after) in enumerate(zip(first['slots'], next_doc['slots'])):
        left = None if before is None else [before['mask'], before['expert']]
        right = None if after is None else [after['mask'], after['expert']]
        if left != right:
            modifications.append({'token': cursor, 'old': left, 'new': right})
    return {'tokens': first['tokens'], 'changed_slots': modifications}


def runs_for_expert(report, expert):
    matches = [slot for slot in report['slots'] if slot is not None and slot['expert'] == expert]
    return {'expert': expert, 'tokens': [row['token'] for row in matches],
            'proof': sorted({tuple(row['proof']) for row in matches})}


def summarize(report):
    counted = {}
    for row in report['slots']:
        if row is None:
            continue
        key = row['shard']
        bucket = counted.setdefault(key, {'shard': key, 'valid': 0, 'padded': 0})
        if row['mask']:
            bucket['valid'] += 1
        else:
            bucket['padded'] += 1
    by_shard = [counted[key] for key in sorted(counted)]
    return {'coverage': by_shard, 'valid': sum(row['valid'] for row in by_shard),
            'padding': sum(row['padded'] for row in by_shard), 'overwrites': report['overwrites'],
            'missing': sum(stop - start for start, stop in report['holes'])}


def masked_window(report, low, high):
    metadata = prove_range(report, low, high)
    window = report['slots'][low:high]
    return {**metadata, 'values': [row['expert'] if row is not None else None for row in window],
            'present': [row is not None for row in window],
            'mask': [None if row is None else row['mask'] for row in window]}


def density(report, stride):
    if not 1 <= stride <= report['tokens']:
        raise ValueError('invalid density window width')
    result = []
    for start in range(0, report['tokens'], stride):
        stop = min(start + stride, report['tokens'])
        sample = report['slots'][start:stop]
        covered = sum(item is not None for item in sample)
        active = sum(item is not None and item['mask'] for item in sample)
        result.append({'start': start, 'stop': stop, 'valid': active,
                       'holes': len(sample) - covered, 'pad': covered - active})
    return result


def validate_bitmap(report):
    if len(report['slots']) != report['tokens']:
        raise ValueError('bitmap has incorrect extent')
    for index, row in enumerate(report['slots']):
        if row is not None and (row['token'] != index or row['mask'] != (row['expert'] is not None)):
            raise ValueError('bitmap source positions are inconsistent')
    result = summarize(report)
    if (result['valid'], result['padding']) != (report['valid'], report['padding']):
        raise ValueError('bitmap population disagrees with counts')
    if result['valid'] + result['padding'] + result['missing'] != report['tokens']:
        raise ValueError('bitmap holes disagree with extent')
    return result


def exact_window(report, start, stop):
    validate_bitmap(report)
    view = masked_window(report, start, stop)
    if not all(view['present']) or report['overwrites']:
        raise ValueError('window contains missing or ambiguous proof')
    return view
