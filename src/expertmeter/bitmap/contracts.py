from dataclasses import dataclass


@dataclass(frozen=True)
class Slot:
    token: int
    expert: int | None
    mask: bool
    shard: int
    proof: tuple[int, int]

    def __post_init__(self):
        if self.token < 0 or self.shard < 0 or self.mask != (self.expert is not None):
            raise ValueError('inconsistent route slot mask')
        if self.expert is not None and self.expert < 0:
            raise ValueError('negative expert identifier')
        if not 0 <= self.proof[0] < self.proof[1]:
            raise ValueError('missing slot byte evidence')


@dataclass(frozen=True)
class Coverage:
    slots: tuple[Slot | None, ...]
    overwritten: int

    @property
    def valid(self):
        return sum(row is not None and row.mask for row in self.slots)

    @property
    def pad(self):
        return sum(row is not None and not row.mask for row in self.slots)
