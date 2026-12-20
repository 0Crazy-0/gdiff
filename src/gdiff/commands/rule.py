"""gdiff rule <path|init|reset>: look at and manage the global rule file."""

import argparse
import sys
from collections.abc import Callable

from gdiff import rules, ui
from gdiff.errors import GdiffError

SUMMARY = "Show which global rule file is used and manage it"


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("action", nargs="?")


def build_help() -> str:
    config = rules.config_dir()
    projects = rules.projects_dir()
    return "\n".join(
        [
            ui.bold("DESCRIPTION"),
            "  Show which global rule file is used and manage it.",
            "",
            ui.bold("USAGE"),
            "  gdiff rule <path|init|reset>",
            "",
            ui.bold("RULE ACTIONS"),
            "  path     Show the active global rule file (use 'gdiff project path' for a project rule)",
            f"  init     Create an editable copy of the default rule in {config}",
            "  reset    Overwrite your rule with the default one",
            "",
            ui.bold("LOOKUP ORDER"),
            "  1. gdiff -r <file>    (highest)",
            f"  2. {projects / '<project>' / rules.RULE_FILENAME}",
            f"  3. {config / 'rule.txt'}",
            "  4. built-in default rule",
            "",
            ui.bold("GLOBAL FLAGS"),
            "  -h, --help    Show help information",
        ]
    )


def run_path() -> None:
    path = rules.resolve_rule()
    print(path)
    if path == rules.default_rule_path():
        print(
            "Using the built-in default rule. Run 'gdiff rule init' to create an editable copy.",
            file=sys.stderr,
        )


def run_init() -> None:
    existing = rules.existing_user_rule()
    if existing:
        print(f"A rule file already exists at {existing} (left untouched).")
        return
    try:
        target = rules.write_user_rule(overwrite=False)
    except FileExistsError:
        print(f"A rule file already exists at {rules.user_rule_path()} (left untouched).")
        return
    ui.success(f"Created an editable rule at {target}")


def run_reset() -> None:
    existing = rules.existing_user_rule()
    if existing and not ui.confirm(f"A rule file already exists at {existing}. Overwrite?"):
        print("Operation cancelled.")
        return
    target = rules.write_user_rule()
    ui.success(f"Reset the rule to the built-in default at {target}")


def run(args: argparse.Namespace) -> int:
    names = list(_ACTIONS)
    valid = f"{', '.join(names[:-1])} or {names[-1]}"
    if args.action is None:
        raise GdiffError(f"Command 'rule' requires an action: {valid}.")
    handler = _ACTIONS.get(args.action)
    if handler is None:
        raise GdiffError(f"Unknown rule action: '{args.action}'. Valid actions: {valid}.")
    handler()
    return 0


_ACTIONS: dict[str, Callable[[], None]] = {
    "path": run_path,
    "init": run_init,
    "reset": run_reset,
}
