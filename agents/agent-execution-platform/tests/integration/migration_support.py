"""Patch actual migration owners for explicit historical fixture setup only."""

from importlib import import_module

from ai_support.db.migration_inventory import application_inventory


def migration_module(name):
    matches = [u for u in application_inventory() if u.entrypoint.split(":")[1] == name]
    assert len(matches) == 1, name
    return import_module(matches[0].entrypoint.split(":")[0])


def migration_function(name):
    return getattr(migration_module(name), name)
