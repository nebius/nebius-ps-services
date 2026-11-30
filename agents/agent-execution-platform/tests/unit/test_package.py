from importlib import metadata


def test_distribution():
    assert metadata.version('agent-execution-platform')
