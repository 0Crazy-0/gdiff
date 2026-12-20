"""gdiff project <create|list|path|reset|remove>: manage per-project rule files."""

import argparse
from collections import Counter
from collections.abc import Callable

from gdiff import git, rules, ui
from gdiff.errors import GdiffError

SUMMARY = "Manage per-project rule files"


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("action", nargs="?")
    parser.add_argument("name", nargs="?")


def build_help() -> str:
    projects = rules.projects_dir()
    return "\n".join(
        [
            ui.bold("DESCRIPTION"),
            "  Manage per-project rule files.",
            "",
            ui.bold("USAGE"),
            "  gdiff project <create|list|path|reset>",
            "  gdiff project remove <name>",
            "",
            ui.bold("PROJECT ACTIONS"),
            f"  create          Create a rule for the current project in {projects}",
            "  list            List all projects with a custom rule",
            "  path            Show the current project's rule file path",
            "  reset           Overwrite the current project's rule with the built-in default",
            "  remove <name>   Delete a project's rule directory",
            "",
            ui.bold("LOOKUP ORDER"),
            "  1. gdiff -r <file>    (highest)",
            f"  2. {projects / '<project>' / rules.RULE_FILENAME}",
            f"  3. {rules.user_rule_path()}",
            "  4. built-in default rule",
            "",
            ui.bold("GLOBAL FLAGS"),
            "  -h, --help      Show help information",
        ]
    )


def run_create() -> None:
    name = _require_project_name()
    safe_name = ui.safe_text(name)
    existing = rules.existing_project_rule(name)
    if existing:
        print(
            f"A project rule for '{safe_name}' already exists at "
            f"{ui.safe_text(existing)} (left untouched)."
        )
        return
    try:
        target = rules.write_project_rule(name, overwrite=False)
    except FileExistsError:
        existing = rules.existing_project_rule(name)
        if existing:
            print(
                f"A project rule for '{safe_name}' already exists at "
                f"{ui.safe_text(existing)} (left untouched)."
            )
            return
        raise GdiffError(
            f"Cannot create project rule for '{safe_name}': destination "
            f"{ui.safe_text(rules.project_rule_path(name))} "
            "is blocked by an existing non-rule entry."
        ) from None
    ui.success(f"Created project rule for '{safe_name}' at {ui.safe_text(target)}")


def run_list() -> None:
    projects = rules.list_projects()
    if not projects:
        print("No project rules found.")
        return
    counts = Counter(
        ui.safe_text(rules.project_display_name(project_id)) for project_id in projects
    )
    safe_project_ids = {ui.safe_text(project_id) for project_id in projects}
    current = git.project_name()
    highlight = current in projects
    for project_id in projects:
        display = rules.project_display_name(project_id)
        safe_display = ui.safe_text(display)
        collides = counts[safe_display] > 1 or (
            display != project_id
            and (
                safe_display in safe_project_ids or rules.existing_project_dir(display) is not None
            )
        )
        label = ui.safe_text(project_id) if collides else safe_display
        if highlight:
            marker = "* " if project_id == current else "  "
            print(f"{marker}{label}")
        else:
            print(label)


def run_path() -> None:
    name = _require_project_name()
    existing = rules.existing_project_rule(name)
    if existing is None:
        raise GdiffError(
            f"No project rule found for '{ui.safe_text(name)}'.",
            hint="Run 'gdiff project create' to create one.",
        )
    print(existing)


def run_reset() -> None:
    name = _require_project_name()
    safe_name = ui.safe_text(name)
    existing = rules.existing_project_rule(name)
    if existing is None:
        raise GdiffError(
            f"No project rule found for '{safe_name}'.",
            hint="Run 'gdiff project create' to create one.",
        )
    if not ui.confirm(
        f"A project rule for '{safe_name}' exists at {ui.safe_text(existing)}. Overwrite?"
    ):
        print("Operation cancelled.")
        return
    target = rules.write_project_rule(name, overwrite=True)
    ui.success(
        f"Reset the rule for '{safe_name}' to the built-in default at {ui.safe_text(target)}"
    )


def run_remove(name: str) -> None:
    matches = rules.find_projects(name)
    if not matches:
        raise GdiffError(
            f"Project '{ui.safe_text(name)}' not found.",
            hint="Run 'gdiff project list' to see existing projects.",
        )
    if len(matches) > 1:
        options = ", ".join(ui.safe_text(match) for match in matches)
        raise GdiffError(
            f"Multiple projects match '{ui.safe_text(name)}': {options}.",
            hint="Specify the full project name with its hash.",
        )
    target_name = matches[0]
    safe_target_name = ui.safe_text(target_name)
    target = rules.existing_project_dir(target_name)
    if target is None:
        raise GdiffError(
            f"Project '{safe_target_name}' not found.",
            hint="Run 'gdiff project list' to see existing projects.",
        )
    if not ui.confirm(f"Remove project '{safe_target_name}' ({ui.safe_text(target)})?"):
        print("Operation cancelled.")
        return
    rules.remove_project(target_name)
    ui.success(f"Removed project '{safe_target_name}'")


def run(args: argparse.Namespace) -> int:
    names = [*_ACTIONS, "remove"]
    valid = f"{', '.join(names[:-1])} or {names[-1]}"
    if args.action is None:
        raise GdiffError(f"Command 'project' requires an action: {valid}.")
    if args.action == "remove":
        if not args.name:
            raise GdiffError(
                "Action 'remove' requires a project name.",
                hint="Usage: gdiff project remove <name>",
            )
        run_remove(args.name)
        return 0
    handler = _ACTIONS.get(args.action)
    if handler is None:
        raise GdiffError(f"Unknown project action: '{args.action}'. Valid actions: {valid}.")
    if args.name is not None:
        raise GdiffError(f"Action '{args.action}' does not accept a project name.")
    handler()
    return 0


def _require_project_name() -> str:
    git.ensure_repo()
    name = git.project_name()
    if not name:
        raise GdiffError("Could not determine the repository project name.")
    return name


_ACTIONS: dict[str, Callable[[], None]] = {
    "create": run_create,
    "list": run_list,
    "path": run_path,
    "reset": run_reset,
}
