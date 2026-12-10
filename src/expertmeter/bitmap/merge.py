from .contracts import Coverage, Slot


def flatten(lanes, window):
    if not 1 <= window <= 65536:
        raise ValueError('window size outside route cap')
    fields = [None] * window
    overwritten = 0
    for lane in lanes:
        if lane.high > window:
            raise ValueError('lane goes beyond route tensor')
        for position in range(lane.low, lane.high):
            if fields[position] is not None:
                overwritten += 1
            expert = None if lane.symbol == 0 else lane.symbol - 1
            fields[position] = Slot(position, expert, expert is not None, lane.shard, lane.evidence)
    return Coverage(tuple(fields), overwritten)


def holes(coverage):
    pending = None
    output = []
    for token, row in enumerate(coverage.slots):
        if row is None and pending is None:
            pending = token
        elif row is not None and pending is not None:
            output.append([pending, token])
            pending = None
    if pending is not None:
        output.append([pending, len(coverage.slots)])
    return output


def compress_masks(slots):
    phases = []
    for position, entry in enumerate(slots):
        kind = 'gap' if entry is None else 'valid' if entry.mask else 'padding'
        if phases and phases[-1]['state'] == kind:
            phases[-1]['stop'] = position + 1
        else:
            phases.append({'begin': position, 'stop': position + 1, 'state': kind})
    return phases
