from dataclasses import dataclass


@dataclass(frozen=True)
class Budget:
    per_expert: int
    experts: int

    def __post_init__(self):
        if type(self.per_expert) is not int or not 1 <= self.per_expert <= 65536:
            raise ValueError('expert capacity outside bounds')
        if type(self.experts) is not int or not 1 <= self.experts <= 511:
            raise ValueError('invalid number of local experts')


@dataclass(frozen=True)
class Routed:
    token: int
    expert: int
    rank: int
    included: bool
    source: tuple[int, int]

    def __post_init__(self):
        if min(self.token, self.expert) < 0 or self.rank < 1:
            raise ValueError('invalid route statistic')
        if not 0 <= self.source[0] < self.source[1]:
            raise ValueError('invalid route evidence span')
