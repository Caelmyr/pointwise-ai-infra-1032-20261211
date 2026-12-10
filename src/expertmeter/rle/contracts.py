from dataclasses import dataclass

VERSION = 1
NEWLINE = 10
RECORD = 31
MAX_VARINT = 2**31 - 1
# Bound on the half-frame bytes a reader retains while waiting for the rest of
# a record. A complete legal frame (at most 4096 runs of bounded varints) stays
# well under this; an unterminated stream is rejected at the cap instead of
# growing without limit.
MAX_FRAME_BYTES = 32768


@dataclass(frozen=True)
class Word:
    length: int
    symbol: int

    def __post_init__(self):
        if not 1 <= self.length <= 65536 or not 0 <= self.symbol <= 511:
            raise ValueError('invalid run')


@dataclass(frozen=True)
class RunFrame:
    shard: int
    first: int
    runs: tuple[Word, ...]
    begin: int
    stop: int

    def __post_init__(self):
        if not 0 <= self.shard <= 4095 or not 0 <= self.first < MAX_VARINT:
            raise ValueError('invalid shard or offset')
        if self.begin < 0 or self.stop <= self.begin or not self.runs:
            raise ValueError('invalid frame extent')


@dataclass(frozen=True)
class Reject:
    begin: int
    stop: int
    reason: str
