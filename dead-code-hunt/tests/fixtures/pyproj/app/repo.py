"""Repository for the test fixture: the shadowing case.

`sample` has no callers. scripts/run.py has a loop variable also
named `sample` -- that is a different binding, not a caller.
"""


class Repo:
    def sample(self, n):
        return list(range(n))
