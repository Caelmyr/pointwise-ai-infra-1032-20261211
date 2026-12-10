from dataclasses import dataclass


@dataclass(frozen=True, order=True)
class Claim:
    shard: int
    symbol: int
    proof: tuple[int, int]

    def __post_init__(self):
        if self.shard < 0 or self.symbol < 0:
            raise ValueError('invalid route claim')
        if not 0 <= self.proof[0] < self.proof[1]:
            raise ValueError('missing claim byte evidence')


@dataclass(frozen=True)
class Slot:
    token: int
    expert: int | None
    mask: bool | None
    shard: int | None
    proof: tuple[int, int]
    state: str
    claims: tuple[Claim, ...]

    def __post_init__(self):
        if self.state not in ('valid', 'padding', 'ambiguous'):
            raise ValueError('unknown route slot state')
        if not self.claims:
            raise ValueError('route slot without evidence')
        if self.state == 'ambiguous':
            if self.mask is not None or self.expert is not None or self.shard is not None or self.proof:
                raise ValueError('ambiguous slot cannot pick an expert')
        elif self.mask != (self.expert is not None):
            raise ValueError('inconsistent route slot mask')

    @staticmethod
    def build(token, claims):
        ordered = tuple(sorted(claims))
        symbols = {claim.symbol for claim in ordered}
        if len(symbols) > 1:
            state = 'ambiguous'
        else:
            state = 'padding' if next(iter(symbols)) == 0 else 'valid'
        if state == 'ambiguous':
            expert = None
            mask = None
            shard = None
            proof = ()
        else:
            only = ordered[0]
            expert = None if only.symbol == 0 else only.symbol - 1
            mask = expert is not None
            shard = only.shard
            proof = only.proof
        return Slot(token, expert, mask, shard, proof, state, ordered)


@dataclass(frozen=True)
class Coverage:
    slots: tuple[Slot | None, ...]
    overwritten: int
    ambiguous: int

    @property
    def valid(self):
        return sum(row is not None and row.state == 'valid' for row in self.slots)

    @property
    def pad(self):
        return sum(row is not None and row.state == 'padding' for row in self.slots)
