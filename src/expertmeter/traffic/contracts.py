from dataclasses import dataclass


@dataclass(frozen=True)
class Pattern:
    count: int
    experts: int = 4
    fragment_width: int = 97
    pad_every: int = 9

    def __post_init__(self):
        if not 1 <= self.count <= 65536 or not 1 <= self.experts <= 511:
            raise ValueError('pattern case outside topology')
        if not 1 <= self.fragment_width <= 4096 or self.pad_every < 2:
            raise ValueError('invalid fragmentation pattern')

    def expected_masked(self):
        return (self.count + self.pad_every - 1) // self.pad_every
