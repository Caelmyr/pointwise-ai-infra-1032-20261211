from .contracts import Claim, Coverage, Slot


def flatten(lanes, window):
    if not 1 <= window <= 65536:
        raise ValueError('window size outside route cap')
    evidence = [{} for _ in range(window)]
    overwritten = 0
    for lane in lanes:
        if lane.high > window:
            raise ValueError('lane goes beyond route tensor')
        claim = Claim(lane.shard, lane.symbol, lane.evidence)
        for position in range(lane.low, lane.high):
            bucket = evidence[position]
            key = (claim.shard, claim.symbol, claim.proof)
            if key not in bucket:
                if bucket:
                    # A second, distinct source writes this token position.
                    overwritten += 1
                bucket[key] = claim
    fields = []
    ambiguous = 0
    for position, bucket in enumerate(evidence):
        if not bucket:
            fields.append(None)
            continue
        slot = Slot.build(position, bucket.values())
        if slot.state == 'ambiguous':
            ambiguous += 1
        fields.append(slot)
    return Coverage(tuple(fields), overwritten, ambiguous)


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


def unresolved(coverage):
    """Token ranges that cannot be replayed as verified routes: holes plus
    every position whose overlapping evidence is in conflict."""
    pending = None
    output = []
    for token, row in enumerate(coverage.slots):
        weak = row is None or row.state == 'ambiguous'
        if weak and pending is None:
            pending = token
        elif not weak and pending is not None:
            output.append([pending, token])
            pending = None
    if pending is not None:
        output.append([pending, len(coverage.slots)])
    return output


def compress_masks(slots):
    phases = []
    for position, entry in enumerate(slots):
        kind = 'gap' if entry is None else entry.state
        if phases and phases[-1]['state'] == kind:
            phases[-1]['stop'] = position + 1
        else:
            phases.append({'begin': position, 'stop': position + 1, 'state': kind})
    return phases
