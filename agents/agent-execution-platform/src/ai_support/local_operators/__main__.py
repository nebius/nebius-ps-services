"""Restricted file-only enrollment CLI; never a public login entry point."""

import argparse
import asyncio
import inspect
import json
import signal
import sys
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from time import monotonic

import psycopg

from ai_support.contracts import strict_json
from ai_support.login_credentials import KubernetesCredentialResolver, KubernetesRuntime
from ai_support.login_freshness import load_recovery_generation

from .custody import LocalCustody
from .inputs import (
    FACTOR_BYTES,
    PROFILE_BYTES,
    LocalOperatorError,
    RuntimeScope,
    closed,
    output_preflight,
    protected_read,
    require,
)


async def _execute(args):
    if args.action == "journal-publish":
        return await _journal_publish(args)
    if args.action in {"journal-read", "journal-reconcile"}:
        return await _journal_observe(args)
    if args.action.startswith("journal-"):
        return await _journal_execute(args)
    from ai_support.deployment_control.installation_local_operators import original_local_operators

    from .original_inputs import load_operator_inputs

    fields = {
        "prepare": {"username", "operator_id", "expected_revision"},
        "confirm": {"enrollment_id", "expected_revision"},
        "reconcile": {"enrollment_id"},
        "abandon": {"enrollment_id"},
        "status": {"enrollment_id"},
        "disable": {"operator_id", "expected_revision"},
    }
    command = closed(protected_read(Path(args.command_file)), fields[args.action])
    factor_action = args.action in ("prepare", "confirm")
    require(bool(args.factor_file) == factor_action)
    require(bool(args.output_file) == (args.action == "prepare"))
    values = None
    if args.action == "confirm":
        # Confirmation input is supplied only after original authentication.
        output_preflight(Path(args.factor_file))
    elif args.action == "prepare":
        values = closed(
            protected_read(Path(args.factor_file), FACTOR_BYTES),
            {"password"},
        )
    arguments = load_operator_inputs(Path(args.installation_inputs_file))
    try:
        async with original_local_operators(**arguments) as owner:
            if args.action == "prepare":
                return await owner.prepare(
                    command["username"],
                    values["password"],
                    Path(args.output_file),
                    operator_id=command["operator_id"],
                    expected_revision=command["expected_revision"],
                )
            if args.action == "confirm":
                values = await _confirmation_factors(owner, Path(args.factor_file))
                return await owner.confirm(
                    command["enrollment_id"],
                    values["password"],
                    values["totp"],
                    values["confirmation_nonce"],
                    expected_revision=command["expected_revision"],
                )
            if args.action == "disable":
                return await owner.disable(
                    command["operator_id"], expected_revision=command["expected_revision"]
                )
            return await getattr(owner, args.action)(command["enrollment_id"])
    finally:
        arguments["cancel_event"].set()
        await _retain_operator_cleanup(sys.exception(), arguments["witness"])


async def _confirmation_factors(service, path):
    """Wait for fresh operator input without reserving an attempt or holding SQL locks."""
    owner = service._owner
    output_preflight(path)
    owner.local()
    print("Ready for protected confirmation factors.", file=sys.stderr, flush=True)
    refresh_at = monotonic() + 20
    while True:
        owner.local()
        try:
            path.lstat()
        except FileNotFoundError:
            if monotonic() >= refresh_at:
                await owner.fresh()
                refresh_at = monotonic() + 20
            await asyncio.sleep(0.1)
            continue
        return closed(
            protected_read(path, FACTOR_BYTES), {"password", "totp", "confirmation_nonce"}
        )


async def _retain_operator_cleanup(original, witness):
    from ai_support.deployment_control.installation_database_custody import (
        InstallationDatabaseCleanupPending,
    )
    from ai_support.deployment_control.installation_issuer import _CUSTODY
    from ai_support.deployment_control.installation_journal_custody import (
        InstallationJournalCleanupPending,
    )
    from ai_support.deployment_control.installation_local_key import OriginalLocalKeyCleanupPending

    kinds = (
        *_CUSTODY,
        InstallationDatabaseCleanupPending,
        InstallationJournalCleanupPending,
        OriginalLocalKeyCleanupPending,
    )
    pending, seen, owners = [original], set(), []
    while pending:
        error = pending.pop()
        if error is None or id(error) in seen:
            continue
        seen.add(id(error))
        if isinstance(error, kinds) and all(error.owner is not item for item in owners):
            owners.append(error.owner)
        pending.extend((error.__cause__, error.__context__))
    if all(witness is not item for item in owners):
        owners.append(witness)

    async def finish():
        delayed = False
        for owner in owners:
            while True:
                try:
                    result = await asyncio.to_thread(owner.close)
                    if inspect.isawaitable(result):
                        result = await result
                    if result is True or result is None:
                        break
                except Exception:
                    pass
                if not delayed:
                    delayed = True
                    with suppress(OSError, ValueError):
                        print("Local operator cleanup pending; result withheld.", file=sys.stderr)
                await asyncio.sleep(0.1)
        if delayed:
            raise LocalOperatorError("Local operator cleanup did not complete normally")

    cleanup = asyncio.create_task(finish())
    cancellation = None
    while not cleanup.done():
        try:
            await asyncio.shield(cleanup)
        except asyncio.CancelledError as error:
            cancellation = cancellation or error
        except Exception:
            break
    cleanup.result()
    if cancellation is not None:
        raise cancellation


async def _journal_publish(args):
    from ai_support.deployment_control.runtime_journal import original_runtime_journal

    from .original_inputs import load_journal_publication_inputs

    arguments = load_journal_publication_inputs(Path(args.installation_inputs_file))
    try:
        async with original_runtime_journal(**arguments) as publisher:
            result = await publisher.publish_next()
        return {
            "state": result.state,
            "local_quiescent": result.local_quiescent,
            "operation_id": result.operation_id,
            "receipt": None if result.receipt is None else strict_json(result.receipt),
        }
    finally:
        arguments["cancel_event"].set()
        await _retain_operator_cleanup(sys.exception(), arguments["witness"])


async def _journal_execute(args):
    from .journal import FrozenPublishedPrefix, LocalJournal, PublicationObservation
    from .journal_storage import deadline

    common = {"deployment_id", "environment_id", "deadline"}
    extra = {
        "journal-attach": set(),
        "journal-freeze": {"expected_head", "freeze_id"},
    }
    require(args.factor_file is None and args.output_file is None)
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
    owner = None
    try:
        binding = strict_json(protected_read(Path(args.binding_file)))
        url = protected_read(Path(args.database_file)).decode("utf-8")
        owner = LocalJournal(
            scope,
            profile,
            protected_read(Path(args.journal_binding_file)),
            Path(args.journal_installation_file),
            LocalCustody(resolver),
            migration_binding=binding,
            migration_url=url,
        )
        if args.action == "journal-attach":
            return (await owner.attach_journal(expires)).record()
        require(args.action == "journal-freeze")
        observed = await owner.attach_journal(expires)
        require(observed.record() == command["expected_head"])
        result = await owner.freeze_published(observed, command["freeze_id"], expires)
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
        cleanup = asyncio.create_task(_journal_cleanup(owner, resolver))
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


async def _journal_observe(args):
    from ai_support.deployment_control.runtime_journal import original_journal_observation

    from .original_inputs import load_journal_observation_inputs

    fields = {"object_version", "sequence"} if args.action == "journal-read" else {"operation_id"}
    command = closed(protected_read(Path(args.command_file)), fields)
    arguments = load_journal_observation_inputs(Path(args.installation_inputs_file))
    try:
        async with original_journal_observation(**arguments) as observer:
            if args.action == "journal-read":
                result = await observer.read_verified_entry(
                    command["object_version"], command["sequence"]
                )
            else:
                result = await observer.reconcile_publication(command["operation_id"])
        if args.action == "journal-read":
            return strict_json(result)
        return {
            "state": result.state,
            "local_quiescent": result.local_quiescent,
            "operation_id": result.operation_id,
            "receipt": strict_json(result.receipt),
        }
    finally:
        arguments["cancel_event"].set()
        await _retain_operator_cleanup(sys.exception(), arguments["witness"])


async def _journal_cleanup(owner, resolver):
    """Keep exact child ownership until observed reap; never resume product work."""
    failed = False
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
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("prepare", "confirm", "reconcile", "abandon", "status", "disable"):
        command = actions.add_parser(action)
        command.add_argument(
            "--installation-inputs-file",
            required=True,
            help="Protected original installation input manifest",
        )
        command.add_argument("--command-file", required=True, help="Protected action input")
        command.set_defaults(factor_file=None, output_file=None)
        if action in {"prepare", "confirm"}:
            command.add_argument(
                "--factor-file",
                required=True,
                help="Existing protected password file"
                if action == "prepare"
                else "New protected confirmation file; create only after readiness is printed",
            )
        if action == "prepare":
            command.add_argument(
                "--output-file", required=True, help="New exclusive0600 enrollment output"
            )
    publication = actions.add_parser("journal-publish")
    publication.add_argument(
        "--installation-inputs-file",
        required=True,
        help="Protected original runtime journal-publication input manifest",
    )
    for action in ("journal-read", "journal-reconcile"):
        command = actions.add_parser(action)
        command.add_argument(
            "--installation-inputs-file",
            required=True,
            help="Protected original runtime journal-observation input manifest",
        )
        command.add_argument("--command-file", required=True, help="Protected action input")
    for action in ("journal-attach", "journal-freeze"):
        command = actions.add_parser(action)
        for name in (
            "binding",
            "database",
            "profile",
            "recovery-generation",
            "kubernetes-runtime",
            "command",
            "journal-binding",
            "journal-installation",
        ):
            command.add_argument(
                "--" + name + "-file", required=True, help="Protected owner-only journal input"
            )
        command.set_defaults(factor_file=None, output_file=None)
    args = parser.parse_args(argv)
    try:
        result = asyncio.run(_journal_command(args))
        print(json.dumps(result, sort_keys=True, separators=(",", ":")))
        return 0
    except (ValueError, TypeError, UnicodeError, OSError, KeyError, RuntimeError, psycopg.Error):
        print("Local operator command rejected.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
