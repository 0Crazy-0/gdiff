from __future__ import annotations

import argparse
import sys

import pytest

from gdiff import git
from gdiff.commands import message
from gdiff.errors import GdiffError

COMMIT_HASH = "a" * 40
MESSAGE = "feat: add thing\n\nA body line.\n"


# add_arguments


def test_ref_defaults_to_latest() -> None:
    assert _parse().ref == "1"


def test_ref_accepts_a_value() -> None:
    assert _parse("abc1234").ref == "abc1234"


def test_info_is_off_by_default() -> None:
    assert _parse().info is False


@pytest.mark.parametrize("flag", ["-i", "--info"])
def test_info_is_a_switch(flag: str) -> None:
    args = _parse(flag)

    assert args.info is True
    assert args.ref == "1"


def test_ref_and_info_can_be_combined() -> None:
    args = _parse("HEAD~2", "-i")

    assert args.ref == "HEAD~2"
    assert args.info is True


# build_help


def test_build_help_is_the_exact_text(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NO_COLOR", "1")

    assert message.build_help() == (
        "DESCRIPTION\n"
        "  Print a commit message to the terminal, exactly as written.\n"
        "\n"
        "USAGE\n"
        "  gdiff message [REF] [-i]\n"
        "\n"
        "ARGUMENTS\n"
        "  REF           Commit position, hash or ref (default: 1 = latest)\n"
        "\n"
        "FLAGS\n"
        "  -i, --info    Prepend a header with the commit hash, short hash, author and date\n"
        "\n"
        "GLOBAL FLAGS\n"
        "  -h, --help    Show help information"
    )


# run


def test_prints_the_commit_message_untouched(env: _Env, capsys: pytest.CaptureFixture[str]) -> None:
    code = message.run(_args(ref="3"))

    assert code == 0
    assert capsys.readouterr().out == MESSAGE
    assert env.resolved == ["3"]
    assert env.messages == [(COMMIT_HASH, False)]


def test_info_is_forwarded_to_commit_message(env: _Env) -> None:
    message.run(_args(info=True))

    assert env.messages == [(COMMIT_HASH, True)]


def test_keeps_line_endings_untranslated(env: _Env, monkeypatch: pytest.MonkeyPatch) -> None:
    stdout = _FakeStdout()
    monkeypatch.setattr(sys, "stdout", stdout)

    message.run(_args())

    assert stdout.reconfigure_calls == [{"newline": ""}]


def test_works_when_stdout_cannot_be_reconfigured(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    # sys.stdout always has reconfigure() in real runs; a stream without it
    # (e.g. a wrapper installed by another tool) exercises the fallback branch in isolation.
    stdout = _PlainStdout()
    monkeypatch.setattr(sys, "stdout", stdout)

    code = message.run(_args())

    assert code == 0
    assert stdout.written == MESSAGE


def test_outside_a_repo_nothing_else_runs(env: _Env, monkeypatch: pytest.MonkeyPatch) -> None:
    stdout = _FakeStdout()
    monkeypatch.setattr(sys, "stdout", stdout)
    env.in_repo = False
    args = _args()

    with pytest.raises(GdiffError) as excinfo:
        message.run(args)

    assert str(excinfo.value) == "Not inside a git repository."
    assert env.resolved == []
    assert env.messages == []
    assert stdout.written == ""


class _Env:
    """What the fake git saw and what it should answer."""

    def __init__(self) -> None:
        self.in_repo = True
        self.resolved: list[str] = []
        self.messages: list[tuple[str, bool]] = []


class _PlainStdout:
    def __init__(self) -> None:
        self.written: str = ""

    def write(self, text: str) -> int:
        self.written += text
        return len(text)


class _FakeStdout(_PlainStdout):
    def __init__(self) -> None:
        super().__init__()
        self.reconfigure_calls: list[dict[str, object]] = []

    def reconfigure(self, **kwargs: object) -> None:
        self.reconfigure_calls.append(kwargs)


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> _Env:
    fake = _Env()

    def ensure_repo() -> None:
        if not fake.in_repo:
            raise GdiffError("Not inside a git repository.")

    def resolve_commit(target: str) -> str:
        fake.resolved.append(target)
        return COMMIT_HASH

    def commit_message(commit_hash: str, with_info: bool = False) -> str:
        fake.messages.append((commit_hash, with_info))
        return MESSAGE

    monkeypatch.setattr(git, "ensure_repo", ensure_repo)
    monkeypatch.setattr(git, "resolve_commit", resolve_commit)
    monkeypatch.setattr(git, "commit_message", commit_message)
    return fake


def _parse(*argv: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    message.add_arguments(parser)
    return parser.parse_args(list(argv))


def _args(**overrides: object) -> argparse.Namespace:
    values: dict[str, object] = {"ref": "1", "info": False}
    values.update(overrides)
    return argparse.Namespace(**values)
