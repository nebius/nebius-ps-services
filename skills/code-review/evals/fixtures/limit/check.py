import sys
from importlib import import_module

if sys.argv[1] not in {"before", "candidate"}:
    raise ValueError("unknown version")
accepts = import_module(sys.argv[1]).accepts
assert accepts(3, 3)
assert accepts(0, 3)
assert not accepts(-1, 3)
assert not accepts(4, 3)
