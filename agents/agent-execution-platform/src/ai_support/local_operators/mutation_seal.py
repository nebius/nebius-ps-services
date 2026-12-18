"""Closed local source seals and narrow original-custody interfaces."""

from psycopg.types.json import Jsonb

from .inputs import MAX_REVISION, require
from .installation import read_platform
from .journal import sha, shape

FORMAT = "aep.local-mutation-seal.v1"
FIELDS = {
    "format",
    "original_installation",
    "completed_enrollment",
    "epoch",
    "sequence",
    "head_sha256",
}


def record(anchor):
    return {"format": FORMAT, **{key: anchor[key] for key in FIELDS - {"format"}}}


def validate_observation(payload, result):
    shape(result, {"state", "seal"})
    require(result["state"] in {"open", "sealed"})
    seal = result["seal"]
    if result["state"] == "open":
        require(seal is None)
        return result
    shape(seal, FIELDS)
    require(seal["format"] == FORMAT and seal["original_installation"] == payload["origin"])
    require(type(seal["completed_enrollment"]) is bool)
    for key in ("epoch", "sequence"):
        require(type(seal[key]) is int and 0 <= seal[key] <= MAX_REVISION)
    sha(seal["head_sha256"])
    return result


def execute(connection, payload, action):
    require(action in {"seal", "seal-observe"})
    origin = payload["origin"]
    identity = origin["identity"]
    key = identity["deployment_id"], identity["environment_id"]
    anchor = read_platform(connection, key, for_update=action == "seal")
    require(anchor is not None and anchor["original_installation"] == origin)
    require(anchor["recovery_generation"] == identity["recovery_generation"])
    seal = anchor["mutation_seal"]
    if action == "seal":
        require(seal is None)
        seal = record(anchor)
        validate_observation(payload, {"state": "sealed", "seal": seal})
        require(
            connection.execute(
                "UPDATE aep.local_platforms SET mutation_seal=%s WHERE deployment_id=%s "
                "AND environment_id=%s AND mutation_seal IS NULL",
                (Jsonb(seal), *key),
            ).rowcount
            == 1
        )
    elif seal is not None:
        require(seal == record(anchor))
    return validate_observation(
        payload, {"state": "open" if seal is None else "sealed", "seal": seal}
    )


class LocalMutationSeal:
    def __init__(self, owner):
        from ai_support.deployment_control.migration_journal import _MigrationJournalOwner

        require(type(owner) is _MigrationJournalOwner and owner.purpose == "seal")
        owner.local()
        self._owner = owner

    async def seal_source(self):
        owner = self._owner
        owner.begin_action()
        written = await owner.call("seal")
        observed = await owner.call("seal-observe")
        require(observed == written and observed["state"] == "sealed")
        await owner.fresh()
        require(owner.quiet())
        return observed


class LocalMutationSealObservation:
    def __init__(self, owner):
        from ai_support.deployment_control.migration_journal import _MigrationJournalOwner

        require(type(owner) is _MigrationJournalOwner and owner.purpose == "seal-observation")
        owner.local()
        self._owner = owner

    async def observe_seal(self):
        owner = self._owner
        owner.begin_action()
        observed = await owner.call("seal-observe")
        await owner.fresh()
        require(owner.quiet())
        return observed
