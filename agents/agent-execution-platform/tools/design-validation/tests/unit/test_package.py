from importlib import metadata


def test_distribution():
    assert metadata.version("aep-design-validation")
