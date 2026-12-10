from .contracts import Routed


class Counters:
    def __init__(self, budget):
        self.budget = budget
        self.total = [0] * budget.experts
        self.spill = [0] * budget.experts
        self.first_dropped = [None] * budget.experts
        self.cursor = -1

    def route(self, datum):
        token = datum['token']
        if token <= self.cursor:
            raise ValueError('route tensor token order is not strictly increasing')
        self.cursor = token
        # Padding and ambiguous slots are never dispatched as routes.
        if datum.get('state') != 'valid':
            return None
        expert = datum['expert']
        if type(expert) is not int or not 0 <= expert < self.budget.experts:
            raise ValueError('slot outside active expert topology')
        self.total[expert] += 1
        rank = self.total[expert]
        included = rank <= self.budget.per_expert
        if not included:
            self.spill[expert] += 1
            if self.first_dropped[expert] is None:
                self.first_dropped[expert] = token
        return Routed(token, expert, rank, included, tuple(datum['proof']))

    def counts(self):
        return [{'expert': position, 'requested': count, 'dropped': self.spill[position],
                 'first_dropped': self.first_dropped[position], 'dispatched': count - self.spill[position]}
                for position, count in enumerate(self.total)]
