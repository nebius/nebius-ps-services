"""Restricted file-only enrollment CLI; never a public login entry point."""

import argparse
import asyncio
import json
import signal
import sys
from contextlib import suppress
from datetime import datetime
from pathlib import Path

import psycopg

from ai_support.contracts import strict_json
from ai_support.db.pool import DomainPool
from ai_support.login_credentials import KubernetesCredentialResolver, KubernetesRuntime
from ai_support.login_freshness import load_recovery_generation

from .custody import LocalCustody
from .inputs import (
    FACTOR_BYTES,
    PROFILE_BYTES,
    EnrollmentInputs,
    LocalOperatorError,
    RuntimeScope,
    closed,
    protected_read,
    require,
)
from .service import LocalOperators


async def _execute(args):
    if args.action.startswith("journal-"):
        return await _journal_execute(args)
    require(args.protected_key_file is not None)
    require(args.journal_binding_file is None and args.journal_installation_file is None)
    common = {"deployment_id", "environment_id"}
    fields = {
        "initialize": common,
        "prepare": common | {"username", "operator_id", "expected_revision"},
        "confirm": common | {"enrollment_id", "expected_revision"},
        "reconcile": common | {"enrollment_id"},
        "abandon": common | {"enrollment_id"},
        "status": common | {"enrollment_id"},
        "disable": common | {"operator_id", "expected_revision"},
    }
    command = closed(protected_read(Path(args.command_file)), fields[args.action])
    enrollment = EnrollmentInputs.from_profile(
        protected_read(Path(args.profile_file), PROFILE_BYTES),
        command["deployment_id"],
        command["environment_id"],
        load_recovery_generation(Path(args.recovery_generation_file)),
    )
    runtime = closed(
        protected_read(Path(args.kubernetes_runtime_file)),
        {"api_origin", "namespace", "ca_file", "token_file"},
    )
    resolver = KubernetesCredentialResolver(KubernetesRuntime(**runtime))
    owner = None
    try:
        owner = LocalOperators(
            enrollment,
            strict_json(protected_read(Path(args.binding_file))),
            protected_read(Path(args.database_file)).decode("utf-8"),
            LocalCustody(resolver),
            protected_read(Path(args.protected_key_file), 32),
        )
        factor_action = args.action in ("prepare", "confirm")
        require(bool(args.factor_file) == factor_action)
        require(bool(args.output_file) == (args.action == "prepare"))
        if args.action == "initialize":
            owner.initialize()
            return {"state": "anchored"}
        if args.action == "prepare":
            values = closed(protected_read(Path(args.factor_file), FACTOR_BYTES), {"password"})
            require((command["operator_id"] is None) == (command["expected_revision"] is None))
            return await owner.prepare(
                command["username"],
                values["password"],
                Path(args.output_file),
                operator_id=command["operator_id"],
                expected_revision=command["expected_revision"],
            )
        if args.action == "confirm":
            values = closed(
                protected_read(Path(args.factor_file), FACTOR_BYTES),
                {"password", "totp", "confirmation_nonce"},
            )
            return await owner.confirm(
                command["enrollment_id"],
                values["password"],
                values["totp"],
                values["confirmation_nonce"],
                expected_revision=command["expected_revision"],
            )
        if args.action == "reconcile":
            return await owner.reconcile(command["enrollment_id"])
        if args.action == "disable":
            return owner.disable(
                command["operator_id"], expected_revision=command["expected_revision"]
            )
        return getattr(owner, args.action)(command["enrollment_id"])
    finally:
        if owner is not None:
            owner.close()
        await resolver.close()


async def _journal_execute(args):
    from .journal import FrozenPublishedPrefix, LocalJournal, PublicationObservation
    from .journal_storage import deadline

    common = {"deployment_id", "environment_id", "deadline"}
    extra = {
        "journal-attach": set(),
        "journal-publish": set(),
        "journal-reconcile": {"operation_id"},
        "journal-freeze": {"expected_head", "freeze_id"},
        "journal-read": {"object_version", "sequence"},
    }
    require(
        args.protected_key_file is None and args.factor_file is None and args.output_file is None
    )
    require(args.journal_binding_file is not None and args.journal_installation_file is not None)
    command = closed(protected_read(Path(args.command_file)), common | extra[args.action])
    expires = datetime.fromisoformat(command["deadline"])
    deadline(expires)
    profile = protected_read(Path(args.profile_file), PROFILE_BYTES)
    scope = RuntimeScope.from_profile(
        profile,
        command["deployment_id"],
        command["environment_id"],
        load_recovery_generation(Path(args.recovery_generation_file)),
    )
    runtime = closed(
        protected_read(Path(args.kubernetes_runtime_file)),
        {"api_origin", "namespace", "ca_file", "token_file"},
    )
    resolver = KubernetesCredentialResolver(KubernetesRuntime(**runtime))
    owner = pool = None
    try:
        binding = strict_json(protected_read(Path(args.binding_file)))
        url = protected_read(Path(args.database_file)).decode("utf-8")
        if args.action == "journal-publish":
            pool = DomainPool(binding, url)
            pool.open()
            authority = {"pool": pool}
        else:
            authority = {"migration_binding": binding, "migration_url": url}
        owner = LocalJournal(
            scope,
            profile,
            protected_read(Path(args.journal_binding_file)),
            Path(args.journal_installation_file),
            LocalCustody(resolver),
            **authority,
        )
        if args.action == "journal-attach":
            return (await owner.attach_journal(expires)).record()
        if args.action == "journal-publish":
            result = await owner.publish_next(expires)
        elif args.action == "journal-freeze":
            observed = await owner.attach_journal(expires)
            require(observed.record() == command["expected_head"])
            result = await owner.freeze_published(observed, command["freeze_id"], expires)
        elif args.action == "journal-reconcile":
            result = await owner.reconcile_publication(command["operation_id"], expires)
        else:
            return strict_json(
                await owner.read_verified_entry(
                    command["object_version"], command["sequence"], expires
                )
            )
        if type(result) is FrozenPublishedPrefix:
            return {
                "scope": strict_json(result.scope),
                "freeze_id": result.freeze_id,
                "observed_head": result.observed_head.record(),
            }
        require(type(result) is PublicationObservation)
        return {
            "state": result.state,
            "local_quiescent": result.local_quiescent,
            "operation_id": result.operation_id,
            "receipt": None if result.receipt is None else strict_json(result.receipt),
        }
    finally:
        original = sys.exception()
        cleanup = asyncio.create_task(_journal_cleanup(owner, pool, resolver))
        cancellation = None
        while not cleanup.done():
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError as error:
                cancellation = cancellation or error
            except Exception:
                break
        try:
            cleanup.result()
        except Exception:
            if original is None and cancellation is None:
                raise
        if cancellation is not None and original is None:
            raise cancellation


async def _journal_cleanup(owner, pool, resolver):
    """Keep exact child ownership until observed reap; never resume product work."""
    failed = False
    try:
        if pool is not None:
            pool.close()
    except Exception:
        failed = True
    try:
        await resolver.close()
    except Exception:
        failed = True
    pending = False
    while owner is not None:
        try:
            if owner.close():
                break
        except Exception:
            # An exception is not positive child quiescence.
            pass
        if not pending:
            pending = True
            # A closed diagnostic stream cannot discard the child owner.
            with suppress(OSError, ValueError):
                print("Local journal cleanup pending; result withheld.", file=sys.stderr)
        await asyncio.sleep(0.1)
    if failed or pending:
        raise LocalOperatorError("Local journal cleanup did not complete normally") from None


async def _journal_command(args):
    """One-shot Unix CLI signal ownership, restored after retained cleanup."""
    loop, task = asyncio.get_running_loop(), asyncio.current_task()
    previous = {}
    received = []

    def cancel(signum):
        if not received:
            received.append(signum)
            task.cancel()

    try:
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.getsignal(signum)
            loop.add_signal_handler(signum, cancel, signum)
        try:
            result = await _execute(args)
        except asyncio.CancelledError:
            if received:
                raise SystemExit(128 + received[0]) from None
            raise
        if received:
            raise SystemExit(128 + received[0])
        return result
    finally:
        for signum, handler in previous.items():
            loop.remove_signal_handler(signum)
            signal.signal(signum, handler)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Private local-operator enrollment; no public login or recovery reopening."
    )
    parser.add_argument(
        "action",
        choices=(
            "initialize",
            "prepare",
            "confirm",
            "reconcile",
            "abandon",
            "status",
            "disable",
            "journal-attach",
            "journal-publish",
            "journal-reconcile",
            "journal-freeze",
            "journal-read",
        ),
    )
    for name in (
        "binding",
        "database",
        "profile",
        "recovery-generation",
        "kubernetes-runtime",
        "command",
    ):
        parser.add_argument(
            "--" + name + "-file", required=True, help="Protected owner-only input file"
        )
    parser.add_argument(
        "--protected-key-file", help="Protected enrollment key; not accepted by journal actions"
    )
    parser.add_argument("--journal-binding-file", help="Protected regular-bucket journal binding")
    parser.add_argument(
        "--journal-installation-file", help="Original installation locator, UID and genesis"
    )
    parser.add_argument("--factor-file", help="Protected password/confirmation input; never inline")
    parser.add_argument(
        "--output-file", help="New exclusive0600 enrollment output in an owner-only directory"
    )
    args = parser.parse_args(argv)
    try:
        result = asyncio.run(
            _journal_command(args) if args.action.startswith("journal-") else _execute(args)
        )
        print(json.dumps(result, sort_keys=True, separators=(",", ":")))
        return 0
    except (ValueError, TypeError, UnicodeError, OSError, KeyError, psycopg.Error):
        print("Local operator command rejected.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
