"""Application sequence shared by checked database workflow owners."""

from importlib import import_module

from ai_support.db.migration_inventory import application_inventory


def migrate_application(connection, ledger, runtime):
    """Run the fixed packaged inventory inside the caller's checked transaction."""
    for unit in application_inventory():
        module, function = unit.entrypoint.split(":")
        getattr(import_module(module), function)(connection, ledger, runtime)
