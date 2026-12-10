import argparse
import json
from pathlib import Path
import sys

from .capacity.contracts import Budget
from .capacity.service import cohort, difference, rate, simulate
from .fragments.contracts import Window
from .fragments.service import fragment_breakdown, read, show_fragment_window
from .rehearsal.service import Lab
from .repository.service import Repository
from .rle.service import inspect
from .server import serve
from .traffic.service import bench, cuts, demo, fuzz, inspect_samples, mask_trace, topology_counts


def blocks(filename, width):
    if not 1 <= width <= 2**20:
        raise ValueError('invalid read segment')
    with open(filename, 'rb') as stream:
        while buffer := stream.read(width):
            yield buffer


def parser():
    root = argparse.ArgumentParser(description='Inspect and replay routing windows from an MoE telemetry stream')
    root.add_argument('--state', type=Path, default=Path('.expertmeter'))
    cmd = root.add_subparsers(dest='command', required=True)
    for name in ('ingest', 'wire', 'locate-fragments'):
        read_op = cmd.add_parser(name)
        if name == 'ingest':
            read_op.add_argument('name')
        read_op.add_argument('filename')
        read_op.add_argument('--chunk', type=int, default=65536)
        if name != 'wire':
            read_op.add_argument('--tokens', type=int, required=True)
            read_op.add_argument('--experts', type=int, required=True)
        if name == 'locate-fragments':
            read_op.add_argument('--breakdown', action='store_true')
            read_op.add_argument('low', type=int)
            read_op.add_argument('high', type=int)
            read_op.add_argument('--shard', type=int)
    report = cmd.add_parser('report')
    report.add_argument('name')
    report.add_argument('--revision')
    for name in ('history', 'verify', 'coverage'):
        cmd.add_parser(name).add_argument('name')
    compare = cmd.add_parser('compare')
    compare.add_argument('name')
    compare.add_argument('first')
    compare.add_argument('second')
    evidence = cmd.add_parser('evidence')
    evidence.add_argument('name')
    evidence.add_argument('start', type=int)
    evidence.add_argument('stop', type=int)
    expert = cmd.add_parser('expert')
    expert.add_argument('name')
    expert.add_argument('expert', type=int)
    capacity = cmd.add_parser('capacity')
    capacity.add_argument('name')
    capacity.add_argument('limit', type=int)
    capacity.add_argument('--drop-threshold', type=int)
    capacity.add_argument('--rate', action='store_true')
    comparison = cmd.add_parser('capacity-change')
    comparison.add_argument('name')
    comparison.add_argument('old', type=int)
    comparison.add_argument('new', type=int)
    launch = cmd.add_parser('replay')
    launch.add_argument('cycle')
    launch.add_argument('name')
    launch.add_argument('limit', type=int)
    launch.add_argument('--revision')
    launch.add_argument('--mode', choices=('contention', 'isolated'), default='contention')
    launch.add_argument('--expert', type=int)
    for name in ('receipt', 'verify-replay'):
        cmd.add_parser(name).add_argument('launch', type=int)
    cmd.add_parser('replays').add_argument('cycle')
    cmd.add_parser('demo')
    cmd.add_parser('catalog')
    cmd.add_parser('sample-index')
    cmd.add_parser('cycle-audit').add_argument('cycle')
    cmd.add_parser('explain-replay').add_argument('launch', type=int)
    cmd.add_parser('mask-trace').add_argument('width', type=int)
    stats = cmd.add_parser('topology')
    stats.add_argument('count', type=int)
    stats.add_argument('experts', type=int)
    fuzzing = cmd.add_parser('fuzz')
    fuzzing.add_argument('--rounds', type=int, default=12)
    fuzzing.add_argument('--seed', type=int, default=1)
    timing = cmd.add_parser('bench')
    timing.add_argument('--tokens', type=int, default=1000)
    timing.add_argument('--repeats', type=int, default=3)
    cut = cmd.add_parser('fault-replay')
    cut.add_argument('cuts', type=int, nargs='+')
    service = cmd.add_parser('serve')
    service.add_argument('--bind', default='127.0.0.1')
    service.add_argument('--port', type=int, default=8080)
    return root


def run(op):
    match op.command:
        case 'sample-index':
            return inspect_samples()
        case 'topology':
            return topology_counts(op.count, op.experts)
        case 'mask-trace':
            return mask_trace(op.width)
        case 'bench':
            return bench(op.tokens, op.repeats)
        case 'fuzz':
            return fuzz(op.rounds, op.seed)
        case 'fault-replay':
            return cuts(op.cuts)
        case 'wire':
            return inspect(blocks(op.filename, op.chunk))
        case 'locate-fragments':
            entries, detail = read(blocks(op.filename, op.chunk), Window(op.tokens, op.experts))
            if op.breakdown:
                return fragment_breakdown(entries, detail)
            return {'rows': show_fragment_window(entries, op.low, op.high, op.shard), 'analysis': detail}
    repo = Repository(op.state / 'windows.db')
    match op.command:
        case 'ingest':
            return repo.ingest(op.name, Window(op.tokens, op.experts), blocks(op.filename, op.chunk))
        case 'catalog':
            return repo.catalog()
        case 'coverage':
            return repo.coverage(op.name)
        case 'report':
            return repo.get(op.name, op.revision)
        case 'history':
            return repo.history(op.name)
        case 'verify':
            return repo.verify(op.name)
        case 'compare':
            return repo.compare(op.name, op.first, op.second)
        case 'evidence':
            return repo.evidence(op.name, op.start, op.stop)
        case 'expert':
            return repo.expert(op.name, op.expert)
        case 'capacity' | 'capacity-change':
            report = repo.get(op.name)['report']
            experts = report['shape']['experts']
            if op.command == 'capacity-change':
                old = simulate(report['tensor'], Budget(op.old, experts))
                new = simulate(report['tensor'], Budget(op.new, experts))
                return difference(old, new)
            result = simulate(report['tensor'], Budget(op.limit, experts))
            if op.rate:
                return rate(result)
            return result if op.drop_threshold is None else cohort(result, op.drop_threshold)
    lab = Lab(repo, op.state / 'replay.db')
    match op.command:
        case 'cycle-audit':
            return lab.validate_cycle(op.cycle)
        case 'explain-replay':
            return lab.explain(op.launch)
        case 'replay':
            return lab.launch(op.cycle, op.name, op.limit, mode=op.mode, expert=op.expert, revision=op.revision)
        case 'receipt':
            return lab.receipt(op.launch)
        case 'verify-replay':
            return lab.verify(op.launch)
        case 'replays':
            return lab.history(op.cycle)
        case 'demo':
            return demo(repo, lab)
        case 'serve':
            serve(repo, lab, op.bind, op.port)


def main(args=None):
    op = parser().parse_args(args)
    try:
        document = run(op)
    except (KeyError, OSError, ValueError) as exc:
        print(json.dumps({'error': str(exc)}), file=sys.stderr)
        return 1
    if document is not None:
        print(json.dumps(document))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
