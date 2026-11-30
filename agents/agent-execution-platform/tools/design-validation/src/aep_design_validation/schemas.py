"""Schema factory for isolated synthetic predicates: no remote retrieval."""

from jsonschema import Draft202012Validator
from referencing import Registry


def validator(schema, *args, **kwargs):
    kwargs.setdefault("registry", Registry())
    return Draft202012Validator(schema, *args, **kwargs)
