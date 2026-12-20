from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest

from gdiff import rules
from gdiff.errors import GdiffError

RULE_TEXT = "Write a short commit message in the imperative mood.\n"

_REQUIRES_DIR_FD = pytest.mark.skipif(
    not rules._SUPPORTS_DIR_FD,
    reason="directory FDs are not supported on this platform",
)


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


@pytest.mark.parametrize("name", ["", "a/b", "a\\b", ".", ".."])
def test_existing_project_dir_rejects_invalid_names_without_scanning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    (tmp_path / rules.PROJECTS_DIRNAME).mkdir()

    def fail_scan(self: Path) -> object:
        raise AssertionError("should not scan projects directory")

    monkeypatch.setattr(Path, "iterdir", fail_scan)

    assert rules.existing_project_dir(name) is None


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


def test_existing_project_dir_wraps_root_is_dir_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    real_stat = Path.stat

    def fail_stat(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        if self == projects:
            raise OSError("permission denied")
        return real_stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", fail_stat)

    with pytest.raises(GdiffError) as excinfo:
        rules.existing_project_dir("app")

    assert str(excinfo.value) == f"Cannot read projects directory {projects}: permission denied"


def test_existing_project_dir_wraps_entry_is_dir_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    entry = projects / "app"
    entry.mkdir(parents=True)
    real_stat = Path.stat

    def fail_entry_stat(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        if self == entry:
            raise OSError("permission denied")
        return real_stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", fail_entry_stat)

    with pytest.raises(GdiffError) as excinfo:
        rules.existing_project_dir("app")

    assert str(excinfo.value) == f"Cannot read projects directory {projects}: permission denied"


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
    rule.write_text(RULE_TEXT)
    real_stat = Path.stat

    def fail_stat(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        if self == rule:
            raise OSError("permission denied")
        return real_stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", fail_stat)

    with pytest.raises(GdiffError) as excinfo:
        rules.existing_project_rule("app")

    assert str(excinfo.value) == f"Cannot read rule file {rule}: permission denied"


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


def test_list_projects_wraps_root_is_dir_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    real_stat = Path.stat

    def fail_stat(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        if self == projects:
            raise OSError("permission denied")
        return real_stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", fail_stat)

    with pytest.raises(GdiffError) as excinfo:
        rules.list_projects()

    assert str(excinfo.value) == f"Cannot read projects directory {projects}: permission denied"


def test_list_projects_wraps_entry_is_dir_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    entry = projects / "app"
    entry.mkdir(parents=True)
    real_stat = Path.stat

    def fail_entry_stat(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        if self == entry:
            raise OSError("permission denied")
        return real_stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", fail_entry_stat)

    with pytest.raises(GdiffError) as excinfo:
        rules.list_projects()

    assert str(excinfo.value) == f"Cannot read projects directory {projects}: permission denied"


def test_list_projects_wraps_rule_is_file_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    rule = projects / "app" / rules.RULE_FILENAME
    rule.parent.mkdir(parents=True)
    rule.write_text(RULE_TEXT)
    real_stat = Path.stat

    def fail_rule_stat(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        if self == rule:
            raise OSError("permission denied")
        return real_stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", fail_rule_stat)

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


def test_project_selection_rejects_symlinked_project_dir_and_rule(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clear_config_environment(monkeypatch, tmp_path / "home")
    config = tmp_path / "config"
    real_projects = tmp_path / "real-projects"
    real_projects.mkdir()
    linked_root = config / rules.PROJECTS_DIRNAME
    config.mkdir()
    try:
        linked_root.symlink_to(real_projects)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlinks unavailable in {tmp_path}: {exc}")
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(config))

    user_rule = config / rules.RULE_FILENAME
    user_rule.write_text(RULE_TEXT)

    # Symlinked project directory is ignored by dir/rule/list/case checks
    target_dir = tmp_path / "target-dir"
    target_dir.mkdir()
    (target_dir / rules.RULE_FILENAME).write_text("")
    (real_projects / "linked-dir-12345678").symlink_to(target_dir)

    assert rules.existing_project_dir("linked-dir-12345678") is None
    assert rules.existing_project_rule("linked-dir-12345678") is None
    assert rules.resolve_rule(project="linked-dir-12345678") == user_rule
    rules._check_project_dir_case("LINKED-DIR-12345678")

    # Symlinked rule.txt inside a real project directory is ignored
    real_project = real_projects / "linked-rule-12345678"
    real_project.mkdir()
    target_rule = tmp_path / "empty.txt"
    target_rule.write_text("")
    (real_project / rules.RULE_FILENAME).symlink_to(target_rule)

    assert (
        rules.existing_project_dir("linked-rule-12345678") == linked_root / "linked-rule-12345678"
    )
    assert rules.existing_project_rule("linked-rule-12345678") is None
    assert rules.resolve_rule(project="linked-rule-12345678") == user_rule

    # Valid project under a symlinked projects root is still found
    valid_project = real_projects / "valid-12345678"
    valid_project.mkdir()
    (valid_project / rules.RULE_FILENAME).write_text(RULE_TEXT)
    assert rules.list_projects() == ["valid-12345678"]
    assert rules.existing_project_rule("valid-12345678") == (
        linked_root / "valid-12345678" / rules.RULE_FILENAME
    )
    with pytest.raises(GdiffError, match="different case"):
        rules._check_project_dir_case("VALID-12345678")


def test_resolve_rule_fails_when_project_rule_metadata_cannot_be_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clear_config_environment(monkeypatch, tmp_path / "home")
    config = tmp_path / "config"
    rule = config / rules.PROJECTS_DIRNAME / "app-12345678" / rules.RULE_FILENAME
    rule.parent.mkdir(parents=True)
    rule.write_text(RULE_TEXT)
    (config / rules.RULE_FILENAME).write_text(RULE_TEXT)
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(config))
    real_stat = Path.stat

    def fail_stat(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        if self == rule:
            raise PermissionError(errno.EACCES, "permission denied")
        return real_stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", fail_stat)

    with pytest.raises(GdiffError) as excinfo:
        rules.resolve_rule(project="app-12345678")

    assert str(excinfo.value) == f"Cannot read rule file {rule}: [Errno 13] permission denied"


def test_resolve_rule_fails_when_projects_root_metadata_cannot_be_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clear_config_environment(monkeypatch, tmp_path / "home")
    config = tmp_path / "config"
    projects = config / rules.PROJECTS_DIRNAME
    projects.mkdir(parents=True)
    (config / rules.RULE_FILENAME).write_text(RULE_TEXT)
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(config))
    real_stat = Path.stat

    def fail_stat(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        if self == projects:
            raise PermissionError(errno.EACCES, "permission denied")
        return real_stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", fail_stat)

    with pytest.raises(GdiffError) as excinfo:
        rules.resolve_rule(project="app-12345678")

    assert (
        str(excinfo.value)
        == f"Cannot read projects directory {projects}: [Errno 13] permission denied"
    )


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

    assert str(excinfo.value).startswith(f"Cannot read rule file {rule}: ")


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

    assert str(excinfo.value).startswith(f"Cannot read rule file {rule}: ")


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

    assert str(excinfo.value).startswith(f"Cannot write {paths.target}: ")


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


@pytest.mark.parametrize("name", ["", "a/b", "a\\b", ".", ".."])
def test_write_project_rule_rejects_invalid_names(name: str) -> None:
    with pytest.raises(GdiffError) as excinfo:
        rules.write_project_rule(name)

    assert str(excinfo.value) == f"Invalid project name: '{name}'."


def test_write_project_rule_rejects_case_mismatched_existing_dir_before_reading_rule(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "config"))
    existing = rules.projects_dir() / "MyApp"
    existing.mkdir(parents=True)
    paths.source.unlink()

    with pytest.raises(GdiffError) as excinfo:
        rules.write_project_rule("myapp", overwrite=False)

    assert (
        str(excinfo.value)
        == "Project directory 'MyApp' already exists with different case than 'myapp'."
    )
    assert [entry.name for entry in rules.projects_dir().iterdir()] == ["MyApp"]
    assert not (existing / rules.RULE_FILENAME).exists()


def test_write_project_rule_ignores_case_mismatched_non_directory_and_other_dirs(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    if not _is_case_sensitive_dir(tmp_path):
        pytest.skip("filesystem does not distinguish case variants")
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "config"))
    projects = rules.projects_dir()
    projects.mkdir(parents=True)
    (projects / "MyApp").write_text("not a dir")
    (projects / "other").mkdir()

    target = rules.write_project_rule("myapp", overwrite=False)

    assert target == rules.project_rule_path("myapp")
    assert target.read_text() == RULE_TEXT


def test_write_project_rule_allows_exact_match_even_when_case_variant_also_exists(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    if not _is_case_sensitive_dir(tmp_path):
        pytest.skip("filesystem does not distinguish case variants")
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "config"))
    projects = rules.projects_dir()
    (projects / "MyApp").mkdir(parents=True)
    (projects / "myapp").mkdir(parents=True)

    target = rules.write_project_rule("myapp", overwrite=False)

    assert target == rules.project_rule_path("myapp")
    assert target.read_text() == RULE_TEXT


def test_write_project_rule_wraps_projects_dir_scan_oserror(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "config"))
    projects = rules.projects_dir()
    projects.mkdir(parents=True)

    def fail_scan(self: Path) -> object:
        raise OSError("permission denied")

    monkeypatch.setattr(Path, "iterdir", fail_scan)

    with pytest.raises(GdiffError) as excinfo:
        rules.write_project_rule("app")

    assert str(excinfo.value) == f"Cannot read projects directory {projects}: permission denied"


def test_write_project_rule_passes_target_to_read_default_rule_bytes(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "config"))
    expected_target = rules.project_rule_path("app")
    seen: list[Path] = []
    monkeypatch.setattr(
        rules, "_read_default_rule_bytes", lambda target: seen.append(target) or b"x"
    )
    monkeypatch.setattr(rules, "_write_project_rule_by_fd", lambda target, content, **kw: target)
    monkeypatch.setattr(rules, "_write_project_rule_by_path", lambda target, content, **kw: target)

    rules.write_project_rule("app")

    assert seen == [expected_target]


def test_write_project_rule_wraps_mkdir_oserror(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "config"))
    target = rules.project_rule_path("app")
    monkeypatch.setattr(Path, "mkdir", lambda *a, **k: (_ for _ in ()).throw(OSError("denied")))

    with pytest.raises(GdiffError) as excinfo:
        rules.write_project_rule("app")

    assert str(excinfo.value) == f"Cannot write {target}: denied"


@pytest.mark.parametrize("overwrite", [True, False])
def test_write_project_rule_dispatches_to_path_backend_without_dir_fd(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, overwrite: bool
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(rules, "_SUPPORTS_DIR_FD", False)
    expected_target = rules.project_rule_path("app")
    called: list[tuple[Path, bytes, bool]] = []

    def fake_by_path(target: Path, content: bytes, *, overwrite: bool) -> Path:
        called.append((target, content, overwrite))
        return target

    monkeypatch.setattr(rules, "_write_project_rule_by_path", fake_by_path)

    assert rules.write_project_rule("app", overwrite=overwrite) == expected_target
    assert called == [(expected_target, RULE_TEXT.encode("utf-8"), overwrite)]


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


# reset_project_rule


def test_reset_project_rule_rejects_mismatched_target_name(tmp_path: Path) -> None:
    target = rules.ProjectTarget(name="other", path=tmp_path / "rule.txt", dev=1, ino=2)

    with pytest.raises(GdiffError) as excinfo:
        rules.reset_project_rule("app", expected=target)

    assert str(excinfo.value) == "Project rule for 'app' changed while waiting for confirmation."

    assert (
        excinfo.value.hint
        == "Nothing was overwritten. Run 'gdiff project reset' again to review it."
    )


@pytest.mark.parametrize(
    ("supports_fd", "parent_fd", "dir_fd", "file_fd", "expected_backend"),
    [
        (True, 10, 11, 12, "fd"),
        (False, 10, 11, 12, "path"),
        (True, None, 11, 12, "path"),
        (True, 10, None, 12, "path"),
        (True, 10, 11, None, "path"),
    ],
)
def test_reset_project_rule_dispatches_by_fd_support(
    paths: _Paths,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    supports_fd: bool,
    parent_fd: int | None,
    dir_fd: int | None,
    file_fd: int | None,
    expected_backend: str,
) -> None:
    called: list[tuple[str, object]] = []
    rule_path = tmp_path / "rule.txt"
    expected = rules.ProjectTarget(
        name="app",
        path=rule_path,
        dev=1,
        ino=2,
        dir_dev=1,
        dir_ino=3,
        _parent_fd=parent_fd,
        _dir_fd=dir_fd,
        _file_fd=file_fd,
    )
    monkeypatch.setattr(rules, "_SUPPORTS_DIR_FD", supports_fd)

    def fake_by_fd(name: str, target: rules.ProjectTarget, content: bytes) -> Path:
        called.append(("fd", (name, target, content)))
        return target.path

    def fake_by_path(name: str, target: rules.ProjectTarget, content: bytes) -> Path:
        called.append(("path", (name, target, content)))
        return target.path

    monkeypatch.setattr(rules, "_reset_project_rule_by_fd", fake_by_fd)
    monkeypatch.setattr(rules, "_reset_project_rule_by_path", fake_by_path)

    result = rules.reset_project_rule("app", expected=expected)

    assert result == rule_path
    assert called == [(expected_backend, ("app", expected, RULE_TEXT.encode("utf-8")))]


def test_reset_project_rule_passes_expected_path_to_read_default_rule_bytes(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[Path] = []
    rule_path = tmp_path / "expected-rule.txt"
    expected = rules.ProjectTarget(name="app", path=rule_path, dev=1, ino=2)
    monkeypatch.setattr(rules, "_read_default_rule_bytes", lambda path: seen.append(path) or b"x")
    monkeypatch.setattr(
        rules, "_reset_project_rule_by_path", lambda name, target, content: target.path
    )

    rules.reset_project_rule("app", expected=expected)

    assert seen == [rule_path]


@_REQUIRES_DIR_FD
def test_open_project_rule_rejects_fifo_without_blocking(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    if not hasattr(os, "mkfifo"):
        pytest.skip("os.mkfifo is not available on this platform")
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    rule_path = tmp_path / rules.PROJECTS_DIRNAME / "app" / rules.RULE_FILENAME
    rule_path.parent.mkdir(parents=True)
    os.mkfifo(rule_path)

    with rules.open_project_rule("app") as target:
        assert target is None


# remove_project (with expected target)


def test_remove_project_rejects_mismatched_target_name(tmp_path: Path) -> None:
    target = rules.ProjectTarget(name="other", path=tmp_path / "other", dev=1, ino=2)

    with pytest.raises(GdiffError) as excinfo:
        rules.remove_project("app", expected=target)

    assert str(excinfo.value) == "Project 'app' changed while waiting for confirmation."
    assert (
        excinfo.value.hint
        == "Nothing was removed. Run 'gdiff project remove app' again to review it."
    )


@pytest.mark.parametrize(
    ("supports_fd", "parent_fd", "dir_fd", "expected_backend"),
    [
        (True, 10, 11, "fd"),
        (False, 10, 11, "path"),
        (True, None, 11, "path"),
        (True, 10, None, "path"),
    ],
)
def test_remove_project_dispatches_by_fd_support(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    supports_fd: bool,
    parent_fd: int | None,
    dir_fd: int | None,
    expected_backend: str,
) -> None:
    called: list[tuple[str, str, rules.ProjectTarget]] = []
    expected = rules.ProjectTarget(
        name="app", path=tmp_path / "app", dev=1, ino=2, _parent_fd=parent_fd, _dir_fd=dir_fd
    )
    monkeypatch.setattr(rules, "_SUPPORTS_DIR_FD", supports_fd)
    monkeypatch.setattr(
        rules,
        "_remove_project_by_fd",
        lambda name, target: called.append(("fd", name, target)) or target.path,
    )
    monkeypatch.setattr(
        rules,
        "_remove_project_by_path",
        lambda name, target: called.append(("path", name, target)) or target.path,
    )

    assert rules.remove_project("app", expected=expected) == expected.path
    assert called == [(expected_backend, "app", expected)]


def test_pending_staged_removal_blocks_lookup_fallback_and_resumes_on_retry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    user_rule = tmp_path / rules.RULE_FILENAME
    user_rule.write_text("user fallback")
    projects = tmp_path / rules.PROJECTS_DIRNAME
    stage_dir = projects / ".gdiff-remove-deadbeefdeadbeef"
    staged_target = stage_dir / rules._REMOVE_TARGET_NAME
    staged_target.mkdir(parents=True)
    (staged_target / rules.RULE_FILENAME).write_text("project rule")
    st = os.lstat(staged_target)
    rules._write_remove_meta_path(stage_dir, "alpha-12345678", st.st_dev, st.st_ino)

    with pytest.raises(GdiffError) as excinfo:
        rules.resolve_rule(project="alpha-12345678")
    assert str(staged_target) in str(excinfo.value)
    assert excinfo.value.hint == "Run 'gdiff project remove alpha-12345678' to finish removal."

    assert rules.find_projects("alpha") == ["alpha-12345678"]
    assert rules.find_projects("alpha-12345678") == ["alpha-12345678"]

    with rules.open_project_dir("alpha-12345678") as target:
        assert target is not None
        assert target._stage_name == stage_dir.name
        rules.remove_project("alpha-12345678", expected=target)

    assert not stage_dir.exists()
    assert rules.resolve_rule(project="alpha-12345678") == user_rule


def test_remove_project_without_expected_resumes_pending_staged_removal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    stage_dir = projects / ".gdiff-remove-cafebabecafebabe"
    staged_target = stage_dir / rules._REMOVE_TARGET_NAME
    staged_target.mkdir(parents=True)
    (staged_target / rules.RULE_FILENAME).write_text("project rule")
    st = os.lstat(staged_target)
    rules._write_remove_meta_path(stage_dir, "beta-87654321", st.st_dev, st.st_ino)

    rules.remove_project("beta-87654321")

    assert not stage_dir.exists()
    assert rules.find_projects("beta-87654321") == []


# _read_default_rule_bytes


def test_read_default_rule_bytes_reads_and_wraps_errors(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "target.txt"
    assert rules._read_default_rule_bytes(target) == RULE_TEXT.encode("utf-8")

    monkeypatch.setattr(Path, "read_bytes", lambda self: (_ for _ in ()).throw(OSError("denied")))
    with pytest.raises(GdiffError) as excinfo:
        rules._read_default_rule_bytes(target)
    assert str(excinfo.value) == f"Cannot write {target}: denied"

    paths.source.unlink()
    with pytest.raises(GdiffError) as excinfo:
        rules._read_default_rule_bytes(target)
    assert str(excinfo.value) == f"Built-in rule file is missing: {paths.source}"


def test_read_default_rule_bytes_wraps_is_file_oserror(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "target.txt"

    def fail_is_file(self: Path) -> bool:
        if self == paths.source:
            raise OSError("permission denied")
        return False

    monkeypatch.setattr(Path, "is_file", fail_is_file)
    with pytest.raises(GdiffError) as excinfo:
        rules._read_default_rule_bytes(target)
    assert str(excinfo.value) == f"Cannot write {target}: permission denied"


def test_read_default_rule_bytes_reports_missing_on_read_file_not_found(
    paths: _Paths, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "target.txt"

    def fail_read_bytes(self: Path) -> bytes:
        raise FileNotFoundError("gone")

    monkeypatch.setattr(Path, "read_bytes", fail_read_bytes)
    with pytest.raises(GdiffError) as excinfo:
        rules._read_default_rule_bytes(target)
    assert str(excinfo.value) == f"Built-in rule file is missing: {paths.source}"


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


def _clear_config_environment(monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    for name in ("GDIFF_CONFIG_HOME", "APPDATA", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(Path, "home", lambda: home)


def _is_case_sensitive_dir(tmp_path: Path) -> bool:
    probe_root = tmp_path / ".case-probe"
    upper = probe_root / "MyApp"
    upper.mkdir(parents=True)
    try:
        return not (probe_root / "myapp").exists()
    finally:
        upper.rmdir()
        probe_root.rmdir()


def _write_pending_stage(projects: Path, stage_name: str, project_name: str) -> Path:
    stage_dir = projects / stage_name
    staged_target = stage_dir / rules._REMOVE_TARGET_NAME
    staged_target.mkdir(parents=True)
    (staged_target / rules.RULE_FILENAME).write_text("rule")
    st = os.lstat(staged_target)
    rules._write_remove_meta_path(stage_dir, project_name, st.st_dev, st.st_ino)
    return stage_dir


# internal wrappers that supply projects_dir()


def test_existing_project_rule_ignores_pending_removal_for_another_project(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    _write_pending_stage(projects, ".gdiff-remove-aaaa", "other")

    assert rules.existing_project_rule("app") is None


def test_find_pending_removals_wrapper_filters_by_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    _write_pending_stage(projects, ".gdiff-remove-aaaa", "other")
    wanted = _write_pending_stage(projects, ".gdiff-remove-bbbb", "app")

    found = rules._find_pending_removals("app")

    assert [item[1] for item in found] == ["app"]
    assert [item[0] for item in found] == [wanted]


def test_verify_projects_root_matches_wrapper_forwards_projects_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    seen: list[tuple[tuple[object, ...], dict[str, object]]] = []
    monkeypatch.setattr(
        rules,
        "_verify_projects_root_matches_in_root",
        lambda *args, **kwargs: seen.append((args, kwargs)),
    )

    rules._verify_projects_root_matches("app", 11, rule=True)

    assert seen == [((rules.projects_dir(), "app", 11), {"rule": True})]


def test_remove_project_by_path_wrapper_resolves_target_and_forwards(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "target"
    no_stage = rules.ProjectTarget(name="app", path=tmp_path / "app", dev=1, ino=2)
    staged = rules.ProjectTarget(
        name="app", path=tmp_path / "app", dev=1, ino=2, _stage_name=".stage"
    )
    looked_up: list[str | None] = []
    calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(
        rules,
        "existing_project_dir",
        lambda name: looked_up.append(name) or target,
    )
    monkeypatch.setattr(
        rules,
        "_remove_project_by_path_impl",
        lambda *args: calls.append(args) or args[0],
    )

    assert rules._remove_project_by_path("app", no_stage) == target
    assert looked_up == ["app"]
    assert calls == [(target, "app", no_stage)]

    looked_up.clear()
    calls.clear()
    assert rules._remove_project_by_path("app", staged) is None
    assert looked_up == []
    assert calls == [(None, "app", staged)]


def test_reset_project_rule_by_fd_wrapper_forwards_content(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    expected = rules.ProjectTarget(name="app", path=tmp_path / "rule.txt", dev=1, ino=2)
    seen: list[tuple[object, ...]] = []
    monkeypatch.setattr(
        rules,
        "_reset_project_rule_by_fd_in_root",
        lambda *args: seen.append(args) or expected.path,
    )

    result = rules._reset_project_rule_by_fd("app", expected, b"new")

    assert result == expected.path
    assert seen == [(rules.projects_dir(), "app", expected, b"new")]


def test_reset_project_rule_by_path_wrapper_uses_existing_rule(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    current = tmp_path / "rule.txt"
    expected = rules.ProjectTarget(name="app", path=current, dev=1, ino=2)
    seen: list[tuple[object, ...]] = []

    def fake_existing(name: str | None) -> Path:
        assert name == "app"
        seen.append(("existing", name))
        return current

    def fake_impl(*args: object) -> Path:
        seen.append(("impl", args))
        return current

    monkeypatch.setattr(rules, "existing_project_rule", fake_existing)
    monkeypatch.setattr(rules, "_reset_project_rule_by_path_impl", fake_impl)

    assert rules._reset_project_rule_by_path("app", expected, b"new") == current
    assert seen == [
        ("existing", "app"),
        ("impl", (current, "app", expected, b"new")),
    ]


def test_reset_project_rule_by_path_wrapper_raises_when_rule_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = rules.ProjectTarget(name="app", path=tmp_path / "rule.txt", dev=1, ino=2)
    monkeypatch.setattr(rules, "existing_project_rule", lambda name: None)

    with pytest.raises(GdiffError) as excinfo:
        rules._reset_project_rule_by_path("app", expected, b"new")

    assert str(excinfo.value) == "Project rule for 'app' no longer exists."
    assert excinfo.value.hint == "Run 'gdiff project create' to create one."


def test_remove_project_without_expected_forwards_pending_target(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "app"
    expected = rules.ProjectTarget(name="app", path=target, dev=1, ino=2)
    seen: list[tuple[object, ...]] = []
    monkeypatch.setattr(rules, "existing_project_dir", lambda name: None)

    def fake_pending(name: str) -> rules.ProjectTarget:
        seen.append(("pending", name))
        return expected

    def fake_remove(name: object, exp: rules.ProjectTarget) -> Path:
        seen.append(("remove", name, exp))
        return target

    monkeypatch.setattr(rules, "_pending_project_target", fake_pending)
    monkeypatch.setattr(rules, "_remove_project_by_path", fake_remove)

    assert rules.remove_project("app") == target
    assert seen == [("pending", "app"), ("remove", "app", expected)]


def test_open_project_dir_path_returns_existing_project_target(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    entry = tmp_path / rules.PROJECTS_DIRNAME / "app"
    entry.mkdir(parents=True)
    st = os.lstat(entry)

    assert rules._open_project_dir_path("app") == rules.ProjectTarget(
        name="app", path=entry, dev=st.st_dev, ino=st.st_ino
    )


def test_open_project_dir_path_returns_pending_target_and_checks_arguments(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    stage_dir = projects / ".gdiff-remove-stage"
    staged = stage_dir / rules._REMOVE_TARGET_NAME
    staged.mkdir(parents=True)
    st = os.lstat(staged)
    find_calls: list[str | None] = []
    stat_calls: list[Path] = []
    real_stat = rules._stat_real_dir

    def fake_find(name: str | None) -> list[tuple[Path, str, int | None, int | None]]:
        find_calls.append(name)
        return [(stage_dir, "app", st.st_dev, st.st_ino)]

    def fake_stat(path: Path) -> os.stat_result | None:
        stat_calls.append(path)
        return real_stat(path)

    monkeypatch.setattr(rules, "_find_pending_removals", fake_find)
    monkeypatch.setattr(rules, "_stat_real_dir", fake_stat)

    target = rules._open_project_dir_path("app")

    assert find_calls == ["app"]
    assert stat_calls == [staged]
    assert target == rules.ProjectTarget(
        name="app",
        path=projects / "app",
        dev=st.st_dev,
        ino=st.st_ino,
        _stage_name=stage_dir.name,
    )


@pytest.mark.parametrize("bad_field", ["dev", "ino"])
def test_open_project_dir_path_rejects_pending_mismatched_identity(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, bad_field: str
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    stage_dir = projects / ".gdiff-remove-stage"
    staged = stage_dir / rules._REMOVE_TARGET_NAME
    staged.mkdir(parents=True)
    st = os.lstat(staged)
    meta_dev = st.st_dev + (1 if bad_field == "dev" else 0)
    meta_ino = st.st_ino + (1 if bad_field == "ino" else 0)
    monkeypatch.setattr(
        rules,
        "_find_pending_removals",
        lambda name: [(stage_dir, "app", meta_dev, meta_ino)],
    )

    assert rules._open_project_dir_path("app") is None


def test_open_project_dir_fd_returns_open_target(
    tmp_path: Path,
) -> None:
    (tmp_path / "app").mkdir()
    parent_fd, stage_fd, dir_fd, target = rules._open_project_dir_fd(tmp_path, "app")
    try:
        assert parent_fd is not None
        assert stage_fd is None
        assert dir_fd is not None
        st = os.fstat(dir_fd)
        assert target == rules.ProjectTarget(
            name="app",
            path=tmp_path / "app",
            dev=st.st_dev,
            ino=st.st_ino,
            _parent_fd=parent_fd,
            _dir_fd=dir_fd,
        )
    finally:
        rules._close_fd(dir_fd)
        rules._close_fd(stage_fd)
        rules._close_fd(parent_fd)


def test_open_project_dir_fd_pending_uses_flags_and_returns_open_target(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stage_dir = tmp_path / ".gdiff-remove-stage"
    staged = stage_dir / rules._REMOVE_TARGET_NAME
    staged.mkdir(parents=True)
    st = os.lstat(staged)
    find_calls: list[str | None] = []
    open_calls: list[tuple[object, int, int | None]] = []
    real_open = os.open

    def recording_open(path: object, flags: int, *args: object, **kwargs: object) -> int:
        open_calls.append((path, flags, kwargs.get("dir_fd")))  # type: ignore[arg-type]
        return real_open(path, flags, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(rules, "_open_exact_project_dir_fd", lambda root, name: (None, None))
    monkeypatch.setattr(
        rules,
        "_find_pending_removals",
        lambda name: find_calls.append(name) or [(stage_dir, "app", st.st_dev, st.st_ino)],
    )
    monkeypatch.setattr(rules.os, "open", recording_open)

    parent_fd, stage_fd, dir_fd, target = rules._open_project_dir_fd(tmp_path, "app")
    try:
        assert find_calls == ["app"]
        assert open_calls == [
            (tmp_path, os.O_RDONLY | os.O_DIRECTORY, None),
            (
                stage_dir.name,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                parent_fd,
            ),
            (
                rules._REMOVE_TARGET_NAME,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                stage_fd,
            ),
        ]
        assert target == rules.ProjectTarget(
            name="app",
            path=tmp_path / "app",
            dev=st.st_dev,
            ino=st.st_ino,
            _parent_fd=parent_fd,
            _dir_fd=dir_fd,
            _stage_name=stage_dir.name,
        )
    finally:
        rules._close_fd(dir_fd)
        rules._close_fd(stage_fd)
        rules._close_fd(parent_fd)


@pytest.mark.parametrize("bad_field", ["dev", "ino"])
def test_open_project_dir_fd_pending_rejects_mismatched_identity(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, bad_field: str
) -> None:
    stage_dir = tmp_path / ".gdiff-remove-stage"
    staged = stage_dir / rules._REMOVE_TARGET_NAME
    staged.mkdir(parents=True)
    st = os.lstat(staged)
    meta_dev = st.st_dev + (1 if bad_field == "dev" else 0)
    meta_ino = st.st_ino + (1 if bad_field == "ino" else 0)
    monkeypatch.setattr(rules, "_open_exact_project_dir_fd", lambda root, name: (None, None))
    monkeypatch.setattr(
        rules,
        "_find_pending_removals",
        lambda name: [(stage_dir, "app", meta_dev, meta_ino)],
    )

    parent_fd, stage_fd, dir_fd, target = rules._open_project_dir_fd(tmp_path, "app")
    try:
        assert parent_fd is not None
        assert stage_fd is not None
        assert dir_fd is not None
        assert target is None
    finally:
        rules._close_fd(dir_fd)
        rules._close_fd(stage_fd)
        rules._close_fd(parent_fd)


def test_open_project_dir_fd_requires_both_exact_fds(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(rules, "_open_exact_project_dir_fd", lambda root, name: (10, None))
    monkeypatch.setattr(rules, "_find_pending_removals", lambda name: [])

    assert rules._open_project_dir_fd(tmp_path, "app") == (None, None, None, None)


def test_open_project_dir_fd_pending_find_filters_by_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[str | None] = []
    monkeypatch.setattr(rules, "_open_exact_project_dir_fd", lambda root, name: (None, None))
    monkeypatch.setattr(
        rules,
        "_find_pending_removals",
        lambda name: seen.append(name) or [],
    )

    assert rules._open_project_dir_fd(tmp_path, "app") == (None, None, None, None)
    assert seen == ["app"]


def test_open_project_dir_fd_pending_open_error_returns_defaults(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stage_dir = tmp_path / ".gdiff-remove-stage"
    monkeypatch.setattr(rules, "_open_exact_project_dir_fd", lambda root, name: (None, None))
    monkeypatch.setattr(
        rules,
        "_find_pending_removals",
        lambda name: [(stage_dir, "app", 1, 2)],
    )
    monkeypatch.setattr(rules.os, "open", lambda *a, **k: (_ for _ in ()).throw(OSError("denied")))

    assert rules._open_project_dir_fd(tmp_path, "app") == (None, None, None, None)


def test_open_project_dir_fd_pending_identity_mismatch_not_none(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stage_dir = tmp_path / ".gdiff-remove-stage"
    staged = stage_dir / rules._REMOVE_TARGET_NAME
    staged.mkdir(parents=True)
    st = os.lstat(staged)
    monkeypatch.setattr(rules, "_open_exact_project_dir_fd", lambda root, name: (None, None))
    monkeypatch.setattr(
        rules,
        "_find_pending_removals",
        lambda name: [(stage_dir, "app", st.st_dev, st.st_ino)],
    )

    parent_fd, stage_fd, dir_fd, target = rules._open_project_dir_fd(tmp_path, "app")
    try:
        assert target is not None
        assert target.name == "app"
    finally:
        rules._close_fd(dir_fd)
        rules._close_fd(stage_fd)
        rules._close_fd(parent_fd)
