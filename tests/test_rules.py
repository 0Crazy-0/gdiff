from __future__ import annotations

import os
from pathlib import Path

import pytest

from gdiff import rules
from gdiff.errors import GdiffError

RULE_TEXT = "Write a short commit message in the imperative mood.\n"


# config_dir


def test_config_dir_honours_the_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "override"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))

    assert rules.config_dir() == tmp_path / "override"


def test_config_dir_uses_appdata_on_windows(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clear_config_environment(monkeypatch, tmp_path / "home")
    monkeypatch.setattr(rules.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))

    assert rules.config_dir() == tmp_path / "appdata" / "gdiff"


def test_config_dir_falls_back_to_home_dot_config_on_windows(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    _clear_config_environment(monkeypatch, home)
    monkeypatch.setattr(rules.sys, "platform", "win32")

    assert rules.config_dir() == home / ".config" / "gdiff"


def test_config_dir_uses_xdg_config_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _clear_config_environment(monkeypatch, tmp_path / "home")
    monkeypatch.setattr(rules.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))

    assert rules.config_dir() == tmp_path / "xdg" / "gdiff"


def test_config_dir_falls_back_to_home_dot_config(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    _clear_config_environment(monkeypatch, home)
    monkeypatch.setattr(rules.sys, "platform", "linux")

    assert rules.config_dir() == home / ".config" / "gdiff"


# user_rule_path


def test_user_rule_path_is_rule_txt_in_the_config_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))

    assert rules.user_rule_path() == tmp_path / rules.RULE_FILENAME


# existing_user_rule


def test_existing_user_rule_returns_the_file_when_it_exists(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    rule = tmp_path / rules.RULE_FILENAME
    rule.write_text(RULE_TEXT)

    assert rules.existing_user_rule() == rule


def test_existing_user_rule_is_none_when_the_file_is_absent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))

    assert rules.existing_user_rule() is None


# existing_project_dir


def test_existing_project_dir_matches_exact_case_and_ignores_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    target = projects / "MyApp"
    target.mkdir(parents=True)
    (projects / "other").mkdir()
    (projects / "file_only").write_text("not a dir")

    assert rules.existing_project_dir("MyApp") == target
    assert rules.existing_project_dir("myapp") is None
    assert rules.existing_project_dir("file_only") is None


def test_existing_project_dir_returns_none_when_projects_dir_is_absent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))

    assert rules.existing_project_dir("app") is None


@pytest.mark.parametrize("name", ["", "a/b", ".", ".."])
def test_existing_project_dir_rejects_invalid_names_without_scanning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    (tmp_path / rules.PROJECTS_DIRNAME).mkdir()

    def fail_scan(self: Path) -> object:
        raise AssertionError("should not scan projects directory")

    monkeypatch.setattr(Path, "iterdir", fail_scan)

    assert rules.existing_project_dir(name) is None


def test_existing_project_dir_rejects_windows_separators(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(rules.os, "sep", "\\")
    monkeypatch.setattr(rules.os, "altsep", "/")
    (tmp_path / rules.PROJECTS_DIRNAME).mkdir()

    def fail_scan(self: Path) -> object:
        raise AssertionError("should not scan projects directory")

    monkeypatch.setattr(Path, "iterdir", fail_scan)

    assert rules.existing_project_dir("a\\b") is None
    assert rules.existing_project_dir("a/b") is None


@pytest.mark.skipif(os.sep != "/", reason="POSIX allows backslash in filenames")
def test_existing_project_dir_accepts_backslash_on_posix(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    target = tmp_path / rules.PROJECTS_DIRNAME / "a\\b-11111111"
    target.mkdir(parents=True)

    assert rules.existing_project_dir("a\\b-11111111") == target


def test_existing_project_dir_wraps_iterdir_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    projects.mkdir()

    def fail_scan(self: Path) -> object:
        raise OSError("permission denied")

    monkeypatch.setattr(Path, "iterdir", fail_scan)

    with pytest.raises(GdiffError) as excinfo:
        rules.existing_project_dir("app")

    assert str(excinfo.value) == f"Cannot read projects directory {projects}: permission denied"


def test_existing_project_dir_wraps_is_dir_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    target = projects / "app"
    target.mkdir(parents=True)
    _fail_stat_for(monkeypatch, target, PermissionError("permission denied"))

    with pytest.raises(GdiffError) as excinfo:
        rules.existing_project_dir("app")

    assert str(excinfo.value) == f"Cannot read projects directory {projects}: permission denied"


def test_existing_project_dir_wraps_root_stat_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    projects.mkdir(parents=True)
    _fail_stat_for(monkeypatch, projects, PermissionError("permission denied"))

    with pytest.raises(GdiffError) as excinfo:
        rules.existing_project_dir("app")

    assert str(excinfo.value) == f"Cannot read projects directory {projects}: permission denied"


def test_existing_project_dir_treats_not_a_directory_as_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    (projects / "app").mkdir(parents=True)
    _fail_stat_for(monkeypatch, projects, NotADirectoryError("not a directory"))

    assert rules.existing_project_dir("app") is None


# existing_project_rule


def test_existing_project_rule_returns_rule_when_present(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    rule = tmp_path / rules.PROJECTS_DIRNAME / "app" / rules.RULE_FILENAME
    rule.parent.mkdir(parents=True)
    rule.write_text(RULE_TEXT)

    assert rules.existing_project_rule("app") == rule


def test_existing_project_rule_is_none_when_dir_has_no_rule(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    (tmp_path / rules.PROJECTS_DIRNAME / "app").mkdir(parents=True)

    assert rules.existing_project_rule("app") is None


def test_existing_project_rule_is_none_when_project_is_absent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))

    assert rules.existing_project_rule("app") is None


def test_existing_project_rule_wraps_iterdir_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    projects.mkdir()

    def fail_scan(self: Path) -> object:
        raise OSError("permission denied")

    monkeypatch.setattr(Path, "iterdir", fail_scan)

    with pytest.raises(GdiffError) as excinfo:
        rules.existing_project_rule("app")

    assert str(excinfo.value) == f"Cannot read projects directory {projects}: permission denied"


def test_existing_project_rule_wraps_is_file_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    rule = tmp_path / rules.PROJECTS_DIRNAME / "app" / rules.RULE_FILENAME
    rule.parent.mkdir(parents=True)
    _fail_stat_for(monkeypatch, rule, PermissionError("permission denied"))

    with pytest.raises(GdiffError) as excinfo:
        rules.existing_project_rule("app")

    assert str(excinfo.value) == f"Cannot read rule file {rule}: permission denied"


def test_existing_project_rule_treats_not_a_directory_as_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    rule = tmp_path / rules.PROJECTS_DIRNAME / "app" / rules.RULE_FILENAME
    rule.parent.mkdir(parents=True)
    _fail_stat_for(monkeypatch, rule, NotADirectoryError("not a directory"))

    assert rules.existing_project_rule("app") is None


# find_projects


def test_find_projects_prefers_exact_id_match(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / "projects"
    (projects / "app-11111111").mkdir(parents=True)
    (projects / "app-11111111" / "rule.txt").write_text("r")
    (projects / "app-22222222").mkdir(parents=True)
    (projects / "app-22222222" / "rule.txt").write_text("r")

    assert rules.find_projects("app-11111111") == ["app-11111111"]


def test_find_projects_matches_by_display_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / "projects"
    for name in ("app-11111111", "app-22222222", "other-33333333"):
        (projects / name).mkdir(parents=True)
        (projects / name / "rule.txt").write_text("r")

    assert rules.find_projects("app") == ["app-11111111", "app-22222222"]


# list_projects


def test_list_projects_is_empty_when_projects_dir_is_absent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))

    assert rules.list_projects() == []


def test_list_projects_returns_sorted_dirs_containing_a_rule(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    for name in ("zeta", "alpha"):
        rule = projects / name / rules.RULE_FILENAME
        rule.parent.mkdir(parents=True)
        rule.write_text(RULE_TEXT)
    (projects / "empty_dir").mkdir()
    (projects / "stray_file").write_text("not a dir")

    assert rules.list_projects() == ["alpha", "zeta"]


def test_list_projects_wraps_iterdir_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    projects.mkdir()

    def fail_scan(self: Path) -> object:
        raise OSError("permission denied")

    monkeypatch.setattr(Path, "iterdir", fail_scan)

    with pytest.raises(GdiffError) as excinfo:
        rules.list_projects()

    assert str(excinfo.value) == f"Cannot read projects directory {projects}: permission denied"


def test_list_projects_wraps_root_stat_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    projects.mkdir(parents=True)
    _fail_stat_for(monkeypatch, projects, PermissionError("permission denied"))

    with pytest.raises(GdiffError) as excinfo:
        rules.list_projects()

    assert str(excinfo.value) == f"Cannot read projects directory {projects}: permission denied"


def test_list_projects_wraps_entry_is_dir_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    blocked = projects / "blocked"
    blocked.mkdir(parents=True)
    _fail_stat_for(monkeypatch, blocked, PermissionError("permission denied"))

    with pytest.raises(GdiffError) as excinfo:
        rules.list_projects()

    assert str(excinfo.value) == f"Cannot read projects directory {projects}: permission denied"


def test_list_projects_wraps_rule_probe_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    blocked_rule = projects / "blocked" / rules.RULE_FILENAME
    blocked_rule.parent.mkdir(parents=True)
    _fail_stat_for(monkeypatch, blocked_rule, PermissionError("permission denied"))

    with pytest.raises(GdiffError) as excinfo:
        rules.list_projects()

    assert str(excinfo.value) == f"Cannot read projects directory {projects}: permission denied"


# default_rule_path


def test_default_rule_path_points_to_the_shipped_file() -> None:
    path = rules.default_rule_path()

    assert path.is_file()
    assert path.name == rules.RULE_FILENAME
    assert path.read_text(encoding="utf-8").strip()


# resolve_rule


def test_resolve_rule_prefers_the_custom_file(tmp_path: Path) -> None:
    custom = tmp_path / "custom.txt"
    custom.write_text(RULE_TEXT)

    assert rules.resolve_rule(custom) == custom


def test_resolve_rule_accepts_an_uppercase_txt_extension(tmp_path: Path) -> None:
    custom = tmp_path / "custom.TXT"
    custom.write_text(RULE_TEXT)

    assert rules.resolve_rule(custom) == custom


def test_resolve_rule_rejects_another_extension(tmp_path: Path) -> None:
    custom = tmp_path / "custom.md"

    with pytest.raises(GdiffError) as excinfo:
        rules.resolve_rule(custom)

    assert str(excinfo.value) == f"Rule file must have a .txt extension: {custom}"


def test_resolve_rule_reports_a_missing_custom_file(tmp_path: Path) -> None:
    custom = tmp_path / "missing.txt"

    with pytest.raises(GdiffError) as excinfo:
        rules.resolve_rule(custom)

    assert str(excinfo.value) == f"Rule file not found: {custom}"


def test_resolve_rule_prefers_the_user_rule(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clear_config_environment(monkeypatch, tmp_path / "home")
    config = tmp_path / "config"
    config.mkdir()
    user = config / rules.RULE_FILENAME
    user.write_text(RULE_TEXT)
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(config))

    assert rules.resolve_rule() == user


def test_resolve_rule_falls_back_to_the_built_in_rule(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clear_config_environment(monkeypatch, tmp_path / "home")
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "empty"))

    assert rules.resolve_rule() == rules.default_rule_path()


def test_resolve_rule_fails_when_projects_dir_cannot_be_scanned(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clear_config_environment(monkeypatch, tmp_path / "home")
    config = tmp_path / "config"
    projects = config / rules.PROJECTS_DIRNAME
    projects.mkdir(parents=True)
    (config / rules.RULE_FILENAME).write_text(RULE_TEXT)
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(config))

    def fail_scan(self: Path) -> object:
        raise OSError("permission denied")

    monkeypatch.setattr(Path, "iterdir", fail_scan)

    with pytest.raises(GdiffError) as excinfo:
        rules.resolve_rule(project="app-12345678")

    assert str(excinfo.value) == f"Cannot read projects directory {projects}: permission denied"


def test_resolve_rule_fails_when_project_rule_cannot_be_stat(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clear_config_environment(monkeypatch, tmp_path / "home")
    config = tmp_path / "config"
    rule = config / rules.PROJECTS_DIRNAME / "app-12345678" / rules.RULE_FILENAME
    rule.parent.mkdir(parents=True)
    (config / rules.RULE_FILENAME).write_text(RULE_TEXT)
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(config))
    _fail_stat_for(monkeypatch, rule, PermissionError("permission denied"))

    with pytest.raises(GdiffError) as excinfo:
        rules.resolve_rule(project="app-12345678")

    assert str(excinfo.value) == f"Cannot read rule file {rule}: permission denied"


def test_resolve_rule_reports_a_missing_built_in_rule(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clear_config_environment(monkeypatch, tmp_path / "home")
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "empty"))
    packaged = tmp_path / "built-in" / rules.RULE_FILENAME
    monkeypatch.setattr(rules, "default_rule_path", lambda: packaged)

    with pytest.raises(GdiffError) as excinfo:
        rules.resolve_rule()

    assert str(excinfo.value) == f"Built-in rule file is missing: {packaged}"
    assert excinfo.value.hint == "The installation looks broken. Try reinstalling gdiff."


# check_rule


def test_check_rule_accepts_a_one_byte_file(tmp_path: Path) -> None:
    # Exactly one byte: a valid rule must not be mistaken for an empty one
    rule = tmp_path / rules.RULE_FILENAME
    rule.write_bytes(b"x")

    rules.check_rule(rule)


def test_check_rule_rejects_an_empty_file(tmp_path: Path) -> None:
    rule = tmp_path / rules.RULE_FILENAME
    rule.write_bytes(b"")

    with pytest.raises(GdiffError) as excinfo:
        rules.check_rule(rule)

    assert str(excinfo.value) == f"Rule file is empty: {rule}"
    assert (
        excinfo.value.hint
        == "Please edit the file or run 'gdiff rule reset' to restore the default rule."
    )


def test_check_rule_rejects_an_empty_project_file(tmp_path: Path) -> None:
    rule = tmp_path / rules.RULE_FILENAME
    rule.write_bytes(b"")

    with pytest.raises(GdiffError) as excinfo:
        rules.check_rule(rule, is_project=True)

    assert str(excinfo.value) == f"Rule file is empty: {rule}"
    assert (
        excinfo.value.hint
        == "Please edit the file or run 'gdiff project reset' to restore the default rule."
    )


def test_check_rule_reports_a_file_it_cannot_stat(tmp_path: Path) -> None:
    rule = tmp_path / "missing.txt"

    with pytest.raises(GdiffError) as excinfo:
        rules.check_rule(rule)

    message = str(excinfo.value)
    assert message.startswith(f"Cannot read rule file {rule}: ")
    assert not message.endswith(": None")


def test_check_rule_escapes_control_characters_in_empty_rule_error(tmp_path: Path) -> None:
    rule = tmp_path / "repo\x1b[31m\r-1234abcd" / rules.RULE_FILENAME
    rule.parent.mkdir(parents=True)
    rule.write_bytes(b"")

    with pytest.raises(GdiffError) as excinfo:
        rules.check_rule(rule, is_project=True)

    expected = f"Rule file is empty: {tmp_path}/repo\\x1b[31m\\r-1234abcd/{rules.RULE_FILENAME}"
    assert str(excinfo.value) == expected
    assert "\x1b" not in str(excinfo.value)
    assert "\r" not in str(excinfo.value)


def test_check_rule_escapes_control_characters_in_stat_error(tmp_path: Path) -> None:
    rule = tmp_path / "repo\x1b[31m\r-1234abcd" / rules.RULE_FILENAME

    with pytest.raises(GdiffError) as excinfo:
        rules.check_rule(rule, is_project=True)

    message = str(excinfo.value)
    assert message.startswith(
        f"Cannot read rule file {tmp_path}/repo\\x1b[31m\\r-1234abcd/{rules.RULE_FILENAME}: "
    )
    assert "\x1b" not in message
    assert "\r" not in message


def test_read_rule_escapes_control_characters_in_error(tmp_path: Path) -> None:
    rule = tmp_path / "repo\x1b[31m\r-1234abcd" / rules.RULE_FILENAME

    with pytest.raises(GdiffError) as excinfo:
        rules.read_rule(rule)

    message = str(excinfo.value)
    assert message.startswith(
        f"Cannot read rule file {tmp_path}/repo\\x1b[31m\\r-1234abcd/{rules.RULE_FILENAME}: "
    )
    assert "\x1b" not in message
    assert "\r" not in message


# read_rule


def test_read_rule_keeps_crlf_as_written(tmp_path: Path) -> None:
    rule = tmp_path / rules.RULE_FILENAME
    rule.write_bytes(b"one\r\ntwo\r\n")

    assert rules.read_rule(rule) == "one\r\ntwo\r\n"


def test_read_rule_decodes_as_utf8(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    monkeypatch.setattr(Path, "read_bytes", lambda self: _RecordingBytes(b"rule", seen))

    assert rules.read_rule(tmp_path / rules.RULE_FILENAME) == "rule"
    assert seen == ["utf-8"]


@pytest.mark.parametrize("content", [b"\xff", b"valid \x80 end"])
def test_read_rule_rejects_bytes_that_are_not_utf8(tmp_path: Path, content: bytes) -> None:
    rule = tmp_path / rules.RULE_FILENAME
    rule.write_bytes(content)

    with pytest.raises(GdiffError) as excinfo:
        rules.read_rule(rule)

    assert str(excinfo.value).startswith(f"Cannot read rule file {rule}: ")


def test_read_rule_reports_a_file_it_cannot_read(tmp_path: Path) -> None:
    rule = tmp_path / "missing.txt"

    with pytest.raises(GdiffError) as excinfo:
        rules.read_rule(rule)

    message = str(excinfo.value)
    assert message.startswith(f"Cannot read rule file {rule}: ")
    assert not message.endswith(": None")


# write_user_rule


def test_write_user_rule_overwrites_by_default(paths: _Paths) -> None:
    paths.target.parent.mkdir(parents=True)
    paths.target.write_text("an old rule")

    assert rules.write_user_rule() == paths.target
    assert paths.target.read_text() == RULE_TEXT


def test_write_user_rule_creates_missing_parent_directories(paths: _Paths) -> None:
    assert rules.write_user_rule() == paths.target
    assert paths.target.read_text() == RULE_TEXT


def test_write_user_rule_reports_a_missing_built_in_rule(paths: _Paths) -> None:
    paths.source.unlink()

    with pytest.raises(GdiffError) as excinfo:
        rules.write_user_rule()

    assert str(excinfo.value) == f"Built-in rule file is missing: {paths.source}"


def test_write_user_rule_wraps_directory_errors(paths: _Paths) -> None:
    paths.target.parent.parent.mkdir(parents=True)
    paths.target.parent.write_text("not a directory")

    with pytest.raises(GdiffError) as excinfo:
        rules.write_user_rule()

    message = str(excinfo.value)
    assert message.startswith(f"Cannot write {paths.target}: ")
    assert not message.endswith(": None")


def test_write_user_rule_creates_the_rule_when_not_overwriting(paths: _Paths) -> None:
    assert rules.write_user_rule(overwrite=False) == paths.target
    assert paths.target.read_text() == RULE_TEXT


def test_write_user_rule_does_not_replace_an_existing_rule_when_not_overwriting(
    paths: _Paths,
) -> None:
    paths.target.parent.mkdir(parents=True)
    paths.target.write_text("my own rule")

    with pytest.raises(FileExistsError):
        rules.write_user_rule(overwrite=False)

    assert paths.target.read_text() == "my own rule"


def test_write_user_rule_wraps_copy_errors(paths: _Paths, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(rules.shutil, "copyfile", fail)

    with pytest.raises(GdiffError) as excinfo:
        rules.write_user_rule()

    assert str(excinfo.value) == f"Cannot write {paths.target}: disk full"


def test_write_user_rule_removes_a_partial_file_when_copying_fails(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(src: object, dst: object) -> None:
        dst.write(b"partial")  # type: ignore[attr-defined]
        raise OSError("disk full")

    monkeypatch.setattr(rules.shutil, "copyfileobj", fail)

    with pytest.raises(GdiffError) as excinfo:
        rules.write_user_rule(overwrite=False)

    assert str(excinfo.value) == f"Cannot write {paths.target}: disk full"
    assert not paths.target.exists()


def test_write_user_rule_tolerates_a_partial_file_that_already_disappeared(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(src: object, dst: object) -> None:
        dst.close()  # type: ignore[attr-defined]
        Path(dst.name).unlink()  # type: ignore[attr-defined]
        raise OSError("disk full")

    monkeypatch.setattr(rules.shutil, "copyfileobj", fail)

    with pytest.raises(GdiffError) as excinfo:
        rules.write_user_rule(overwrite=False)

    assert str(excinfo.value) == f"Cannot write {paths.target}: disk full"


def test_write_user_rule_reports_a_partial_file_that_cannot_be_removed(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(src: object, dst: object) -> None:
        dst.write(b"partial")  # type: ignore[attr-defined]
        raise OSError("disk full")

    def refuse(self: Path, missing_ok: bool = False) -> None:
        raise OSError("permission denied")

    monkeypatch.setattr(rules.shutil, "copyfileobj", fail)
    monkeypatch.setattr(Path, "unlink", refuse)

    with pytest.raises(GdiffError) as excinfo:
        rules.write_user_rule(overwrite=False)

    assert str(excinfo.value) == (
        f"Cannot write {paths.target}: disk full. "
        "Also failed to remove the partial file: permission denied"
    )


def test_write_user_rule_wraps_errors_from_opening_the_source(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_open = Path.open

    def fail_for_the_source(self: Path, *args: object, **kwargs: object) -> object:
        if self == paths.source:
            raise OSError("permission denied")
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", fail_for_the_source)

    with pytest.raises(GdiffError) as excinfo:
        rules.write_user_rule(overwrite=False)

    assert str(excinfo.value) == f"Cannot write {paths.target}: permission denied"


# write_project_rule


def test_write_project_rule_overwrites_by_default(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "config"))
    target = rules.project_rule_path("app")
    target.parent.mkdir(parents=True)
    target.write_text("an old rule")

    assert rules.write_project_rule("app") == target
    assert target.read_text() == RULE_TEXT


def test_write_project_rule_does_not_replace_when_not_overwriting(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "config"))
    target = rules.project_rule_path("app")
    target.parent.mkdir(parents=True)
    target.write_text("my own rule")

    with pytest.raises(FileExistsError):
        rules.write_project_rule("app", overwrite=False)

    assert target.read_text() == "my own rule"


@pytest.mark.parametrize("name", ["", "a/b", ".", ".."])
def test_write_project_rule_rejects_invalid_names(name: str) -> None:
    with pytest.raises(GdiffError) as excinfo:
        rules.write_project_rule(name)

    assert str(excinfo.value) == f"Invalid project name: '{name}'."


@pytest.mark.parametrize("name", ["a\\b", "a/b"])
def test_write_project_rule_rejects_windows_separators(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setattr(rules.os, "sep", "\\")
    monkeypatch.setattr(rules.os, "altsep", "/")

    with pytest.raises(GdiffError) as excinfo:
        rules.write_project_rule(name)

    assert str(excinfo.value) == f"Invalid project name: '{name}'."


@pytest.mark.skipif(os.sep != "/", reason="POSIX allows backslash in filenames")
def test_write_project_rule_accepts_backslash_on_posix(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))

    target = rules.write_project_rule("a\\b-11111111")

    assert target == tmp_path / rules.PROJECTS_DIRNAME / "a\\b-11111111" / rules.RULE_FILENAME
    assert target.read_text() == RULE_TEXT


@pytest.mark.parametrize("overwrite", [False, True])
def test_write_project_rule_rejects_case_alias_directory(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, overwrite: bool
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    existing = tmp_path / rules.PROJECTS_DIRNAME / "MyApp-12345678"
    existing.mkdir(parents=True)
    alias = tmp_path / rules.PROJECTS_DIRNAME / "myapp-12345678"

    real_stat = os.stat

    def casefold_stat(path: os.PathLike[str] | str, *args: object, **kwargs: object) -> object:
        if Path(path) == alias:
            return real_stat(existing, *args, **kwargs)
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(rules.os, "stat", casefold_stat)

    with pytest.raises(GdiffError) as excinfo:
        rules.write_project_rule("myapp-12345678", overwrite=overwrite)

    assert str(excinfo.value) == (
        f"Cannot create project rule for 'myapp-12345678': directory {alias} "
        "conflicts with existing directory 'MyApp-12345678'."
    )
    assert not (existing / rules.RULE_FILENAME).exists()


def test_write_project_rule_wraps_project_dir_stat_error(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    target = rules.project_rule_path("app")
    real_stat = os.stat

    def deny_project_dir(path: os.PathLike[str] | str, *args: object, **kwargs: object) -> object:
        if Path(path) == target.parent:
            raise PermissionError("permission denied")
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(rules.os, "stat", deny_project_dir)

    with pytest.raises(GdiffError) as excinfo:
        rules.write_project_rule("app", overwrite=False)

    assert str(excinfo.value) == f"Cannot write {target}: permission denied"


def test_write_project_rule_rejects_unmatched_directory_entry_without_samestat_alias(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    existing = tmp_path / rules.PROJECTS_DIRNAME / "MyApp-12345678"
    existing.mkdir(parents=True)
    alias = tmp_path / rules.PROJECTS_DIRNAME / "myapp-12345678"

    real_stat = os.stat

    def casefold_stat(path: os.PathLike[str] | str, *args: object, **kwargs: object) -> object:
        if Path(path) == alias:
            return real_stat(existing, *args, **kwargs)
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(rules.os, "stat", casefold_stat)
    monkeypatch.setattr(rules.os.path, "samestat", lambda a, b: False)

    with pytest.raises(GdiffError) as excinfo:
        rules.write_project_rule("myapp-12345678", overwrite=False)

    assert str(excinfo.value) == (
        f"Cannot create project rule for 'myapp-12345678': directory {alias} "
        "does not match 'myapp-12345678' exactly."
    )
    assert not (existing / rules.RULE_FILENAME).exists()


def test_write_project_rule_case_alias_scan_skips_unreadable_entries(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    root = tmp_path / rules.PROJECTS_DIRNAME
    broken = root / "aaa-broken"
    existing = root / "MyApp-12345678"
    broken.mkdir(parents=True)
    existing.mkdir(parents=True)
    alias = root / "myapp-12345678"

    real_stat = os.stat
    real_iterdir = Path.iterdir

    def ordered_iterdir(self: Path) -> object:
        if self == root:
            return iter([broken, existing])
        return real_iterdir(self)

    def fake_stat(path: os.PathLike[str] | str, *args: object, **kwargs: object) -> object:
        target = Path(path)
        if target == alias:
            return real_stat(existing, *args, **kwargs)
        if target == broken:
            raise OSError("unreadable entry")
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "iterdir", ordered_iterdir)
    monkeypatch.setattr(rules.os, "stat", fake_stat)

    with pytest.raises(GdiffError) as excinfo:
        rules.write_project_rule("myapp-12345678", overwrite=False)

    assert str(excinfo.value) == (
        f"Cannot create project rule for 'myapp-12345678': directory {alias} "
        "conflicts with existing directory 'MyApp-12345678'."
    )
    assert not (existing / rules.RULE_FILENAME).exists()


# remove_project


def test_remove_project_deletes_the_project_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    target = tmp_path / rules.PROJECTS_DIRNAME / "app"
    rule = target / rules.RULE_FILENAME
    rule.parent.mkdir(parents=True)
    rule.write_text(RULE_TEXT)

    assert rules.remove_project("app") == target
    assert not target.exists()


def test_remove_project_fails_when_project_is_absent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))

    with pytest.raises(GdiffError) as excinfo:
        rules.remove_project("missing")

    assert str(excinfo.value) == "Project 'missing' not found."
    assert excinfo.value.hint == "Run 'gdiff project list' to see existing projects."


def test_remove_project_wraps_rmtree_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    target = tmp_path / rules.PROJECTS_DIRNAME / "app"
    target.mkdir(parents=True)

    def fail_rmtree(path: Path) -> None:
        raise OSError("busy")

    monkeypatch.setattr(rules.shutil, "rmtree", fail_rmtree)

    with pytest.raises(GdiffError) as excinfo:
        rules.remove_project("app")

    assert str(excinfo.value) == f"Cannot remove project directory {target}: busy"


# _copy_default_rule


def test_copy_default_rule_overwrites_by_default(paths: _Paths) -> None:
    paths.target.parent.mkdir(parents=True)
    paths.target.write_text("an old rule")

    assert rules._copy_default_rule(paths.target) == paths.target
    assert paths.target.read_text() == RULE_TEXT


# project_label


def test_project_label_returns_short_name_when_unambiguous(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(rules, "list_projects", lambda: ["alpha-11111111", "beta-22222222"])

    assert rules.project_label("alpha-11111111") == "alpha"


def test_project_label_uses_full_id_when_display_name_is_shared(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(rules, "list_projects", lambda: ["alpha-11111111", "alpha-22222222"])

    assert rules.project_label("alpha-11111111") == "alpha-11111111"


def test_project_label_uses_full_id_when_display_name_matches_another_project_id(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(
        rules, "list_projects", lambda: ["alpha-11111111", "alpha-11111111-22222222"]
    )

    assert rules.project_label("alpha-11111111") == "alpha"
    assert rules.project_label("alpha-11111111-22222222") == "alpha-11111111-22222222"


def test_project_label_uses_full_id_when_display_name_matches_an_existing_project_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "config"))
    (tmp_path / "config" / "projects" / "alpha-11111111").mkdir(parents=True)
    monkeypatch.setattr(rules, "list_projects", lambda: ["alpha-11111111-22222222"])

    assert rules.project_label("alpha-11111111-22222222") == "alpha-11111111-22222222"


def test_project_label_uses_full_id_when_sole_match_is_a_different_project(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(rules, "list_projects", lambda: ["alpha-22222222"])

    assert rules.project_label("alpha-11111111") == "alpha-11111111"


def test_project_label_uses_full_id_when_escaped_display_name_is_shared(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(rules, "list_projects", lambda: ["alpha\r-11111111", "alpha\\r-22222222"])

    assert rules.project_label("alpha\r-11111111") == "alpha\r-11111111"
    assert rules.project_label("alpha\\r-22222222") == "alpha\\r-22222222"


def test_project_label_uses_full_id_when_escaped_display_name_matches_another_escaped_project_id(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(
        rules, "list_projects", lambda: ["alpha\\r-11111111", "alpha\r-11111111-22222222"]
    )

    assert rules.project_label("alpha\\r-11111111") == "alpha\\r"
    assert rules.project_label("alpha\r-11111111-22222222") == "alpha\r-11111111-22222222"


class _Paths:
    """The built-in rule and the user rule the fake path helpers return."""

    def __init__(self, source: Path, target: Path) -> None:
        self.source = source
        self.target = target


class _RecordingBytes:
    """Bytes that remember which codec ``read_rule`` asked for."""

    def __init__(self, value: bytes, seen: list[str]) -> None:
        self._value = value
        self._seen = seen

    def decode(self, encoding: str = "utf-8", errors: str = "strict") -> str:
        self._seen.append(encoding)
        return self._value.decode(encoding, errors)


@pytest.fixture
def paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _Paths:
    source = tmp_path / "built-in" / rules.RULE_FILENAME
    source.parent.mkdir()
    source.write_text(RULE_TEXT)
    target = tmp_path / "deeply" / "nested" / "config" / rules.RULE_FILENAME
    monkeypatch.setattr(rules, "default_rule_path", lambda: source)
    monkeypatch.setattr(rules, "user_rule_path", lambda: target)
    return _Paths(source, target)


def _fail_stat_for(monkeypatch: pytest.MonkeyPatch, target: Path, exc: OSError) -> None:
    real_stat = os.stat

    def fail_stat(path: os.PathLike[str] | str, *args: object, **kwargs: object) -> os.stat_result:
        if Path(path) == target:
            raise exc
        return real_stat(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "stat", fail_stat)


def _clear_config_environment(monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    for name in ("GDIFF_CONFIG_HOME", "APPDATA", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(Path, "home", lambda: home)
