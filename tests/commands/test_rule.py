from __future__ import annotations

import argparse
from collections.abc import Callable
from pathlib import Path

import pytest

from gdiff import rules, ui
from gdiff.commands import rule
from gdiff.errors import GdiffError

VALID_ACTIONS = "path, init or reset"
BUILT_IN_HINT = (
    "Using the built-in default rule. Run 'gdiff rule init' to create an editable copy.\n"
)


# add_arguments


def test_action_is_optional() -> None:
    assert _parse().action is None


def test_action_accepts_a_value() -> None:
    assert _parse("init").action == "init"


# build_help


def test_build_help_is_the_exact_text(tmp_path: Path) -> None:
    config = tmp_path / "config"
    projects = config / "projects"

    assert rule.build_help() == (
        "DESCRIPTION\n"
        "  Show which global rule file is used and manage it.\n"
        "\n"
        "USAGE\n"
        "  gdiff rule <path|init|reset>\n"
        "\n"
        "RULE ACTIONS\n"
        "  path     Show the active global rule file (use 'gdiff project path' for a project rule)\n"
        f"  init     Create an editable copy of the default rule in {config}\n"
        "  reset    Overwrite your rule with the default one\n"
        "\n"
        "LOOKUP ORDER\n"
        "  1. gdiff -r <file>    (highest)\n"
        f"  2. {projects / '<project>' / rules.RULE_FILENAME}\n"
        f"  3. {config / 'rule.txt'}\n"
        "  4. built-in default rule\n"
        "\n"
        "GLOBAL FLAGS\n"
        "  -h, --help    Show help information"
    )


# run_path


def test_path_prints_the_rule_in_use(env: _Env, capsys: pytest.CaptureFixture[str]) -> None:
    env.resolved = Path("user") / "rule.txt"

    rule.run_path()

    assert capsys.readouterr().out == f"{env.resolved}\n"


def test_path_of_a_user_rule_has_no_hint(env: _Env, capsys: pytest.CaptureFixture[str]) -> None:
    env.resolved = Path("user") / "rule.txt"

    rule.run_path()

    assert capsys.readouterr().err == ""


def test_path_of_the_built_in_rule_hints_at_init_on_stderr(
    env: _Env, capsys: pytest.CaptureFixture[str]
) -> None:
    env.resolved = env.default_path

    rule.run_path()

    captured = capsys.readouterr()
    assert captured.out == f"{env.default_path}\n"
    assert captured.err == BUILT_IN_HINT


# run_init


def test_init_leaves_an_existing_rule_untouched(
    env: _Env, capsys: pytest.CaptureFixture[str]
) -> None:
    env.existing = Path("existing") / "rule.txt"

    rule.run_init()

    assert capsys.readouterr().out == (
        f"A rule file already exists at {env.existing} (left untouched).\n"
    )
    assert env.overwrites == []


def test_init_creates_the_rule_without_overwriting(
    env: _Env, capsys: pytest.CaptureFixture[str]
) -> None:
    rule.run_init()

    assert env.overwrites == [False]
    assert capsys.readouterr().out == f"✓ Created an editable rule at {env.user_path}\n"


def test_init_leaves_a_rule_created_in_the_meantime_untouched(
    env: _Env, capsys: pytest.CaptureFixture[str]
) -> None:
    env.write_error = FileExistsError()

    rule.run_init()

    assert env.overwrites == [False]
    assert capsys.readouterr().out == (
        f"A rule file already exists at {env.user_path} (left untouched).\n"
    )


# run_reset


def test_reset_overwrites_without_asking_when_there_is_no_rule(
    env: _Env, capsys: pytest.CaptureFixture[str]
) -> None:
    rule.run_reset()

    assert env.confirms == []
    assert env.overwrites == [True]
    assert capsys.readouterr().out == (
        f"✓ Reset the rule to the built-in default at {env.user_path}\n"
    )


def test_reset_asks_before_replacing_an_existing_rule(env: _Env) -> None:
    env.existing = Path("existing") / "rule.txt"

    rule.run_reset()

    assert env.confirms == [f"A rule file already exists at {env.existing}. Overwrite?"]


def test_reset_overwrites_an_existing_rule_when_confirmed(
    env: _Env, capsys: pytest.CaptureFixture[str]
) -> None:
    env.existing = Path("existing") / "rule.txt"
    env.answer = True

    rule.run_reset()

    assert env.overwrites == [True]
    assert capsys.readouterr().out == (
        f"✓ Reset the rule to the built-in default at {env.user_path}\n"
    )


def test_reset_is_cancelled_when_declined(env: _Env, capsys: pytest.CaptureFixture[str]) -> None:
    env.existing = Path("existing") / "rule.txt"
    env.answer = False

    rule.run_reset()

    assert env.overwrites == []
    assert capsys.readouterr().out == "Operation cancelled.\n"


# run


@pytest.mark.parametrize("action", ["path", "init", "reset"])
def test_run_calls_the_handler_of_the_action(actions: list[str], action: str) -> None:
    code = rule.run(_args(action=action))

    assert code == 0
    assert actions == [action]


def test_run_without_an_action_raises(actions: list[str]) -> None:
    args = _args(action=None)

    with pytest.raises(GdiffError) as excinfo:
        rule.run(args)

    assert str(excinfo.value) == f"Command 'rule' requires an action: {VALID_ACTIONS}."
    assert actions == []


@pytest.mark.parametrize("action", ["bogus", "PATH", ""])
def test_run_with_an_unknown_action_raises(actions: list[str], action: str) -> None:
    args = _args(action=action)

    with pytest.raises(GdiffError) as excinfo:
        rule.run(args)

    assert str(excinfo.value) == f"Unknown rule action: '{action}'. Valid actions: {VALID_ACTIONS}."
    assert actions == []


class _Env:
    """What the fake rules and prompt saw and what they should answer."""

    def __init__(self) -> None:
        self.default_path = Path("built-in") / "rule.txt"
        self.resolved = self.default_path
        self.existing: Path | None = None
        self.user_path = Path("config") / "rule.txt"
        self.write_error: Exception | None = None
        self.overwrites: list[bool] = []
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

    def write_user_rule(*, overwrite: bool = True) -> Path:
        fake.overwrites.append(overwrite)
        if fake.write_error is not None:
            raise fake.write_error
        return fake.user_path

    def confirm(message: str) -> bool:
        fake.confirms.append(message)
        return fake.answer

    monkeypatch.setattr(rules, "resolve_rule", lambda custom=None: fake.resolved)
    monkeypatch.setattr(rules, "default_rule_path", lambda: fake.default_path)
    monkeypatch.setattr(rules, "existing_user_rule", lambda: fake.existing)
    monkeypatch.setattr(rules, "user_rule_path", lambda: fake.user_path)
    monkeypatch.setattr(rules, "write_user_rule", write_user_rule)
    monkeypatch.setattr(ui, "confirm", confirm)
    return fake


@pytest.fixture
def actions(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replaces every handler with one that only records its name."""
    called: list[str] = []

    def recorder(name: str) -> Callable[[], None]:
        return lambda: called.append(name)

    for name in list(rule._ACTIONS):
        monkeypatch.setitem(rule._ACTIONS, name, recorder(name))
    return called


def _parse(*argv: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    rule.add_arguments(parser)
    return parser.parse_args(list(argv))


def _args(**overrides: object) -> argparse.Namespace:
    values: dict[str, object] = {"action": None}
    values.update(overrides)
    return argparse.Namespace(**values)
