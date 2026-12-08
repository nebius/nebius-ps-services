"""Detection of competing local Terraform and deploy processes."""

from __future__ import annotations

import re

_LOCAL_TERRAFORM_PROCESS_PATTERN = re.compile(
    r"\b(terraform (apply|plan|destroy|import|refresh|force-unlock)"
    r"|nebius-cxcli (deploy|destroy|terraform apply|terraform plan|terraform destroy|terraform unlock))\b"
)


def _local_terraform_processes_from_ps(ps_output: str, *, current_pid: int) -> tuple[str, ...]:
    """Select competing Terraform/deploy commands from ``ps -axo pid=,ppid=,command=``.

    The current process and its ancestors are excluded: a wrapper shell, task
    runner or CI step that launched this command carries the same command text
    in its arguments but is waiting on this process, not writing state.
    """
    rows: list[tuple[int, int, str]] = []
    for raw_line in ps_output.splitlines():
        fields = raw_line.split(None, 2)
        if len(fields) < 3:
            continue
        try:
            pid, parent_pid = int(fields[0]), int(fields[1])
        except ValueError:
            continue
        command = fields[2].strip()
        if command:
            rows.append((pid, parent_pid, command))
    parent_by_pid = {pid: parent_pid for pid, parent_pid, _command in rows}
    own_chain = {current_pid}
    cursor = parent_by_pid.get(current_pid)
    while cursor is not None and cursor > 0 and cursor not in own_chain:
        own_chain.add(cursor)
        cursor = parent_by_pid.get(cursor)
    return tuple(
        command
        for pid, _parent_pid, command in rows
        if pid not in own_chain and _LOCAL_TERRAFORM_PROCESS_PATTERN.search(command)
    )
