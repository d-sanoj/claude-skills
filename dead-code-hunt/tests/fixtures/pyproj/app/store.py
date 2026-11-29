"""Store for the test fixture: the docstring-mention case.

The module docstring lists ``from_file`` among the API, but nothing
calls it. A mention is not a use.
"""


class Store:
    @classmethod
    def from_file(cls, path):
        """Load a saved store."""
        return cls()
