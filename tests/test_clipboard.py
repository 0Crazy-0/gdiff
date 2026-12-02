from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from gdiff import clipboard
from gdiff.errors import GdiffError

# What detect() answers when the machine has only that tool (and every display variable)
DETECTED = {
    "wl-copy": (["wl-copy"], "utf-8"),
    "xclip": (["xclip", "-selection", "clipboard"], "utf-8"),
    "xsel": (["xsel", "--clipboard", "--input"], "utf-8"),
    "pbcopy": (["env", "LC_ALL=en_US.UTF-8", "pbcopy"], "utf-8"),
    "clip.exe": (["clip.exe"], "utf-16le"),
}
ENVIRON = {"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}

TEXT = "ñandú ✓\r\nline 2\n"


# detect


@pytest.mark.parametrize("tool", DETECTED)
def test_detect_returns_the_command_and_encoding_of_the_installed_tool(
    machine: _Machine, tool: str
) -> None:
    machine.installed = {tool}
    machine.environ.update(ENVIRON)

    assert clipboard.detect() == DETECTED[tool]


def test_detect_finds_nothing_on_a_machine_without_clipboard_tools(
    machine: _Machine,
) -> None:
    machine.environ.update(ENVIRON)

    assert clipboard.detect() is None


@pytest.mark.parametrize("tool", list(DETECTED))
def test_detect_prefers_the_earlier_tool(machine: _Machine, tool: str) -> None:
    order = list(DETECTED)
    machine.installed = set(order[order.index(tool) :])
    machine.environ.update(ENVIRON)

    assert clipboard.detect() == DETECTED[tool]


@pytest.mark.parametrize(
    ("tool", "variable"),
    [("wl-copy", "WAYLAND_DISPLAY"), ("xclip", "DISPLAY"), ("xsel", "DISPLAY")],
)
def test_detect_skips_a_tool_when_its_display_variable_is_not_set(
    machine: _Machine, tool: str, variable: str
) -> None:
    machine.installed = {tool}
    machine.environ.update({key: value for key, value in ENVIRON.items() if key != variable})

    assert clipboard.detect() is None


@pytest.mark.parametrize("variable", ["WAYLAND_DISPLAY", "DISPLAY"])
def test_detect_skips_a_display_variable_when_no_tool_is_installed(
    machine: _Machine, variable: str
) -> None:
    machine.environ[variable] = ENVIRON[variable]

    assert clipboard.detect() is None


@pytest.mark.parametrize("tool", ["pbcopy", "clip.exe"])
def test_detect_needs_no_display_variable_for_pbcopy_and_clip_exe(
    machine: _Machine, tool: str
) -> None:
    machine.installed = {tool}

    assert clipboard.detect() == DETECTED[tool]


# copy


def test_copy_runs_the_detected_command(
    fake_detect: _FakeDetect, fake_subprocess: _FakeSubprocess
) -> None:
    fake_detect.tool = (["fake-copy", "--flag"], "utf-8")

    clipboard.copy(TEXT)

    assert fake_subprocess.commands == [["fake-copy", "--flag"]]


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16le"])
def test_copy_sends_the_text_encoded_as_the_tool_expects(
    fake_detect: _FakeDetect, fake_subprocess: _FakeSubprocess, encoding: str
) -> None:
    fake_detect.tool = (["fake-copy"], encoding)

    clipboard.copy(TEXT)

    assert fake_subprocess.kwargs[0]["input"] == TEXT.encode(encoding)


def test_copy_does_not_capture_stdout_and_does_not_raise_on_failure(
    fake_detect: _FakeDetect, fake_subprocess: _FakeSubprocess
) -> None:
    clipboard.copy(TEXT)

    assert fake_subprocess.kwargs == [
        {"input": TEXT.encode("utf-8"), "stdout": subprocess.DEVNULL, "check": False}
    ]


def test_copy_returns_nothing_when_the_tool_succeeds(
    fake_detect: _FakeDetect, fake_subprocess: _FakeSubprocess
) -> None:
    assert clipboard.copy(TEXT) is None


@pytest.mark.parametrize("code", [1, 2, 127])
def test_copy_fails_when_the_tool_exits_with_an_error(
    fake_detect: _FakeDetect, fake_subprocess: _FakeSubprocess, code: int
) -> None:
    fake_subprocess.result = SimpleNamespace(returncode=code)

    with pytest.raises(GdiffError) as excinfo:
        clipboard.copy(TEXT)

    assert str(excinfo.value) == "Failed to copy to clipboard."
    assert excinfo.value.hint is None


@pytest.mark.parametrize("error", [OSError("boom"), FileNotFoundError("clip.exe")])
def test_copy_reports_a_tool_that_cannot_be_started(
    fake_detect: _FakeDetect, fake_subprocess: _FakeSubprocess, error: OSError
) -> None:
    fake_subprocess.error = error

    with pytest.raises(GdiffError) as excinfo:
        clipboard.copy(TEXT)

    assert str(excinfo.value) == "Failed to copy to clipboard."
    assert excinfo.value.hint is None
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ is True


def test_copy_without_a_tool_explains_what_to_do_instead(
    fake_detect: _FakeDetect, fake_subprocess: _FakeSubprocess
) -> None:
    fake_detect.tool = None

    with pytest.raises(GdiffError) as excinfo:
        clipboard.copy(TEXT)

    assert str(excinfo.value) == (
        "No clipboard tool found (wl-copy, xclip, xsel, pbcopy, clip.exe)."
    )
    assert excinfo.value.hint == "Use --print to output to stdout instead."
    assert fake_subprocess.commands == []


class _Machine:
    """Which clipboard tools are installed and which environment variables are set."""

    def __init__(self) -> None:
        self.installed: set[str] = set()
        self.environ: dict[str, str] = {}

    def which(self, name: str) -> str | None:
        return f"/usr/bin/{name}" if name in self.installed else None


class _FakeDetect:
    """Stands in for clipboard.detect: answers with the tool it was given."""

    def __init__(self) -> None:
        self.tool: tuple[list[str], str] | None = (["fake-copy"], "utf-8")

    def __call__(self) -> tuple[list[str], str] | None:
        return self.tool


class _FakeSubprocess:
    """Stands in for subprocess.run inside gdiff.clipboard."""

    def __init__(self) -> None:
        self.commands: list[object] = []
        self.kwargs: list[dict[str, object]] = []
        self.result = SimpleNamespace(returncode=0)
        self.error: Exception | None = None

    def __call__(self, command: object, **kwargs: object) -> SimpleNamespace:
        self.commands.append(command)
        self.kwargs.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.result


@pytest.fixture
def machine(monkeypatch: pytest.MonkeyPatch) -> _Machine:
    fake = _Machine()
    # A plain dict: lookups are case-sensitive on every platform, unlike os.environ on Windows
    monkeypatch.setattr(clipboard, "shutil", SimpleNamespace(which=fake.which))
    monkeypatch.setattr(clipboard, "os", SimpleNamespace(environ=fake.environ))
    return fake


@pytest.fixture
def fake_detect(monkeypatch: pytest.MonkeyPatch) -> _FakeDetect:
    fake = _FakeDetect()
    monkeypatch.setattr(clipboard, "detect", fake)
    return fake


@pytest.fixture
def fake_subprocess(monkeypatch: pytest.MonkeyPatch) -> _FakeSubprocess:
    fake = _FakeSubprocess()
    monkeypatch.setattr(clipboard.subprocess, "run", fake)
    return fake
