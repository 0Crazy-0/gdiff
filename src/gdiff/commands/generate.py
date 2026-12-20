"""The default command: diff (+ rule) to the clipboard or to stdout."""

import argparse
import sys
from pathlib import Path

from gdiff import clipboard, git, rules, ui
from gdiff.errors import GdiffError

FLAGS = {
    "commit": "-c",
    "rule": "-r",
    "print_only": "-p",
    "diff_only": "-d",
    "with_message": "-w",
    "with_info": "-i",
}


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "-c",
        "--commit",
        dest="commit",  # pragma: no mutate
        action="store",  # pragma: no mutate
        nargs="?",
        const="1",
        default=None,  # pragma: no mutate
    )
    parser.add_argument(
        "-p",
        "--print",
        dest="print_only",
        action="store_true",
        default=False,  # pragma: no mutate
    )

    group = parser.add_mutually_exclusive_group(required=False)  # pragma: no mutate
    group.add_argument(
        "-r",
        "--rule",
        dest="rule",  # pragma: no mutate
        action="store",  # takes exactly one value: the rule file # pragma: no mutate
        type=Path,
        nargs=None,  # pragma: no mutate
        default=None,  # pragma: no mutate
    )
    group.add_argument(
        "-d",
        "--diff-only",
        dest="diff_only",  # pragma: no mutate
        action="store_true",
        default=False,  # pragma: no mutate
    )
    group.add_argument(
        "-w",
        "--with-message",
        dest="with_message",  # pragma: no mutate
        action="store_true",
        default=False,  # pragma: no mutate
    )

    # Not `info`: the `message` subcommand already uses that name, and its default would
    # overwrite this one in the shared namespace
    parser.add_argument(
        "-i",
        "--info",
        dest="with_info",  # pragma: no mutate
        action="store_true",
        default=False,  # pragma: no mutate
    )


def passed_flags(args: argparse.Namespace, parser: argparse.ArgumentParser) -> list[str]:
    """Flags of the default command that the user actually typed."""
    return [flag for dest, flag in FLAGS.items() if getattr(args, dest) != parser.get_default(dest)]


def run(args: argparse.Namespace) -> int:
    _check_flag_dependencies(args)

    # Same order as the bash version: rule problems are reported before git ones
    rule_text = ""
    using_default = False  # pragma: no mutate
    project_used: str | None = None  # pragma: no mutate

    if not (args.diff_only or args.with_message):
        rule_text, using_default, project_used = _load_rule(args.rule)

    git.ensure_repo()
    commit_message: str | None = None
    if args.commit is None:
        if not git.has_staged():
            raise GdiffError("Use 'git add' to stage your changes first.", label="Nothing staged.")
        diff = git.staged_diff()
    else:
        commit_hash = git.resolve_commit(args.commit)
        diff = git.commit_diff(commit_hash)
        if args.with_message:
            commit_message = git.commit_message(commit_hash, args.with_info)

    if commit_message is None:
        payload = f"{diff}\n\n{rule_text}"
    else:
        # Message first, then the diff, in the same order as `git show`
        payload = f"{commit_message}\n{diff}"

    if args.print_only:
        # Keep the diff's existing CRLF/LF endings instead of translating them on Windows
        reconfigure = getattr(sys.stdout, "reconfigure", None)
        if reconfigure:
            reconfigure(newline="")
        sys.stdout.write(payload)
        return 0

    clipboard.copy(payload)
    ui.success(_success_message(args.diff_only, using_default, project_used, args.with_message))
    return 0


def _check_flag_dependencies(args: argparse.Namespace) -> None:
    if args.with_message and args.commit is None:
        raise GdiffError("'-w' requires '-c'.", hint="Usage: gdiff -c [REF] -w [-i]")
    if args.with_info and not args.with_message:
        raise GdiffError("'-i' requires '-w'.", hint="Usage: gdiff -c [REF] -w -i")


def _load_rule(custom: Path | None) -> tuple[str, bool, str | None]:
    using_default = False  # pragma: no mutate
    project_used: str | None = None

    if custom is not None:
        rule_path = rules.resolve_rule(custom)
    else:
        project = git.project_name()
        rule_path = rules.resolve_rule(project=project)
        if project is not None and rule_path == rules.project_rule_path(project):
            project_used = project
        else:
            using_default = rule_path == rules.default_rule_path()

    rules.check_rule(rule_path, is_project=project_used is not None)
    return rules.read_rule(rule_path), using_default, project_used


def _success_message(
    diff_only: bool,
    using_default: bool,
    project_used: str | None = None,
    with_message: bool = False,
) -> str:
    if diff_only:
        return "Diff copied to clipboard"
    if with_message:
        return "Diff with commit message copied to clipboard"
    if project_used is not None:
        try:
            label = rules.project_label(project_used)
        except GdiffError:
            label = project_used
        return f"Diff with rule '{ui.safe_text(label)}' copied to clipboard"
    if using_default:
        return "Diff with default rule copied to clipboard"
    return "Diff with rule copied to clipboard"
