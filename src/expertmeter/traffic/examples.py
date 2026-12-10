from random import Random

from ..rle.service import packet


def measurement(overlap=False):
    yield packet(0, 0, [(2, 1)])
    yield packet(1, 1 if overlap else 2, [(1, 2), (1, 1), (1, 0)])


def long_words():
    yield packet(0, 0, [(130, 1), (2, 0)])
    yield packet(1, 132, [(7, 130)])


def generated(config):
    for start in range(0, config.count, config.fragment_width):
        words = []
        stop = min(config.count, start + config.fragment_width)
        for token in range(start, stop):
            symbol = token % config.experts + 1 if token % config.pad_every else 0
            if words and words[-1][1] == symbol:
                length, _ = words[-1]
                words[-1] = length + 1, symbol
            else:
                words.append((1, symbol))
        yield packet(start // config.fragment_width % 4096, start, words)


def splits(value, upper, seed):
    if upper < 1:
        raise ValueError('invalid cut width')
    manual = Random(seed)
    cursor = 0
    while cursor < len(value):
        offset = cursor + manual.randint(1, upper)
        yield value[cursor:offset]
        cursor = offset
