from __future__ import annotations

import sys

import pytest

from gdiff import ui

RED = "\033[0;31m"
GREEN = "\033[0;32m"
BOLD = "\033[1m"
RESET = "\033[0m"


# red


def test_red_paints_the_text_on_a_terminal() -> None:
    assert ui.red("boom", _Stream(tty=True)) == f"{RED}boom{RESET}"


def test_red_leaves_the_text_alone_when_not_a_terminal() -> None:
    assert ui.red("boom", _Stream(tty=False)) == "boom"


def test_red_checks_the_given_stream_not_stderr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch, stderr_tty=False)

    assert ui.red("boom", _Stream(tty=True)) == f"{RED}boom{RESET}"


def test_red_ignores_stderr_when_the_given_stream_is_not_a_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch, stderr_tty=True)

    assert ui.red("boom", _Stream(tty=False)) == "boom"


def test_red_defaults_to_stderr(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, stdout_tty=False, stderr_tty=True)

    assert ui.red("boom") == f"{RED}boom{RESET}"


def test_red_default_does_not_look_at_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, stdout_tty=True, stderr_tty=False)

    assert ui.red("boom") == "boom"


# green and bold


@pytest.mark.parametrize(("paint", "code"), [(ui.green, GREEN), (ui.bold, BOLD)])
def test_paint_helpers_paint_the_text_on_a_terminal(paint, code: str) -> None:  # type: ignore[no-untyped-def]
    assert paint("ok", _Stream(tty=True)) == f"{code}ok{RESET}"


@pytest.mark.parametrize("paint", [ui.green, ui.bold])
def test_paint_helpers_leave_the_text_alone_when_not_a_terminal(paint) -> None:  # type: ignore[no-untyped-def]
    assert paint("ok", _Stream(tty=False)) == "ok"


@pytest.mark.parametrize(("paint", "code"), [(ui.green, GREEN), (ui.bold, BOLD)])
def test_paint_helpers_check_the_given_stream_not_stdout(
    paint,
    code: str,
    monkeypatch: pytest.MonkeyPatch,  # type: ignore[no-untyped-def]
) -> None:
    _install(monkeypatch, stdout_tty=False)

    assert paint("ok", _Stream(tty=True)) == f"{code}ok{RESET}"


@pytest.mark.parametrize("paint", [ui.green, ui.bold])
def test_paint_helpers_ignore_stdout_when_the_given_stream_is_not_a_terminal(
    paint,
    monkeypatch: pytest.MonkeyPatch,  # type: ignore[no-untyped-def]
) -> None:
    _install(monkeypatch, stdout_tty=True)

    assert paint("ok", _Stream(tty=False)) == "ok"


@pytest.mark.parametrize(("paint", "code"), [(ui.green, GREEN), (ui.bold, BOLD)])
def test_paint_helpers_default_to_stdout(
    paint,
    code: str,
    monkeypatch: pytest.MonkeyPatch,  # type: ignore[no-untyped-def]
) -> None:
    _install(monkeypatch, stdout_tty=True, stderr_tty=False)

    assert paint("ok") == f"{code}ok{RESET}"


@pytest.mark.parametrize("paint", [ui.green, ui.bold])
def test_paint_helpers_default_does_not_look_at_stderr(
    paint,
    monkeypatch: pytest.MonkeyPatch,  # type: ignore[no-untyped-def]
) -> None:
    _install(monkeypatch, stdout_tty=False, stderr_tty=True)

    assert paint("ok") == "ok"


# error


def test_error_prints_the_label_and_message_to_stderr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    io = _install(monkeypatch)

    ui.error("Error:", "boom")

    assert io.stderr.written == "Error: boom\n"
    assert io.stdout.written == ""


def test_error_prints_the_hint_on_its_own_line(monkeypatch: pytest.MonkeyPatch) -> None:
    io = _install(monkeypatch)

    ui.error("Error:", "boom", "  try --help")

    assert io.stderr.written == "Error: boom\n  try --help\n"
    assert io.stdout.written == ""


@pytest.mark.parametrize("hint", [None, ""])
def test_error_without_a_hint_prints_a_single_line(
    monkeypatch: pytest.MonkeyPatch, hint: str | None
) -> None:
    io = _install(monkeypatch)

    ui.error("Error:", "boom", hint)

    assert io.stderr.written == "Error: boom\n"


def test_error_paints_only_the_label(monkeypatch: pytest.MonkeyPatch) -> None:
    io = _install(monkeypatch, stderr_tty=True)

    ui.error("Error:", "boom", "  try --help")

    assert io.stderr.written == f"{RED}Error:{RESET} boom\n  try --help\n"


# success


def test_success_prints_a_check_mark_and_the_message_to_stdout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    io = _install(monkeypatch)

    ui.success("done")

    assert io.stdout.written == "✓ done\n"
    assert io.stderr.written == ""


def test_success_paints_only_the_check_mark_green(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    io = _install(monkeypatch, stdout_tty=True)

    ui.success("done")

    assert io.stdout.written == f"{GREEN}✓{RESET} done\n"


# confirm


def test_confirm_asks_the_question_on_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    io = _install(monkeypatch, answer="y\n")

    ui.confirm("Overwrite?")

    assert io.stdout.written == "Warning: Overwrite? (y/N): "
    assert io.stderr.written == ""


def test_confirm_paints_the_warning_by_the_stdout_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    io = _install(monkeypatch, stdout_tty=True, stderr_tty=False, answer="y\n")

    ui.confirm("Overwrite?")

    assert io.stdout.written == f"{RED}Warning:{RESET} Overwrite? (y/N): "


def test_confirm_does_not_paint_the_warning_by_the_stderr_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    io = _install(monkeypatch, stdout_tty=False, stderr_tty=True, answer="y\n")

    ui.confirm("Overwrite?")

    assert io.stdout.written == "Warning: Overwrite? (y/N): "


def test_confirm_flushes_the_question_before_reading_the_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    io = _install(monkeypatch, answer="y\n")

    ui.confirm("Overwrite?")

    assert io.stdin.flushes_before_reading == 1


@pytest.mark.parametrize(
    "answer",
    ["y\n", "yes\n", "Y\n", "YES\n", "Yes\n", "  y  \n", "\tyes\n", "y", "yes"],
)
def test_confirm_accepts_y_and_yes_in_any_case(
    monkeypatch: pytest.MonkeyPatch, answer: str
) -> None:
    _install(monkeypatch, answer=answer)

    assert ui.confirm("Overwrite?") is True


@pytest.mark.parametrize(
    "answer",
    [
        "n\n",
        "no\n",
        "\n",
        "",  # EOF
        "   \n",
        "yy\n",
        "ye\n",
        "yes please\n",
        "1\n",
    ],
)
def test_confirm_treats_anything_else_as_no(monkeypatch: pytest.MonkeyPatch, answer: str) -> None:
    _install(monkeypatch, answer=answer)

    assert ui.confirm("Overwrite?") is False


# safe_text


def test_safe_text_preserves_printable_text() -> None:
    assert ui.safe_text("my-project café 123") == "my-project café 123"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("bad\x1b[31mname", "bad\\x1b[31mname"),
        ("line1\r\nline2", "line1\\r\\nline2"),
        ("tab\there", "tab\\there"),
        ("bell\x07", "bell\\x07"),
    ],
)
def test_safe_text_escapes_control_characters(raw: str, expected: str) -> None:
    assert ui.safe_text(raw) == expected


def test_safe_text_accepts_non_string_values() -> None:
    assert ui.safe_text(42) == "42"


# _paint


def test_paint_wraps_the_text_in_the_code_and_a_reset() -> None:
    assert ui._paint("<code>", "text", _Stream(tty=True)) == f"<code>text{RESET}"


def test_paint_leaves_the_text_alone_when_not_a_terminal() -> None:
    assert ui._paint("<code>", "text", _Stream(tty=False)) == "text"


def test_paint_leaves_the_text_alone_when_no_color_is_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NO_COLOR", "1")

    assert ui._paint("<code>", "text", _Stream(tty=True)) == "text"


def test_paint_leaves_the_text_alone_when_no_color_is_set_and_not_a_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NO_COLOR", "1")

    assert ui._paint("<code>", "text", _Stream(tty=False)) == "text"


def test_paint_ignores_an_empty_no_color(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NO_COLOR", "")

    assert ui._paint("<code>", "text", _Stream(tty=True)) == f"<code>text{RESET}"


class _Stream:
    """A text stream that records what is written and says whether it is a terminal."""

    def __init__(self, tty: bool = False) -> None:
        self.tty = tty
        self.written = ""
        self.flushed = 0

    def isatty(self) -> bool:
        return self.tty

    def write(self, text: str) -> int:
        self.written += text
        return len(text)

    def flush(self) -> None:
        self.flushed += 1


class _Stdin:
    def __init__(self, answer: str, stdout: _Stream) -> None:
        self.answer = answer
        self.stdout = stdout
        self.flushes_before_reading = 0

    def readline(self) -> str:
        self.flushes_before_reading = self.stdout.flushed
        return self.answer


class _Io:
    """The three standard streams, replaced by fakes."""

    def __init__(self, stdout_tty: bool, stderr_tty: bool, answer: str) -> None:
        self.stdout = _Stream(stdout_tty)
        self.stderr = _Stream(stderr_tty)
        self.stdin = _Stdin(answer, self.stdout)


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    # Colour decisions must come from the fake streams, not from the machine running the tests
    monkeypatch.delenv("NO_COLOR", raising=False)


def _install(
    monkeypatch: pytest.MonkeyPatch,
    *,
    stdout_tty: bool = False,
    stderr_tty: bool = False,
    answer: str = "",
) -> _Io:
    io = _Io(stdout_tty, stderr_tty, answer)
    monkeypatch.setattr(sys, "stdout", io.stdout)
    monkeypatch.setattr(sys, "stderr", io.stderr)
    monkeypatch.setattr(sys, "stdin", io.stdin)
    return io
