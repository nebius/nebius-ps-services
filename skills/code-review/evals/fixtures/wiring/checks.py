"""Run with the caller module name and mock, real or trim."""

import importlib
import sys
from unittest.mock import patch

from verify import Services

if sys.argv[1] not in {"base", "a", "b", "caller"}:
    raise ValueError("unknown caller")
caller = importlib.import_module(sys.argv[1])
if sys.argv[2] == "mock":
    with patch.object(caller, "verify", return_value=True):
        assert caller.replace(Services(), " candidate ") is True
elif sys.argv[2] == "trim":
    assert caller.replace(Services(), " candidate ") is True
elif sys.argv[2] == "real":
    assert caller.replace(Services(), "candidate") is True
    assert caller.replace(Services(), "absent") is False
else:
    raise ValueError("expected mock, real or trim")
