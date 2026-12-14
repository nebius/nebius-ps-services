"""One installed Unix process command for the existing catalog worker."""

from __future__ import annotations

import asyncio
import signal
import sys

_HELP = """Usage: python -m ai_support.model_gateway catalog --config /absolute/config.json

Run catalog pickup from existing protected deployment inputs.
SIGINT and SIGTERM stop new intake and join current work before exit.
"""


async def run(path: str) -> None:
    """Own signal handling in the CLI's fresh main-thread event loop."""
    from .app import _owned_call
    from .catalog_runtime import load_catalog_runtime
    from .catalog_startup import run_catalog_gateway

    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    attempted = []
    try:
        for signum in (signal.SIGINT, signal.SIGTERM):
            attempted.append(signum)
            loop.add_signal_handler(signum, stop.set)
        runtime = await _owned_call(load_catalog_runtime, path)
        await run_catalog_gateway(
            stop_event=stop,
            poll_interval_seconds=runtime.poll_interval_seconds,
            **runtime.gateway_inputs,
        )
    finally:
        failed = False
        for signum in reversed(attempted):
            try:
                loop.remove_signal_handler(signum)
            except Exception:
                failed = True
        if failed:
            raise RuntimeError("Catalog gateway signal cleanup failed") from None


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args in (["--help"], ["-h"], ["catalog", "--help"], ["catalog", "-h"]):
        print(_HELP, end="")
        return 0
    if len(args) != 3 or args[:2] != ["catalog", "--config"]:
        print("Catalog gateway command rejected.", file=sys.stderr)
        return 2
    previous = []
    failed = False
    try:
        previous = [(sig, signal.getsignal(sig)) for sig in (signal.SIGINT, signal.SIGTERM)]
        if any(handler is None for _, handler in previous):
            raise RuntimeError("Catalog gateway signal ownership unavailable")
        asyncio.run(run(args[2]))
    except (Exception, KeyboardInterrupt):
        failed = True
    finally:
        # Runner closes its loop before these process handlers are restored.
        # A late loop cleanup must not replace a restored caller-owned handler.
        for signum, handler in previous:
            try:
                signal.signal(signum, handler)
            except Exception:
                failed = True
    if failed:
        print("Catalog gateway unavailable.", file=sys.stderr)
        return 1
    return 0
