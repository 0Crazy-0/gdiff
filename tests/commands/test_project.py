from __future__ import annotations

import argparse
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from gdiff import git, rules, ui
from gdiff.commands import project
from gdiff.errors import GdiffError

VALID_ACTIONS = "create, list, path, reset or remove"
PROJECT_NAME = "my-project"


# add_arguments


def test_action_and_name_are_optional() -> None:
    args = _parse()

    assert args.action is None
    assert args.name is None


def test_action_and_name_accept_values() -> None:
    args = _parse("remove", PROJECT_NAME)

    assert args.action == "remove"
    assert args.name == PROJECT_NAME


# build_help


def test_build_help_is_the_exact_text(tmp_path: Path) -> None:
    config = tmp_path / "config"
    projects = config / "projects"

    assert project.build_help() == (
        "DESCRIPTION\n"
        "  Manage per-project rule files.\n"
        "\n"
        "USAGE\n"
        "  gdiff project <create|list|path|reset>\n"
        "  gdiff project remove <name>\n"
        "\n"
        "PROJECT ACTIONS\n"
        f"  create          Create a rule for the current project in {projects}\n"
        "  list            List all projects with a custom rule\n"
        "  path            Show the current project's rule file path\n"
        "  reset           Overwrite the current project's rule with the built-in default\n"
        "  remove <name>   Delete a project's rule directory\n"
        "\n"
        "LOOKUP ORDER\n"
        "  1. gdiff -r <file>    (highest)\n"
        f"  2. {projects / '<project>' / 'rule.txt'}\n"
        f"  3. {config / 'rule.txt'}\n"
        "  4. built-in default rule\n"
        "\n"
        "GLOBAL FLAGS\n"
        "  -h, --help      Show help information"
    )


# run_create


def test_create_leaves_an_existing_rule_untouched(
    env: _Env, capsys: pytest.CaptureFixture[str]
) -> None:
    env.existing_rule = Path("existing") / "rule.txt"

    project.run_create()

    assert env.ensure_repo_calls == 1
    assert capsys.readouterr().out == (
        f"A project rule for '{PROJECT_NAME}' already exists at "
        f"{env.existing_rule} (left untouched).\n"
    )
    assert env.writes == []


def test_create_writes_the_rule_without_overwriting(
    env: _Env, capsys: pytest.CaptureFixture[str]
) -> None:
    project.run_create()

    assert env.ensure_repo_calls == 1
    assert env.writes == [(PROJECT_NAME, False)]
    assert capsys.readouterr().out == (
        f"✓ Created project rule for '{PROJECT_NAME}' at {env.rule_path}\n"
    )


def test_create_leaves_a_rule_created_in_the_meantime_untouched(
    env: _Env, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def create_meanwhile(name: str, *, overwrite: bool) -> Path:
        env.writes.append((name, overwrite))
        env.existing_rule = env.rule_path
        raise FileExistsError()

    monkeypatch.setattr(rules, "write_project_rule", create_meanwhile)

    project.run_create()

    assert env.writes == [(PROJECT_NAME, False)]
    assert capsys.readouterr().out == (
        f"A project rule for '{PROJECT_NAME}' already exists at {env.rule_path} (left untouched).\n"
    )


def test_create_fails_when_destination_is_blocked(env: _Env) -> None:
    env.write_error = FileExistsError()

    with pytest.raises(GdiffError) as excinfo:
        project.run_create()

    assert env.writes == [(PROJECT_NAME, False)]
    assert str(excinfo.value) == (
        f"Cannot create project rule for '{PROJECT_NAME}': destination {env.rule_path} "
        "is blocked by an existing non-rule entry."
    )


# run_list


def test_list_reports_when_there_are_no_projects(
    env: _Env, capsys: pytest.CaptureFixture[str]
) -> None:
    env.projects = []

    project.run_list()

    assert capsys.readouterr().out == "No project rules found.\n"


def test_list_highlights_the_current_project(env: _Env, capsys: pytest.CaptureFixture[str]) -> None:
    env.projects = ["alpha", PROJECT_NAME, "zeta"]

    project.run_list()

    assert capsys.readouterr().out == f"  alpha\n* {PROJECT_NAME}\n  zeta\n"


@pytest.mark.parametrize("current", [None, "other-project"])
def test_list_prints_plain_names_when_current_project_is_not_listed(
    env: _Env, capsys: pytest.CaptureFixture[str], current: str | None
) -> None:
    env.projects = ["alpha", "zeta"]
    env.current = current

    project.run_list()

    assert capsys.readouterr().out == "alpha\nzeta\n"


def test_list_disambiguates_duplicate_display_names_with_full_ids(
    env: _Env, capsys: pytest.CaptureFixture[str]
) -> None:
    env.projects = ["alpha-11111111", "alpha-22222222", "beta-33333333"]
    env.current = "alpha-11111111"

    project.run_list()

    assert capsys.readouterr().out == "* alpha-11111111\n  alpha-22222222\n  beta\n"


def test_list_uses_full_id_when_display_name_matches_another_project_id(
    env: _Env, capsys: pytest.CaptureFixture[str]
) -> None:
    env.projects = ["alpha-11111111", "alpha-11111111-22222222"]
    env.current = None

    project.run_list()

    assert capsys.readouterr().out == "alpha\nalpha-11111111-22222222\n"


def test_list_uses_full_id_when_display_name_matches_an_existing_project_dir(
    env: _Env, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    env.projects = ["alpha-11111111-22222222"]
    env.current = None
    monkeypatch.setattr(
        rules,
        "existing_project_dir",
        lambda name: Path("projects") / name if name == "alpha-11111111" else None,
    )

    project.run_list()

    assert capsys.readouterr().out == "alpha-11111111-22222222\n"


# run_path


def test_path_prints_the_project_rule_path(env: _Env, capsys: pytest.CaptureFixture[str]) -> None:
    env.existing_rule = Path("projects") / PROJECT_NAME / "rule.txt"

    project.run_path()

    assert env.ensure_repo_calls == 1
    assert capsys.readouterr().out == f"{env.existing_rule}\n"


def test_path_fails_when_the_project_rule_is_missing(env: _Env) -> None:
    with pytest.raises(GdiffError) as excinfo:
        project.run_path()

    assert str(excinfo.value) == f"No project rule found for '{PROJECT_NAME}'."
    assert excinfo.value.hint == "Run 'gdiff project create' to create one."


# run_reset


def test_reset_fails_when_the_project_rule_is_missing(env: _Env) -> None:
    with pytest.raises(GdiffError) as excinfo:
        project.run_reset()

    assert str(excinfo.value) == f"No project rule found for '{PROJECT_NAME}'."
    assert excinfo.value.hint == "Run 'gdiff project create' to create one."
    assert env.confirms == []
    assert env.writes == []


def test_reset_asks_before_replacing_an_existing_rule(env: _Env) -> None:
    env.existing_rule = Path("projects") / PROJECT_NAME / "rule.txt"

    project.run_reset()

    assert env.confirms == [
        f"A project rule for '{PROJECT_NAME}' exists at {env.existing_rule}. Overwrite?"
    ]


def test_reset_overwrites_an_existing_rule_when_confirmed(
    env: _Env, capsys: pytest.CaptureFixture[str]
) -> None:
    env.existing_rule = Path("projects") / PROJECT_NAME / "rule.txt"
    env.answer = True

    project.run_reset()

    assert env.resets == [(PROJECT_NAME, env.expected_rule)]
    assert capsys.readouterr().out == (
        f"✓ Reset the rule for '{PROJECT_NAME}' to the built-in default at {env.rule_path}\n"
    )


def test_reset_is_cancelled_when_declined(env: _Env, capsys: pytest.CaptureFixture[str]) -> None:
    env.existing_rule = Path("projects") / PROJECT_NAME / "rule.txt"
    env.answer = False

    project.run_reset()

    assert env.resets == []
    assert capsys.readouterr().out == "Operation cancelled.\n"


# run_remove


def test_remove_fails_when_the_project_is_missing(env: _Env) -> None:
    with pytest.raises(GdiffError) as excinfo:
        project.run_remove("missing")

    assert str(excinfo.value) == "Project 'missing' not found."
    assert excinfo.value.hint == "Run 'gdiff project list' to see existing projects."
    assert env.confirms == []
    assert env.removed == []


def test_remove_fails_when_multiple_projects_match(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rules, "find_projects", lambda name: ["alpha-11111111", "alpha-22222222"])

    with pytest.raises(GdiffError) as excinfo:
        project.run_remove("alpha")

    assert str(excinfo.value) == "Multiple projects match 'alpha': alpha-11111111, alpha-22222222."
    assert excinfo.value.hint == "Specify the full project name with its hash."
    assert env.confirms == []
    assert env.removed == []


def test_remove_fails_when_the_project_disappears_before_opening(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rules, "find_projects", lambda name: [PROJECT_NAME])
    env.existing_dir = None

    with pytest.raises(GdiffError) as excinfo:
        project.run_remove(PROJECT_NAME)

    assert str(excinfo.value) == f"Project '{PROJECT_NAME}' not found."
    assert excinfo.value.hint == "Run 'gdiff project list' to see existing projects."
    assert env.confirms == []
    assert env.removed == []


def test_remove_asks_and_deletes_when_confirmed(
    env: _Env, capsys: pytest.CaptureFixture[str]
) -> None:
    env.existing_dir = Path("projects") / PROJECT_NAME
    env.answer = True

    project.run_remove(PROJECT_NAME)

    assert env.confirms == [f"Remove project '{PROJECT_NAME}' ({env.existing_dir})?"]
    assert env.removed == [(PROJECT_NAME, env.expected_dir)]
    assert capsys.readouterr().out == f"✓ Removed project '{PROJECT_NAME}'\n"


def test_remove_is_cancelled_when_declined(env: _Env, capsys: pytest.CaptureFixture[str]) -> None:
    env.existing_dir = Path("projects") / PROJECT_NAME
    env.answer = False

    project.run_remove(PROJECT_NAME)

    assert env.removed == []
    assert capsys.readouterr().out == "Operation cancelled.\n"


# run


@pytest.mark.parametrize("action", ["create", "list", "path", "reset"])
def test_run_calls_the_handler_of_the_action(actions: list[str], action: str) -> None:
    code = project.run(_args(action=action))

    assert code == 0
    assert actions == [action]


def test_run_calls_remove_with_the_project_name(
    monkeypatch: pytest.MonkeyPatch, actions: list[str]
) -> None:
    removed: list[str] = []
    monkeypatch.setattr(project, "run_remove", removed.append)

    code = project.run(_args(action="remove", name=PROJECT_NAME))

    assert code == 0
    assert removed == [PROJECT_NAME]
    assert actions == []


@pytest.mark.parametrize("name", [None, ""])
def test_run_remove_without_a_name_raises(name: str | None) -> None:
    args = _args(action="remove", name=name)

    with pytest.raises(GdiffError) as excinfo:
        project.run(args)

    assert str(excinfo.value) == "Action 'remove' requires a project name."
    assert excinfo.value.hint == "Usage: gdiff project remove <name>"


def test_run_without_an_action_raises(actions: list[str]) -> None:
    args = _args(action=None)

    with pytest.raises(GdiffError) as excinfo:
        project.run(args)

    assert str(excinfo.value) == f"Command 'project' requires an action: {VALID_ACTIONS}."
    assert actions == []


@pytest.mark.parametrize("action", ["bogus", "CREATE", ""])
def test_run_with_an_unknown_action_raises(actions: list[str], action: str) -> None:
    args = _args(action=action)

    with pytest.raises(GdiffError) as excinfo:
        project.run(args)

    assert (
        str(excinfo.value) == f"Unknown project action: '{action}'. Valid actions: {VALID_ACTIONS}."
    )
    assert actions == []


@pytest.mark.parametrize("action", ["create", "list", "path", "reset"])
def test_run_rejects_a_name_for_actions_that_do_not_take_one(
    actions: list[str], action: str
) -> None:
    args = _args(action=action, name=PROJECT_NAME)

    with pytest.raises(GdiffError) as excinfo:
        project.run(args)

    assert str(excinfo.value) == f"Action '{action}' does not accept a project name."
    assert actions == []


# _require_project_name


@pytest.mark.parametrize("name", [None, ""])
def test_require_project_name_fails_when_git_returns_no_name(env: _Env, name: str | None) -> None:
    env.current = name

    with pytest.raises(GdiffError) as excinfo:
        project._require_project_name()

    assert env.ensure_repo_calls == 1
    assert str(excinfo.value) == "Could not determine the repository project name."


def test_remove_refuses_to_delete_a_replacement_created_during_prompt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = tmp_path / "config"
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(config))
    default_rule = tmp_path / "default.txt"
    default_rule.write_text("default rule\n", encoding="utf-8")
    monkeypatch.setattr(rules, "default_rule_path", lambda: default_rule)

    rules.write_project_rule(PROJECT_NAME, overwrite=False)
    rule_path = rules.project_rule_path(PROJECT_NAME)
    rule_path.write_text("original rule\n", encoding="utf-8")

    def confirm_after_replace(message: str) -> bool:
        rules.remove_project(PROJECT_NAME)
        rules.write_project_rule(PROJECT_NAME, overwrite=False)
        rule_path.write_text("replacement custom rule\n", encoding="utf-8")
        return True

    monkeypatch.setattr(ui, "confirm", confirm_after_replace)

    with pytest.raises(GdiffError) as excinfo:
        project.run_remove(PROJECT_NAME)

    assert str(excinfo.value) == f"Project '{PROJECT_NAME}' changed while waiting for confirmation."
    assert rule_path.read_text(encoding="utf-8") == "replacement custom rule\n"
    assert rules.resolve_rule(project=PROJECT_NAME) == rule_path


def test_reset_refuses_to_recreate_a_project_removed_during_prompt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = tmp_path / "config"
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(config))
    default_rule = tmp_path / "default.txt"
    default_rule.write_text("default rule\n", encoding="utf-8")
    monkeypatch.setattr(rules, "default_rule_path", lambda: default_rule)
    monkeypatch.setattr(git, "ensure_repo", lambda: None)
    monkeypatch.setattr(git, "project_name", lambda: PROJECT_NAME)

    rules.write_project_rule(PROJECT_NAME, overwrite=False)
    rule_path = rules.project_rule_path(PROJECT_NAME)

    def confirm_after_remove(message: str) -> bool:
        rules.remove_project(PROJECT_NAME)
        return True

    monkeypatch.setattr(ui, "confirm", confirm_after_remove)

    with pytest.raises(GdiffError) as excinfo:
        project.run_reset()

    assert str(excinfo.value) == f"Project rule for '{PROJECT_NAME}' no longer exists."
    assert not rule_path.exists()
    assert not rule_path.parent.exists()


def test_reset_refuses_to_overwrite_a_replacement_created_during_prompt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = tmp_path / "config"
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(config))
    default_rule = tmp_path / "default.txt"
    default_rule.write_text("default rule\n", encoding="utf-8")
    monkeypatch.setattr(rules, "default_rule_path", lambda: default_rule)
    monkeypatch.setattr(git, "ensure_repo", lambda: None)
    monkeypatch.setattr(git, "project_name", lambda: PROJECT_NAME)

    rules.write_project_rule(PROJECT_NAME, overwrite=False)
    rule_path = rules.project_rule_path(PROJECT_NAME)
    rule_path.write_text("original rule\n", encoding="utf-8")

    def confirm_after_replace(message: str) -> bool:
        rules.remove_project(PROJECT_NAME)
        rules.write_project_rule(PROJECT_NAME, overwrite=False)
        rule_path.write_text("replacement custom rule\n", encoding="utf-8")
        return True

    monkeypatch.setattr(ui, "confirm", confirm_after_replace)

    with pytest.raises(GdiffError) as excinfo:
        project.run_reset()

    assert (
        str(excinfo.value)
        == f"Project rule for '{PROJECT_NAME}' changed while waiting for confirmation."
    )
    assert rule_path.read_text(encoding="utf-8") == "replacement custom rule\n"


class _Env:
    """What the fake git, rules and prompt saw and what they should answer."""

    def __init__(self) -> None:
        self.ensure_repo_calls = 0
        self.current: str | None = PROJECT_NAME
        self.projects: list[str] = []
        self.existing_dir: Path | None = None
        self.existing_rule: Path | None = None
        self.rule_path = Path("config") / "projects" / PROJECT_NAME / "rule.txt"
        self.write_error: Exception | None = None
        self.writes: list[tuple[str, bool]] = []
        self.resets: list[tuple[str, rules.ProjectTarget]] = []
        self.removed: list[tuple[str, rules.ProjectTarget | None]] = []
        self.expected_dir: rules.ProjectTarget | None = None
        self.expected_rule: rules.ProjectTarget | None = None
        self.answer = True
        self.confirms: list[str] = []


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # Plain help text and a known config dir in `build_help`
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "config"))


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> _Env:
    fake = _Env()

    def ensure_repo() -> None:
        fake.ensure_repo_calls += 1

    def write_project_rule(name: str, *, overwrite: bool) -> Path:
        fake.writes.append((name, overwrite))
        if fake.write_error is not None:
            raise fake.write_error
        return fake.rule_path

    def existing_project_dir(name: str) -> Path | None:
        return fake.existing_dir if name == PROJECT_NAME else None

    def existing_project_rule(name: str) -> Path | None:
        return fake.existing_rule if name == PROJECT_NAME else None

    @contextmanager
    def open_project_dir(name: str) -> Iterator[rules.ProjectTarget | None]:
        if name != PROJECT_NAME or fake.existing_dir is None:
            yield None
            return
        fake.expected_dir = rules.ProjectTarget(name=name, path=fake.existing_dir, dev=1, ino=2)
        yield fake.expected_dir

    @contextmanager
    def open_project_rule(name: str) -> Iterator[rules.ProjectTarget | None]:
        if name != PROJECT_NAME or fake.existing_rule is None:
            yield None
            return
        fake.expected_rule = rules.ProjectTarget(
            name=name,
            path=fake.existing_rule,
            dev=1,
            ino=3,
            dir_dev=1,
            dir_ino=2,
        )
        yield fake.expected_rule

    def reset_project_rule(name: str, *, expected: rules.ProjectTarget) -> Path:
        fake.resets.append((name, expected))
        return fake.rule_path

    def project_rule_path(name: str) -> Path:
        assert name == PROJECT_NAME
        return fake.rule_path

    def remove_project(name: str, *, expected: rules.ProjectTarget | None = None) -> Path:
        fake.removed.append((name, expected))
        return fake.existing_dir or Path("projects") / name

    def confirm(message: str) -> bool:
        fake.confirms.append(message)
        return fake.answer

    def find_projects(name: str) -> list[str]:
        return [name] if name == PROJECT_NAME and fake.existing_dir is not None else []

    monkeypatch.setattr(git, "ensure_repo", ensure_repo)
    monkeypatch.setattr(git, "project_name", lambda: fake.current)
    monkeypatch.setattr(rules, "list_projects", lambda: fake.projects)
    monkeypatch.setattr(rules, "find_projects", find_projects)
    monkeypatch.setattr(rules, "existing_project_dir", existing_project_dir)
    monkeypatch.setattr(rules, "existing_project_rule", existing_project_rule)
    monkeypatch.setattr(rules, "open_project_dir", open_project_dir)
    monkeypatch.setattr(rules, "open_project_rule", open_project_rule)
    monkeypatch.setattr(rules, "project_rule_path", project_rule_path)
    monkeypatch.setattr(rules, "write_project_rule", write_project_rule)
    monkeypatch.setattr(rules, "reset_project_rule", reset_project_rule)
    monkeypatch.setattr(rules, "remove_project", remove_project)
    monkeypatch.setattr(ui, "confirm", confirm)
    return fake


@pytest.fixture
def actions(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replaces every handler with one that only records its name."""
    called: list[str] = []

    def recorder(name: str) -> Callable[[], None]:
        return lambda: called.append(name)

    for name in list(project._ACTIONS):
        monkeypatch.setitem(project._ACTIONS, name, recorder(name))
    return called


def _parse(*argv: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    project.add_arguments(parser)
    return parser.parse_args(list(argv))


def _args(**overrides: object) -> argparse.Namespace:
    values: dict[str, object] = {"action": None, "name": None}
    values.update(overrides)
    return argparse.Namespace(**values)
