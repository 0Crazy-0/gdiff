from __future__ import annotations

import argparse
import io
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from gdiff import __version__, cli, ui
from gdiff.commands import generate, message, project, rule
from gdiff.errors import GdiffError

STDOUT_FD = 7
DEVNULL_FD = 42


# main: argv


def test_main_uses_the_given_argv_instead_of_sys_argv(main_env: _MainEnv) -> None:
    main_env.sys.argv = ["gdiff", "--from-sys-argv"]

    cli.main(["-p"])

    assert main_env.dispatched == [["-p"]]


def test_main_reads_sys_argv_without_the_program_name(main_env: _MainEnv) -> None:
    main_env.sys.argv = ["gdiff", "-p", "-d"]

    cli.main()

    assert main_env.dispatched == [["-p", "-d"]]


def test_main_hands_a_list_to_dispatch(main_env: _MainEnv) -> None:
    cli.main(("-p",))

    assert main_env.dispatched == [["-p"]]


# main: success


def test_main_returns_the_code_of_the_command(main_env: _MainEnv) -> None:
    main_env.code = 5

    assert cli.main([]) == 5


def test_main_configures_the_streams_once(main_env: _MainEnv) -> None:
    cli.main([])

    assert main_env.configured == 1


def test_main_flushes_stdout_after_the_command(main_env: _MainEnv) -> None:
    cli.main([])

    assert main_env.stdout.flushed == 1


# main: errors


def test_main_reports_a_gdiff_error(main_env: _MainEnv) -> None:
    main_env.failure = GdiffError("boom", hint="  try --help", label="Oops:")

    cli.main([])

    assert main_env.errors == [("Oops:", "boom", "  try --help")]


def test_main_returns_the_exit_code_of_a_gdiff_error(main_env: _MainEnv) -> None:
    main_env.failure = GdiffError("boom", exit_code=3)

    assert cli.main([]) == 3


def test_main_returns_130_on_ctrl_c(main_env: _MainEnv) -> None:
    main_env.failure = KeyboardInterrupt()

    assert cli.main([]) == 130
    assert main_env.errors == []


# main: broken pipe


def test_main_returns_1_on_a_broken_pipe(main_env: _MainEnv) -> None:
    main_env.failure = BrokenPipeError()

    assert cli.main([]) == 1


def test_main_opens_devnull_for_writing_on_a_broken_pipe(main_env: _MainEnv) -> None:
    main_env.failure = BrokenPipeError()

    cli.main([])

    assert main_env.fake_os.opened == [(_FakeOS.devnull, _FakeOS.O_WRONLY)]


def test_main_points_stdout_at_devnull_on_a_broken_pipe(main_env: _MainEnv) -> None:
    main_env.failure = BrokenPipeError()

    cli.main([])

    assert main_env.fake_os.duplicated == [(DEVNULL_FD, STDOUT_FD)]


def test_main_catches_a_broken_pipe_raised_by_the_final_flush(
    main_env: _MainEnv,
) -> None:
    main_env.stdout.flush_error = BrokenPipeError()

    assert cli.main([]) == 1
    assert main_env.fake_os.duplicated == [(DEVNULL_FD, STDOUT_FD)]


# _Parser


def test_parser_error_raises_a_gdiff_error_with_the_message() -> None:
    parser = cli._Parser()

    with pytest.raises(GdiffError) as excinfo:
        parser.error("bad flag")

    assert str(excinfo.value) == "bad flag"


def test_parser_error_hints_at_help() -> None:
    parser = cli._Parser()

    with pytest.raises(GdiffError) as excinfo:
        parser.error("bad flag")

    assert excinfo.value.hint == "  Run 'gdiff --help' for usage."


def test_print_help_writes_the_help_text_to_the_given_file(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = _parser_with_help("custom help")
    out = io.StringIO()

    parser.print_help(out)

    assert out.getvalue() == "custom help\n"
    assert capsys.readouterr().out == ""


def test_print_help_defaults_to_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    parser = _parser_with_help("custom help")

    parser.print_help()

    assert capsys.readouterr().out == "custom help\n"


# _build_main_help


def test_main_help_text() -> None:
    assert cli._build_main_help().splitlines() == [
        "DESCRIPTION",
        "  Copy your git diff plus a commit-message rule to the clipboard.",
        "",
        "USAGE",
        "  gdiff [flags]",
        "  gdiff <command> [args]",
        "",
        "COMMANDS",
        f"  message   {message.SUMMARY}",
        f"  project   {project.SUMMARY}",
        f"  rule      {rule.SUMMARY}",
        "",
        "FLAGS",
        "  -c, --commit [REF]    Diff of a commit: position, hash or ref (default: 1 = latest)",
        "  -w, --with-message    With -c, copy the message before the diff, without the rule",
        "  -i, --info            With -w or 'message', add the hash, author and date",
        "  -r, --rule <file>     Use a custom rule file (.txt)",
        "  -p, --print           Print the output instead of copying to clipboard",
        "  -d, --diff-only       Copy only the diff, without the rule",
        "",
        "GLOBAL FLAGS",
        "  -h, --help            Show help information",
        "  -v, --version         Show version information",
    ]


# _build_parser: global flags


@pytest.mark.parametrize("flag", ["-v", "--version"])
def test_version_flag_prints_the_version(flag: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        _parse(flag)

    assert excinfo.value.code == 0
    assert capsys.readouterr().out == f"gdiff v{__version__}\n"


@pytest.mark.parametrize("flag", ["-h", "--help"])
def test_help_flag_prints_gdiffs_own_help(flag: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        _parse(flag)

    assert excinfo.value.code == 0
    assert capsys.readouterr().out == f"{cli._build_main_help()}\n"


def test_main_parser_rejects_abbreviated_flags() -> None:
    with pytest.raises(GdiffError) as excinfo:
        _parse("--pri")

    assert str(excinfo.value) == "unrecognized arguments: --pri"


def test_generate_flags_are_available_on_the_main_parser() -> None:
    assert _parse("-d").diff_only is True


# _build_parser: commands


def test_command_is_none_without_a_subcommand() -> None:
    assert _parse().command is None


@pytest.mark.parametrize("name", ["message", "rule"])
def test_command_holds_the_subcommand_name(name: str) -> None:
    assert _parse(name).command == name


def test_message_arguments_are_registered_on_its_subparser() -> None:
    args = _parse("message", "-i", "abc123")

    assert args.command == "message"
    assert args.info is True
    assert args.ref == "abc123"


def test_rule_arguments_are_registered_on_its_subparser() -> None:
    assert _parse("rule", "path").action == "path"


def test_subparsers_reject_abbreviated_flags() -> None:
    with pytest.raises(GdiffError) as excinfo:
        _parse("message", "--in")

    assert str(excinfo.value) == "unrecognized arguments: --in"


@pytest.mark.parametrize(
    ("name", "build_help"), [("message", message.build_help), ("rule", rule.build_help)]
)
def test_subcommand_help_is_the_help_of_its_module(
    name: str, build_help: Callable[[], str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        _parse(name, "-h")

    assert capsys.readouterr().out == f"{build_help()}\n"


# _dispatch: which command runs


def test_dispatch_without_arguments_runs_generate(dispatch_env: _DispatchEnv) -> None:
    code = cli._dispatch([])

    assert code == 10
    assert [name for name, _ in dispatch_env.ran] == ["generate"]


def test_dispatch_runs_generate_with_the_parsed_flags(
    dispatch_env: _DispatchEnv,
) -> None:
    code = cli._dispatch(["-p"])

    assert code == 10
    assert [name for name, _ in dispatch_env.ran] == ["generate"]
    assert dispatch_env.ran[0][1].print_only is True


def test_dispatch_runs_message_with_the_parsed_arguments(
    dispatch_env: _DispatchEnv,
) -> None:
    code = cli._dispatch(["message", "abc123"])

    assert code == 20
    assert [name for name, _ in dispatch_env.ran] == ["message"]
    assert dispatch_env.ran[0][1].ref == "abc123"


def test_dispatch_runs_rule_with_the_parsed_arguments(
    dispatch_env: _DispatchEnv,
) -> None:
    code = cli._dispatch(["rule", "path"])

    assert code == 30
    assert [name for name, _ in dispatch_env.ran] == ["rule"]
    assert dispatch_env.ran[0][1].action == "path"


# _dispatch: unknown command


def test_unknown_command_names_the_command() -> None:
    assert str(_dispatch_error(["bogus", "extra"])) == "'bogus'"


def test_unknown_command_has_its_own_label() -> None:
    assert _dispatch_error(["bogus"]).label == "Unknown command:"


def test_unknown_command_hints_at_help() -> None:
    err = _dispatch_error(["bogus"])

    assert err.hint == "  Run 'gdiff --help' for a list of valid commands."


def test_unknown_command_runs_nothing(dispatch_env: _DispatchEnv) -> None:
    _dispatch_error(["bogus"])

    assert dispatch_env.ran == []


# _dispatch: flags that do not mix with a command


def test_command_cannot_be_combined_with_a_generate_flag(
    dispatch_env: _DispatchEnv,
) -> None:
    err = _dispatch_error(["-p", "message"])

    assert str(err) == "'message' cannot be combined with -p."
    assert dispatch_env.ran == []


def test_conflicting_flags_are_listed_separated_by_commas() -> None:
    err = _dispatch_error(["-p", "-d", "rule", "path"])

    assert str(err) == "'rule' cannot be combined with -p, -d."


def test_conflict_error_hints_at_help() -> None:
    err = _dispatch_error(["-p", "message"])

    assert err.hint == "  Run 'gdiff --help' for usage."


# _configure_streams


def test_configure_streams_forces_utf8_on_stdout_and_stderr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stdout, stderr = _ReconfigurableStream(), _ReconfigurableStream()
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", stderr)

    cli._configure_streams()

    assert stdout.calls == [{"encoding": "utf-8", "errors": "replace"}]
    assert stderr.calls == [{"encoding": "utf-8", "errors": "replace"}]


def test_configure_streams_skips_streams_that_cannot_be_reconfigured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # sys.stdout always has reconfigure() in real runs; a wrapper installed by
    # another tool may not, and that must not break gdiff.
    stderr = _ReconfigurableStream()
    monkeypatch.setattr(sys, "stdout", _PlainStream())
    monkeypatch.setattr(sys, "stderr", stderr)

    cli._configure_streams()

    assert stderr.calls == [{"encoding": "utf-8", "errors": "replace"}]


class _FakeOS:
    """Just the os functions main() uses on a broken pipe, with recognisable values."""

    devnull = "<devnull>"
    O_WRONLY = 1234

    def __init__(self) -> None:
        self.opened: list[tuple[str, int]] = []
        self.duplicated: list[tuple[int, int]] = []

    def open(self, path: str, flags: int) -> int:
        self.opened.append((path, flags))
        return DEVNULL_FD

    def dup2(self, fd: int, fd2: int) -> int:
        self.duplicated.append((fd, fd2))
        return fd2


class _FakeStdout:
    def __init__(self) -> None:
        self.flushed = 0
        self.flush_error: BaseException | None = None

    def flush(self) -> None:
        self.flushed += 1
        if self.flush_error is not None:
            raise self.flush_error

    def fileno(self) -> int:
        return STDOUT_FD


class _FakeSys:
    """The sys attributes main() touches. Patching `cli.sys` rather than `sys.stdout`
    because pytest puts its own capture back on sys.stdout before each test body."""

    def __init__(self, stdout: _FakeStdout) -> None:
        self.argv = ["gdiff"]
        self.stdout = stdout


class _MainEnv:
    """What main() handed to its collaborators and what they should do."""

    def __init__(self) -> None:
        self.code = 0
        self.failure: BaseException | None = None
        self.dispatched: list[list[str]] = []
        self.errors: list[tuple[str, str, str | None]] = []
        self.configured = 0
        self.stdout = _FakeStdout()
        self.sys = _FakeSys(self.stdout)
        self.fake_os = _FakeOS()


class _DispatchEnv:
    """Which command ran, with which arguments."""

    def __init__(self) -> None:
        self.ran: list[tuple[str, argparse.Namespace]] = []

    def runner(self, name: str, code: int) -> Callable[[argparse.Namespace], int]:
        def run(args: argparse.Namespace) -> int:
            self.ran.append((name, args))
            return code

        return run


class _ReconfigurableStream:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def reconfigure(self, **kwargs: object) -> None:
        self.calls.append(kwargs)


class _PlainStream:
    pass


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # Plain help text, no user rule dir in `rule --help`, and no pytest args in sys.argv
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(sys, "argv", ["gdiff"])


@pytest.fixture
def main_env(monkeypatch: pytest.MonkeyPatch) -> _MainEnv:
    fake = _MainEnv()

    def dispatch(argv: list[str]) -> int:
        fake.dispatched.append(argv)
        if fake.failure is not None:
            raise fake.failure
        return fake.code

    def configure_streams() -> None:
        fake.configured += 1

    def error(label: str, message: str, hint: str | None = None) -> None:
        fake.errors.append((label, message, hint))

    monkeypatch.setattr(cli, "_dispatch", dispatch)
    monkeypatch.setattr(cli, "_configure_streams", configure_streams)
    monkeypatch.setattr(cli, "os", fake.fake_os)
    monkeypatch.setattr(ui, "error", error)
    monkeypatch.setattr(cli, "sys", fake.sys)
    return fake


@pytest.fixture
def dispatch_env(monkeypatch: pytest.MonkeyPatch) -> _DispatchEnv:
    fake = _DispatchEnv()
    monkeypatch.setattr(generate, "run", fake.runner("generate", 10))
    monkeypatch.setattr(message, "run", fake.runner("message", 20))
    monkeypatch.setattr(rule, "run", fake.runner("rule", 30))
    return fake


def _parser_with_help(text: str) -> cli._Parser:
    parser = cli._Parser()
    parser.help_text = text
    return parser


def _parse(*argv: str) -> argparse.Namespace:
    return cli._build_parser().parse_args(list(argv))


def _dispatch_error(argv: list[str]) -> GdiffError:
    with pytest.raises(GdiffError) as excinfo:
        cli._dispatch(argv)
    return excinfo.value
