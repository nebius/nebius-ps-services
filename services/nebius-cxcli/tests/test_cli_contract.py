from __future__ import annotations

import re
import shlex
from pathlib import Path

import click
import pytest
import typer.rich_utils
from click.testing import CliRunner as ClickRunner
from rich.console import Console
from rich.text import Text
from typer.main import get_command
from typer.testing import CliRunner

from nebius_cxcli import cli
from nebius_cxcli.cli_contract import cli_contract_snapshot, load_cli_contract


def _public_commands(command: click.Command, path: str = ""):
    if command.hidden:
        return
    yield path, command
    if isinstance(command, click.Group):
        for name, child in command.commands.items():
            yield from _public_commands(child, f"{path} {name}".strip())


def test_every_displayed_example_parses_without_running_product_callbacks(monkeypatch) -> None:
    root = get_command(cli.app)
    commands = list(_public_commands(root))
    for _path, command in commands:
        monkeypatch.setattr(command, "callback", lambda **_params: None)
        for parameter in command.params:
            monkeypatch.setattr(parameter, "callback", None)

    examples = 0
    for path, command in commands:
        sections = (command.help or "", command.epilog or "")
        for section in sections:
            prefix = "| nebius-cxcli "
            section = Text.from_markup(section).plain
            # Labels may share a paragraph with the next command (Grafana).
            for block in section.split(prefix)[1:]:
                example = block.split("\n\n", maxsplit=1)[0].strip()
                assert not example.endswith((";", ".")), (path, example)
                result = ClickRunner().invoke(root, shlex.split(example))
                assert result.exit_code == 0, (path, example, result.output)
                examples += 1
    assert examples > len(commands)


def test_every_public_leaf_has_parameter_descriptions_and_examples() -> None:
    for path, command in _public_commands(get_command(cli.app)):
        for parameter in command.params:
            assert parameter.help, (path, parameter.name)
        if not isinstance(command, click.Group):
            assert command.epilog and "| nebius-cxcli " in Text.from_markup(command.epilog).plain, (
                path
            )


def _contract_path() -> Path:
    return Path(__file__).parent / "fixtures" / "cli_contract.json"


def test_readme_index_lists_every_public_leaf_once() -> None:
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    index = readme.split("<!-- command-index:start -->", maxsplit=1)[1].split(
        "<!-- command-index:end -->", maxsplit=1
    )[0]
    documented = re.findall(r"^\| `([^`]+)` \|", index, re.MULTILINE)
    leaves = {
        path
        for path, command in _public_commands(get_command(cli.app))
        if not isinstance(command, click.Group)
    }
    assert set(documented) == leaves
    assert len(documented) == len(set(documented)), "Duplicate command-index entries"


def test_operator_guide_examples_parse_without_product_callbacks(monkeypatch) -> None:
    project = Path(__file__).resolve().parents[1]
    documents = [
        project / "README.md",
        *sorted(
            path
            for path in (project / "docs").glob("*.md")
            if path.name not in {"design.md", "requirements.md", "development.md"}
        ),
    ]
    root = get_command(cli.app)

    def disable_callbacks(command: click.Command) -> None:
        monkeypatch.setattr(command, "callback", lambda **_params: None)
        for parameter in command.params:
            monkeypatch.setattr(parameter, "callback", None)
        if isinstance(command, click.Group):
            for child in command.commands.values():
                disable_callbacks(child)

    disable_callbacks(root)
    examples = 0
    for path in documents:
        contents = path.read_text(encoding="utf-8")
        for block in re.findall(r"```(?:bash|sh|shell)\n(.*?)```", contents, re.DOTALL):
            for line in block.replace("\\\n", " ").splitlines():
                line = line.strip()
                if not line.startswith("nebius-cxcli "):
                    continue
                # Parse shell words only: never expand variables or run substitutions.
                # These examples use string/path placeholders, not typed enum defaults.
                argv = shlex.split(line, comments=True)[1:]
                if argv == ["--version"]:
                    # The separate version test retains and exercises its eager callback.
                    continue
                result = ClickRunner().invoke(root, argv)
                assert result.exit_code == 0, (path.name, line, result.output)
                examples += 1
    assert examples > 0


def test_complete_cli_tree_matches_canonical_contract() -> None:
    contract = load_cli_contract(_contract_path())

    assert cli_contract_snapshot(cli.app) == {
        "hidden_paths": contract["hidden_paths"],
        "public_paths": contract["public_paths"],
        "surface_sha256": contract["surface_sha256"],
    }
    assert contract["public_paths"][0] == ""
    assert contract["hidden_paths"] == ["mk8s-token"]
    assert len(contract["public_paths"]) == len(set(contract["public_paths"]))


def test_nat_gateway_is_the_only_public_gateway_command_group() -> None:
    root = get_command(cli.app)
    assert "nat" not in root.commands
    gateway = root.commands["nat-gateway"]
    assert not gateway.hidden
    assert isinstance(gateway, click.Group)
    assert set(gateway.commands) == {"status", "refresh-routes", "unlock", "reconcile"}
    assert all(not command.hidden for command in gateway.commands.values())

    result = CliRunner().invoke(cli.app, ["nat", "--help"])
    assert result.exit_code == 2
    assert "No such command 'nat'" in Text.from_ansi(result.output).plain


@pytest.mark.parametrize(
    ("path", "clauses"),
    [
        (
            "nat-gateway",
            (
                "enabled infra:nat-gateway components in CONFIG_YAML",
                "Recovery also handles retained state for disabled or removed components",
                "shared project lock",
                "component add infra:nat-gateway --config CONFIG_YAML",
                "validate, render, and deploy",
                "provision the gateway and apply routing changes",
            ),
        ),
        (
            "nat-gateway reconcile",
            ("without resource mutations",),
        ),
        (
            "grafana",
            (
                "focused setup using the shared Apps/component-add wizard",
                "saves settings, renders, and deploys the whole project",
                "including other pending changes",
                "--config CONFIG_YAML and --target CLUSTER_TARGET",
                "component add only saves configuration for later render/deploy",
            ),
        ),
        (
            "grafana install",
            (
                "Configure Grafana, then render and deploy the project",
                "shared Apps/component-add configuration wizard",
                "Both --config CONFIG_YAML and --target CLUSTER_TARGET are required",
                "component add only saves configuration for later render/deploy",
                "normal whole-project deploy can apply other pending project changes",
                "usual deployment approvals",
            ),
        ),
    ],
)
def test_gateway_and_grafana_help_explain_configuration_and_deployment(path, clauses) -> None:
    result = CliRunner().invoke(cli.app, [*path.split(), "--help"])
    assert result.exit_code == 0, result.output
    rendered = Text.from_ansi(result.output).plain
    rendered = " ".join(re.sub(r"[\u2500-\u257f]", " ", rendered).split())
    for clause in clauses:
        assert clause in rendered, (path, clause, rendered)


def test_every_public_help_surface_renders() -> None:
    contract = load_cli_contract(_contract_path())
    runner = CliRunner()

    for path in contract["public_paths"]:
        argv = [*path.split(), "--help"] if path else ["--help"]
        result = runner.invoke(cli.app, argv)
        assert result.exit_code == 0, f"{path or '<root>'}: {result.output}"
        if path.startswith("soperator "):
            rendered = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", result.output)
            rendered = " ".join(re.sub(r"[\u2500-\u257f]", " ", rendered).split())
            clauses = contract["soperator"]["commands"][path.removeprefix("soperator ")][
                "help_clauses"
            ]
            for clause in clauses:
                assert clause in rendered, (path, clause)


def test_tailscale_help_lists_the_complete_workflow_in_order() -> None:
    root = get_command(cli.app)
    tailscale = root.commands["tailscale"]
    assert list(tailscale.commands) == [
        "onboarding",
        "auth",
        "policy",
        "routes",
        "verify",
        "status",
        "doctor",
        "recover",
    ]
    epilog = Text.from_markup(tailscale.epilog or "").plain
    examples = [
        block.split("\n\n", maxsplit=1)[0].strip() for block in epilog.split("| nebius-cxcli ")[1:]
    ]
    leaf_paths = [
        path
        for path, command in _public_commands(tailscale)
        if path and not isinstance(command, click.Group)
    ]
    assert [
        example.removeprefix("tailscale ").split(" CONFIG_YAML", maxsplit=1)[0]
        for example in examples
        if example.startswith("tailscale ")
    ] == leaf_paths
    assert examples[:5] == [
        "create ./deployments",
        "create CONFIG_YAML --infra tailscale-gw",
        "validate CONFIG_YAML",
        "render CONFIG_YAML",
        "deploy CONFIG_YAML",
    ]
    activation = examples.index("tailscale onboarding configure CONFIG_YAML")
    assert examples.index("deploy CONFIG_YAML", activation) > activation
    assert examples.count("render CONFIG_YAML") == examples.count("deploy CONFIG_YAML") == 2
    for clause in (
        "Existing project only",
        "Change credentials only if needed",
        "Delegated policy only, review before applying",
        "If route approval is pending",
        "Recover only after previous writers stop",
        "CONFIG_YAML is the file printed by create",
        "POLICY_PLAN is a private file outside Git",
        "Each deploy applies all pending project changes",
    ):
        assert clause in epilog
    assert "--sha256 REVIEWED_DIGEST" in epilog
    assert "--client-secret-ref env:TAILSCALE_CLIENT_SECRET" in epilog
    assert "--lock-owner EXACT_OWNER --writer-stopped" in epilog
    assert "--failover" not in epilog
    result = CliRunner().invoke(cli.app, ["tailscale", "--help"])
    assert result.exit_code == 0, result.output
    assert result.output.index("Commands") < result.output.index("Examples:")


@pytest.mark.parametrize("width", [80, 160])
@pytest.mark.parametrize("no_color", [False, True])
@pytest.mark.parametrize(
    ("path", "command"),
    [
        (
            ["grafana", "show"],
            "nebius-cxcli grafana show --config ./config.yaml --target CLUSTER_TARGET",
        ),
        (["tailscale"], "nebius-cxcli tailscale status CONFIG_YAML"),
    ],
)
def test_help_command_background_at_supported_widths(monkeypatch, width, no_color, path, command):
    from io import StringIO

    stream = StringIO()
    console = Console(
        file=stream, force_terminal=True, no_color=no_color, color_system="truecolor", width=width
    )
    monkeypatch.setattr(typer.rich_utils, "_get_rich_console", lambda **kwargs: console)
    result = CliRunner().invoke(cli.app, [*path, "--help"])
    assert result.exit_code == 0, result.output
    text = Text.from_ansi(stream.getvalue())
    start = text.plain.index(command)
    for offset in range(start, start + len(command)):
        style = text.get_style_at_offset(console, offset)
        assert (style.bgcolor is not None) == (not no_color)
    assert text.get_style_at_offset(console, start - 2).bgcolor is None


def test_hidden_commands_do_not_render_in_root_help() -> None:
    contract = load_cli_contract(_contract_path())
    result = CliRunner().invoke(cli.app, ["--help"])

    assert result.exit_code == 0, result.output
    for path in contract["hidden_paths"]:
        assert path.split()[0] not in result.output


def test_root_version_callback_is_publicly_reachable() -> None:
    result = CliRunner().invoke(cli.app, ["--version"])

    assert result.exit_code == 0, result.output
    assert result.output.startswith("nebius-cxcli ")


def test_day_two_help_examples_use_public_component_selectors_and_output_paths() -> None:
    root = get_command(cli.app)
    ssh_epilog = root.commands["ssh-jumphost"].epilog or ""
    wireguard_epilog = root.commands["wireguard"].epilog or ""

    assert "ssh-jumphost@bastion" in ssh_epilog
    assert "wireguard-gw@vpn" in wireguard_epilog
    assert "wireguard-clients/" in wireguard_epilog
    assert "infra:vm-jumphost" not in ssh_epilog
    assert "infra:vm-vpn-gateway" not in wireguard_epilog
    assert "generated/.../wireguard/" not in wireguard_epilog
