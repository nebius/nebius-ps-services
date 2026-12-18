# Agent Nebius Auth Diagnose

## Using this skill

In the project where the agent cannot read Nebius resources, run
`$agent-nebius-auth-diagnose`. Give it the failed operation and expected project. Use
its profile and access findings to decide which credential or permission needs repair.

For an isolated task, start the diagnostic in the same agent session that saw
the failure. Include the operation and project identifier. Keep credential
values out of the request. See the [diagnostic procedure](SKILL.md).
