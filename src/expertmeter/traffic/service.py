from math import ceil
from time import perf_counter_ns
import tracemalloc

from ..fragments.contracts import Window
from ..repository.service import calculate
from .contracts import Pattern
from .examples import generated, long_words, measurement, splits


def demo(repository, lab):
    data = repository.ingest('example', Window(5, 2), measurement())
    run = lab.launch('preview', 'example', 1)
    return {'valid': data['report']['tensor']['valid'], 'padding': data['report']['tensor']['padding'],
            'launch': run, 'verify': lab.verify(run['launch'])}


def fuzz(rounds, seed):
    if not 1 <= rounds <= 1000:
        raise ValueError('invalid number of cut rounds')
    cases = [(b''.join(measurement()), Window(5, 2)), (b''.join(measurement(True)), Window(5, 2)),
             (b''.join(long_words()), Window(139, 130))]
    for payload, window in cases:
        expected = calculate([payload], window)
        if expected != calculate((bytes([b]) for b in payload), window):
            raise AssertionError('byte split changed source routes')
        for turn in range(rounds):
            if expected != calculate(splits(payload, 23, seed + turn), window):
                raise AssertionError('random split changed source routes')
    return {'assertions': (rounds + 1) * len(cases), 'seed': seed, 'examples': len(cases)}


def bench(count, repeats):
    configuration = Pattern(count)
    if not 1 <= repeats <= 20:
        raise ValueError('invalid benchmark repeat count')
    spans = []
    tracemalloc.start()
    try:
        for _ in range(repeats):
            started = perf_counter_ns()
            view = calculate(generated(configuration), Window(configuration.count, configuration.experts))
            spans.append(perf_counter_ns() - started)
        high = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    return {'tokens': count, 'valid': view['tensor']['valid'], 'pad': view['tensor']['padding'],
            'tokens_per_second': 10**9 * count * repeats / sum(spans), 'peak_bytes': high,
            'p95_ms': sorted(spans)[ceil(.95 * repeats) - 1] / 10**6}


def cuts(positions):
    source = b''.join(long_words())
    reports = []
    for stop in positions:
        if not 0 <= stop <= len(source):
            raise ValueError('fault replay cut outside sample')
        data = source[:stop]
        shape = Window(139, 130)
        whole = calculate([data], shape)
        if whole != calculate(splits(data, 4, stop), shape):
            raise AssertionError('cut results differ across segmentation')
        reports.append({'stop': stop, 'holes': whole['tensor']['holes'], 'valid': whole['tensor']['valid'],
                        'errors': whole['assembly']['rejected_frames']})
    return {'sample_size': len(source), 'reports': reports}


def topology_counts(count, experts):
    pattern = Pattern(count, experts)
    sample = calculate(generated(pattern), Window(count, experts))
    predicted = pattern.expected_masked()
    seen = sample['tensor']['padding']
    if predicted != seen:
        raise AssertionError('all token slots do not reconcile to generator')
    return {'total': pattern.count, 'expected_padding': predicted, 'seen_padding': seen,
            'seen_valid': sample['tensor']['valid'], 'shards': len(sample['assembly']['shard_sizes'])}


def inspect_samples():
    from ..rle.service import inspect

    complete = b''.join(measurement())
    ambiguous = b''.join(measurement(True))
    clean = inspect([complete])
    uncertain = inspect([ambiguous])
    return {'bytes': [len(complete), len(ambiguous)], 'frames': [len(clean), len(uncertain)],
            'regular_offsets': [item['range'] for item in clean],
            'counterexample_offsets': [item['range'] for item in uncertain]}


def mask_trace(width):
    from ..bitmap.service import density

    baseline = calculate(measurement(), Window(5, 2))
    adversarial = calculate(measurement(True), Window(5, 2))
    return {'complete': density(baseline['tensor'], width), 'overlap': density(adversarial['tensor'], width)}


def fragment_bytes(width, seed):
    from ..rle.service import inspect

    source = b''.join(long_words())
    chunks = list(splits(source, width, seed))
    pieces = [len(chunk) for chunk in chunks]
    result = inspect(chunks)
    return {'maximum': width, 'sizes': pieces, 'seed': seed, 'length': sum(pieces), 'frames': len(result)}


def loss_boundary(limit):
    from ..capacity.contracts import Budget
    from ..capacity.service import simulate

    baseline = calculate(measurement(), Window(5, 2))
    view = simulate(baseline['tensor'], Budget(limit, 2))
    return {'limit': limit, 'overflow': view['dropped'], 'drop_positions': [r['token'] for r in view['route'] if not r['included']]}


def source_cap(scale):
    if not 1 <= scale <= 4096:
        raise ValueError('source scale out of range')
    outcome = topology_counts(scale, 11)
    return {'source_tokens': scale, 'emitted': outcome['seen_valid'], 'removed_masked': outcome['seen_padding'],
            'serializes_to': len(b''.join(generated(Pattern(scale, 11))))}
