"""Nonexecuting expected code inventory, never a complete binding closure."""

from __future__ import annotations

import platform
import sys
import sysconfig
import threading
import types
from dataclasses import dataclass, field

from ai_support._protected_key import check_cancelled
from ai_support.contracts import canonical_json

from .expected_sources import FILENAME_ROOT, ExpectedSources, _sha, _validate_sources
from .process_code import canonicalize_code_object
from .process_records import CLOSURE_LIMIT, ExpectedCodeRecord

CODE_RECORD_LIMIT = 4096


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class CompiledExpectedCodes:
    manifest_sha256: str
    application_wheel_sha256: str
    plan_sha256: str
    runtime_lock_sha256: str
    trusted_base_sha256: str
    code_records: tuple[ExpectedCodeRecord, ...]
    root_bindings: tuple[tuple[str, str], ...]
    python_version: str
    cache_tag: str
    compiler_platform: str
    compiler_soabi: str | None
    format: str = field(default="aep.gateway-expected-code-inventory.v1", init=False)
    authority_granted: bool = field(default=False, init=False)
    complete_bindings: bool = field(default=False, init=False)
    compatibility_qualified: bool = field(default=False, init=False)
    qualified_for_runtime: bool = field(default=False, init=False)


def compile_expected_codes(
    sources: ExpectedSources, *, cancel_event: threading.Event
) -> CompiledExpectedCodes:
    """Compile retained bytes without executing any selected module or expression.

    Content can be caller-constructed and is not proof of authentication. Native
    compilation is bounded by source size but cannot be cancelled midway; checks
    surround each compile and traversal step, without a hard deadline guarantee.
    """
    check_cancelled(cancel_event)
    try:
        captured = _validate_sources(sources, cancel_event)
        version = platform.python_version()
        if (
            sys.implementation.name != "cpython"
            or sys.version_info[:2] != (3, 12)
            or version != captured.python_version
            or sys.implementation.cache_tag != captured.cache_tag
        ):
            raise ValueError("gateway_expected_code_input")
        records, total = [], 0
        for source in captured.modules:
            check_cancelled(cancel_event)
            module = compile(
                source.source_bytes,
                FILENAME_ROOT + "/" + source.member_path,
                "exec",
                dont_inherit=True,
                optimize=0,
            )
            check_cancelled(cancel_event)
            pending = [(module, ())]
            while pending:
                check_cancelled(cancel_event)
                code, path = pending.pop()
                if len(records) >= CODE_RECORD_LIMIT:
                    raise ValueError("gateway_expected_code_input")
                raw = canonicalize_code_object(code)
                total += len(raw)
                if total > CLOSURE_LIMIT:
                    raise ValueError("gateway_expected_code_input")
                identity = canonical_json(
                    {"module_name": source.module_name, "const_index_path": list(path)}
                )
                records.append(
                    ExpectedCodeRecord(
                        code_id="code:" + _sha(identity),
                        module_name=source.module_name,
                        member_path=source.member_path,
                        source_sha256=source.source_sha256,
                        canonical_code=raw,
                        canonical_code_sha256=_sha(raw),
                    )
                )
                for index, item in enumerate(code.co_consts):
                    check_cancelled(cancel_event)
                    if type(item) is types.CodeType:
                        if len(records) + len(pending) >= CODE_RECORD_LIMIT:
                            raise ValueError("gateway_expected_code_input")
                        pending.append((item, (*path, index)))
        check_cancelled(cancel_event)
        return CompiledExpectedCodes(
            manifest_sha256=captured.manifest_sha256,
            application_wheel_sha256=captured.application_wheel_sha256,
            plan_sha256=captured.plan_sha256,
            runtime_lock_sha256=captured.runtime_lock_sha256,
            trusted_base_sha256=captured.trusted_base_sha256,
            code_records=tuple(sorted(records, key=lambda row: row.code_id)),
            root_bindings=captured.root_bindings,
            python_version=version,
            cache_tag=sys.implementation.cache_tag,
            compiler_platform=sys.platform + "/" + platform.machine(),
            compiler_soabi=sysconfig.get_config_var("SOABI"),
        )
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        SyntaxError,
        UnicodeError,
        RecursionError,
        OverflowError,
    ):
        raise ValueError("gateway_expected_code_input") from None
