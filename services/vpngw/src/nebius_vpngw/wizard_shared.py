"""Shared offline wizard input, validation feedback and navigation controls."""

from __future__ import annotations

import typing as t

import typer
from rich.console import Console

CONTROL_HELP = "Enter ? for help, b to restart the previous section, or q to quit."


class WizardCancelled(Exception):
    """The user deliberately cancelled without publishing a file."""


class WizardInterrupted(Exception):
    """Input ended unexpectedly; the caller must preserve the destination."""


class WizardValidationError(Exception):
    """The completed candidate did not satisfy the existing configuration schema."""


class Back(Exception):
    pass


class Prompter:
    def __init__(self, console: Console) -> None:
        self.console = console

    def ask(
        self,
        label: str,
        *,
        default: str | None = None,
        help_text: str,
        allow_empty: bool = False,
        validator: t.Callable[[str], str] | None = None,
        hide_input: bool = False,
    ) -> str:
        self.console.print(f"[dim]{help_text}[/dim]")
        while True:
            try:
                value = typer.prompt(
                    label,
                    default=default,
                    show_default=default is not None and not hide_input,
                    hide_input=hide_input,
                )
            except (typer.Abort, EOFError, KeyboardInterrupt) as error:
                raise WizardInterrupted from error
            normalized = str(value).strip()
            token = normalized.casefold()
            if token == "?":
                self.console.print(f"[cyan]{help_text}[/cyan]")
                continue
            if token in {"b", "back", ":back"}:
                raise Back
            if token in {"q", "quit", ":quit"}:
                raise WizardCancelled
            if not normalized and not allow_empty:
                self.console.print("[red]A value is required.[/red]")
                continue
            if validator is None:
                return normalized
            try:
                return validator(normalized)
            except ValueError as error:
                self.console.print(f"[red]{error}[/red]")

    def ask_bool(self, label: str, *, default: bool, help_text: str) -> bool:
        default_text = "yes" if default else "no"
        while True:
            value = self.ask(
                f"{label} [yes/no]",
                default=default_text,
                help_text=help_text,
            ).casefold()
            if value in {"y", "yes"}:
                return True
            if value in {"n", "no"}:
                return False
            self.console.print("[red]Enter yes or no.[/red]")

    def ask_choice(
        self,
        label: str,
        choices: t.Sequence[str],
        *,
        default: str,
        help_text: str,
    ) -> str:
        allowed = {choice.casefold(): choice for choice in choices}
        choice_text = "/".join(choices)
        while True:
            value = self.ask(
                f"{label} [{choice_text}]",
                default=default,
                help_text=help_text,
            ).casefold()
            if value in allowed:
                return allowed[value]
            self.console.print(f"[red]Choose one of: {', '.join(choices)}.[/red]")

    def ask_int(
        self,
        label: str,
        *,
        default: int,
        minimum: int,
        maximum: int,
        help_text: str,
    ) -> int:
        def validate(value: str) -> str:
            try:
                parsed = int(value)
            except ValueError as error:
                raise ValueError("Enter a whole number.") from error
            if not minimum <= parsed <= maximum:
                raise ValueError(f"Enter a value from {minimum} through {maximum}.")
            return str(parsed)

        return int(
            self.ask(
                label,
                default=str(default),
                help_text=help_text,
                validator=validate,
            )
        )
