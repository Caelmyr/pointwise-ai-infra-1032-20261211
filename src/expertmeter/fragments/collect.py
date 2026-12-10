from .contracts import Lane


class Collector:
    def __init__(self, window):
        self.window = window
        self.identities = {}
        self.frames = {}
        self.runs = []
        self.duplicates = 0
        self.mismatches = []

    def ingest(self, frame):
        key = frame.shard, frame.first
        length = sum(item.length for item in frame.runs)
        if frame.first + length > self.window.tokens:
            raise ValueError('fragment_beyond_window')
        if any(item.symbol > self.window.experts for item in frame.runs):
            raise ValueError('fragment_expert_outside_window')
        known = self.identities.get(key)
        if known is not None:
            if known.runs != frame.runs:
                # Same shard and start with different content is not a
                # protocol error to discard: every overlapping token becomes
                # ambiguous and both original byte ranges stay attached.
                self.mismatches.append({'shard': frame.shard, 'first': frame.first,
                                        'ranges': [[known.begin, known.stop], [frame.begin, frame.stop]]})
            elif frame.begin != known.begin:
                # A byte-identical replay for the same shard and start is
                # idempotent: adopt the resend exactly once.
                self.duplicates += 1
                return
        if len(self.frames) == self.window.tokens * 2:
            raise ValueError('fragment_budget_exhausted')
        self.identities.setdefault(key, frame)
        self.frames[(key, frame.begin)] = frame
        tail = frame.first
        for number, word in enumerate(frame.runs):
            high = tail + word.length
            self.runs.append(Lane(frame.shard, number, tail, high, word.symbol, (frame.begin, frame.stop)))
            tail = high

    def shard_sizes(self):
        totals = {}
        for lane in self.runs:
            totals[lane.shard] = totals.get(lane.shard, 0) + lane.high - lane.low
        return totals

    def by_shard(self, which=None):
        rows = (item for item in self.runs if which is None or item.shard == which)
        return sorted(rows, key=lambda item: (item.shard, item.low, item.high, item.number))
