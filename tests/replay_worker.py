"""Helper used by the cross-process replay reservation regression.

Run as an independent OS process against an on-disk ExpertMeter archive so the
single-per-cycle device reservation is exercised across real SQLite clients.
"""
import argparse
import json
import sys
from pathlib import Path

# The interpreter runs isolated (-I), so make the workspace package explicit
# instead of relying on PYTHONPATH or the current working directory.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))

from expertmeter.rehearsal.service import Lab
from expertmeter.repository.service import Repository


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--state', required=True)
    parser.add_argument('--cycle', required=True)
    parser.add_argument('--capture', required=True)
    parser.add_argument('--capacity', type=int, default=1)
    parser.add_argument('--mode', default='contention')
    parser.add_argument('--expert', type=int)
    args = parser.parse_args(argv)
    repo = Repository(args.state + '/windows.db')
    lab = Lab(repo, args.state + '/replay.db')
    try:
        receipt = lab.launch(args.cycle, args.capture, args.capacity,
                             mode=args.mode, expert=args.expert)
    except ValueError as exc:
        print(json.dumps({'error': str(exc)}))
        return 1
    print(json.dumps(receipt))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
