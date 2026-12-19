from __future__ import annotations

import errno
import os
import stat
from pathlib import Path
from types import SimpleNamespace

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


def test_is_dir_and_is_file_return_false_when_missing(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    not_a_dir = tmp_path / "file"
    not_a_dir.write_text("x")

    assert rules._is_dir(missing) is False
    assert rules._is_dir(not_a_dir / "child") is False
    assert rules._is_real_dir(missing) is False
    assert rules._is_real_dir(not_a_dir / "child") is False
    assert rules._is_file(missing) is False
    assert rules._is_file(not_a_dir / "child") is False


def test_is_real_dir_and_is_file_do_not_follow_symlinks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[Path, object]] = []
    real_stat = Path.stat

    def record_stat(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        calls.append((self, follow_symlinks))
        return real_stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", record_stat)

    directory = tmp_path / "dir"
    directory.mkdir()
    file_path = tmp_path / "file.txt"
    file_path.write_text("x")

    assert rules._is_real_dir(directory) is True
    assert rules._is_file(file_path) is True
    assert calls == [(directory, False), (file_path, False)]
    assert all(follow is False for _, follow in calls)


def test_project_selection_rejects_symlinked_project_dir_and_rule(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clear_config_environment(monkeypatch, tmp_path / "home")
    config = tmp_path / "config"
    real_projects = tmp_path / "real-projects"
    real_projects.mkdir()
    linked_root = config / rules.PROJECTS_DIRNAME
    config.mkdir()
    linked_root.symlink_to(real_projects)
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


# _write_project_rule_by_fd


@_REQUIRES_DIR_FD
def test_write_project_rule_by_fd_overwrites_atomically(tmp_path: Path) -> None:
    target = tmp_path / rules.RULE_FILENAME
    target.write_bytes(b"old rule")

    result = rules._write_project_rule_by_fd(target, b"new rule", overwrite=True)

    assert result == target
    assert target.read_bytes() == b"new rule"
    assert [p.name for p in tmp_path.iterdir()] == [rules.RULE_FILENAME]


@_REQUIRES_DIR_FD
def test_write_project_rule_by_fd_creates_exclusively_and_cleans_temp(tmp_path: Path) -> None:
    target = tmp_path / rules.RULE_FILENAME

    result = rules._write_project_rule_by_fd(target, b"fresh rule", overwrite=False)

    assert result == target
    assert target.read_bytes() == b"fresh rule"
    assert [p.name for p in tmp_path.iterdir()] == [rules.RULE_FILENAME]

    with pytest.raises(FileExistsError):
        rules._write_project_rule_by_fd(target, b"other", overwrite=False)

    assert target.read_bytes() == b"fresh rule"
    assert [p.name for p in tmp_path.iterdir()] == [rules.RULE_FILENAME]


@_REQUIRES_DIR_FD
def test_write_project_rule_by_fd_wraps_errors_and_cleans_up(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    unlinked: list[tuple[str | Path, int | None]] = []
    closed: list[int | None] = []
    monkeypatch.setattr(
        rules, "_unlink_quietly", lambda path, *, dir_fd=None: unlinked.append((path, dir_fd))
    )
    monkeypatch.setattr(rules, "_close_fd", closed.append)
    monkeypatch.setattr(rules.os, "open", lambda path, flags: 10)
    monkeypatch.setattr(rules, "_write_temp_rule_fd", lambda dir_fd, content: "tmp-name")
    monkeypatch.setattr(
        rules.os,
        "replace",
        lambda *a, **k: (_ for _ in ()).throw(FileExistsError("exists")),
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._write_project_rule_by_fd(target, b"data", overwrite=True)

    assert str(excinfo.value) == f"Cannot write {target}: file already exists"
    assert unlinked == [("tmp-name", 10)]
    assert closed == [10]

    unlinked.clear()
    closed.clear()
    monkeypatch.setattr(
        rules.os,
        "replace",
        lambda *a, **k: (_ for _ in ()).throw(OSError("boom")),
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._write_project_rule_by_fd(target, b"data", overwrite=True)

    assert str(excinfo.value) == f"Cannot write {target}: boom"
    assert unlinked == [("tmp-name", 10)]
    assert closed == [10]


@_REQUIRES_DIR_FD
def test_write_project_rule_by_fd_does_not_unlink_when_temp_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    unlinked: list[object] = []
    closed: list[int | None] = []
    monkeypatch.setattr(
        rules, "_unlink_quietly", lambda path, *, dir_fd=None: unlinked.append((path, dir_fd))
    )
    monkeypatch.setattr(rules, "_close_fd", closed.append)
    monkeypatch.setattr(rules.os, "open", lambda path, flags: 10)
    monkeypatch.setattr(
        rules, "_write_temp_rule_fd", lambda *a, **k: (_ for _ in ()).throw(OSError("full"))
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._write_project_rule_by_fd(target, b"data", overwrite=True)

    assert str(excinfo.value) == f"Cannot write {target}: full"
    assert unlinked == []
    assert closed == [10]


@_REQUIRES_DIR_FD
def test_write_project_rule_by_fd_closes_none_when_open_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    unlinked: list[object] = []
    closed: list[int | None] = []
    monkeypatch.setattr(
        rules, "_unlink_quietly", lambda path, *, dir_fd=None: unlinked.append((path, dir_fd))
    )
    monkeypatch.setattr(rules, "_close_fd", closed.append)
    monkeypatch.setattr(
        rules.os, "open", lambda path, flags: (_ for _ in ()).throw(OSError("no dir"))
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._write_project_rule_by_fd(target, b"data", overwrite=True)

    assert str(excinfo.value) == f"Cannot write {target}: no dir"
    assert unlinked == []
    assert closed == [None]


@_REQUIRES_DIR_FD
def test_write_project_rule_by_fd_does_not_unlink_after_replace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    unlinked: list[object] = []
    closed: list[int | None] = []
    monkeypatch.setattr(
        rules, "_unlink_quietly", lambda path, *, dir_fd=None: unlinked.append((path, dir_fd))
    )
    monkeypatch.setattr(rules, "_close_fd", closed.append)
    monkeypatch.setattr(rules.os, "open", lambda path, flags: 10)
    monkeypatch.setattr(rules, "_write_temp_rule_fd", lambda dir_fd, content: "tmp-name")
    monkeypatch.setattr(rules.os, "replace", lambda *a, **k: None)

    assert rules._write_project_rule_by_fd(target, b"data", overwrite=True) == target
    assert unlinked == []
    assert closed == [10]


@_REQUIRES_DIR_FD
def test_write_project_rule_by_fd_opens_dir_with_odirectory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    seen_open: list[tuple[Path, int]] = []
    seen_write: list[tuple[int, bytes]] = []
    seen_replace: list[tuple[str, str, int | None, int | None]] = []
    real_open = os.open

    def fake_open(path: object, flags: int, *args: object, **kwargs: object) -> int:
        if path == target.parent:
            seen_open.append((path, flags))
            return 10
        return real_open(path, flags, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(rules.os, "open", fake_open)
    monkeypatch.setattr(
        rules,
        "_write_temp_rule_fd",
        lambda dir_fd, content: seen_write.append((dir_fd, content)) or "tmp-name",
    )
    monkeypatch.setattr(
        rules.os,
        "replace",
        lambda src, dst, *, src_dir_fd=None, dst_dir_fd=None: seen_replace.append(
            (src, dst, src_dir_fd, dst_dir_fd)
        ),
    )
    monkeypatch.setattr(rules, "_close_fd", lambda fd: None)

    assert rules._write_project_rule_by_fd(target, b"data", overwrite=True) == target
    assert seen_open == [(target.parent, os.O_RDONLY | os.O_DIRECTORY)]
    assert seen_write == [(10, b"data")]
    assert seen_replace == [("tmp-name", rules.RULE_FILENAME, 10, 10)]


@_REQUIRES_DIR_FD
@pytest.mark.parametrize("err", [errno.EPERM, errno.EOPNOTSUPP, errno.ENOSYS, errno.EINVAL])
def test_write_project_rule_by_fd_falls_back_when_hard_links_unsupported(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, err: int
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    monkeypatch.setattr(
        rules.os,
        "link",
        lambda *a, **k: (_ for _ in ()).throw(OSError(err, os.strerror(err))),
    )

    result = rules._write_project_rule_by_fd(target, b"fresh rule", overwrite=False)

    assert result == target
    assert target.read_bytes() == b"fresh rule"
    assert [p.name for p in tmp_path.iterdir()] == [rules.RULE_FILENAME]

    with pytest.raises(FileExistsError):
        rules._write_project_rule_by_fd(target, b"other", overwrite=False)

    assert target.read_bytes() == b"fresh rule"
    assert [p.name for p in tmp_path.iterdir()] == [rules.RULE_FILENAME]


@_REQUIRES_DIR_FD
def test_write_project_rule_by_fd_passes_dir_fd_and_content_to_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    calls: list[tuple[int, bytes]] = []
    monkeypatch.setattr(rules.os, "open", lambda path, flags: 10)
    monkeypatch.setattr(rules, "_write_temp_rule_fd", lambda dir_fd, content: "tmp-name")
    monkeypatch.setattr(
        rules.os,
        "link",
        lambda *a, **k: (_ for _ in ()).throw(OSError(errno.EPERM, os.strerror(errno.EPERM))),
    )
    monkeypatch.setattr(
        rules, "_write_rule_exclusive_fd", lambda dir_fd, content: calls.append((dir_fd, content))
    )
    monkeypatch.setattr(rules, "_unlink_quietly", lambda path, *, dir_fd=None: None)
    monkeypatch.setattr(rules, "_close_fd", lambda fd: None)

    assert rules._write_project_rule_by_fd(target, b"data", overwrite=False) == target
    assert calls == [(10, b"data")]


@_REQUIRES_DIR_FD
def test_write_project_rule_by_fd_does_not_fall_back_on_unrelated_link_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    monkeypatch.setattr(
        rules.os,
        "link",
        lambda *a, **k: (_ for _ in ()).throw(OSError(errno.EIO, "link boom")),
    )
    monkeypatch.setattr(
        rules,
        "_write_rule_exclusive_fd",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not fall back")),
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._write_project_rule_by_fd(target, b"fresh rule", overwrite=False)

    assert "link boom" in str(excinfo.value)
    assert list(tmp_path.iterdir()) == []


# _write_project_rule_by_path


def test_write_project_rule_by_path_overwrites_atomically(tmp_path: Path) -> None:
    target = tmp_path / rules.RULE_FILENAME
    target.write_bytes(b"old rule")

    result = rules._write_project_rule_by_path(target, b"new rule", overwrite=True)

    assert result == target
    assert target.read_bytes() == b"new rule"
    assert [p.name for p in tmp_path.iterdir()] == [rules.RULE_FILENAME]


def test_write_project_rule_by_path_creates_exclusively_and_cleans_temp(tmp_path: Path) -> None:
    target = tmp_path / rules.RULE_FILENAME

    result = rules._write_project_rule_by_path(target, b"fresh rule", overwrite=False)

    assert result == target
    assert target.read_bytes() == b"fresh rule"
    assert [p.name for p in tmp_path.iterdir()] == [rules.RULE_FILENAME]

    with pytest.raises(FileExistsError):
        rules._write_project_rule_by_path(target, b"other", overwrite=False)

    assert target.read_bytes() == b"fresh rule"
    assert [p.name for p in tmp_path.iterdir()] == [rules.RULE_FILENAME]


def test_write_project_rule_by_path_wraps_errors_and_cleans_up(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    tmp_file = tmp_path / "tmp-rule"
    unlinked: list[Path] = []
    monkeypatch.setattr(rules, "_unlink_quietly", unlinked.append)
    monkeypatch.setattr(rules, "_write_temp_rule_path", lambda directory, content: tmp_file)
    monkeypatch.setattr(
        rules.os,
        "replace",
        lambda *a, **k: (_ for _ in ()).throw(FileExistsError("exists")),
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._write_project_rule_by_path(target, b"data", overwrite=True)

    assert str(excinfo.value) == f"Cannot write {target}: file already exists"
    assert unlinked == [tmp_file]

    unlinked.clear()
    monkeypatch.setattr(
        rules.os,
        "replace",
        lambda *a, **k: (_ for _ in ()).throw(OSError("boom")),
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._write_project_rule_by_path(target, b"data", overwrite=True)

    assert str(excinfo.value) == f"Cannot write {target}: boom"
    assert unlinked == [tmp_file]


def test_write_project_rule_by_path_does_not_unlink_when_temp_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    unlinked: list[Path] = []
    monkeypatch.setattr(rules, "_unlink_quietly", unlinked.append)
    monkeypatch.setattr(
        rules, "_write_temp_rule_path", lambda *a, **k: (_ for _ in ()).throw(OSError("full"))
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._write_project_rule_by_path(target, b"data", overwrite=True)

    assert str(excinfo.value) == f"Cannot write {target}: full"
    assert unlinked == []


def test_write_project_rule_by_path_does_not_unlink_after_replace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    tmp_file = tmp_path / "tmp-rule"
    unlinked: list[Path] = []
    monkeypatch.setattr(rules, "_unlink_quietly", unlinked.append)
    monkeypatch.setattr(rules, "_write_temp_rule_path", lambda directory, content: tmp_file)
    monkeypatch.setattr(rules.os, "replace", lambda *a, **k: None)

    assert rules._write_project_rule_by_path(target, b"data", overwrite=True) == target
    assert unlinked == []


@pytest.mark.parametrize("err", [errno.EPERM, errno.EOPNOTSUPP, errno.ENOSYS, errno.EINVAL])
def test_write_project_rule_by_path_falls_back_when_hard_links_unsupported(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, err: int
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    monkeypatch.setattr(
        rules.os,
        "link",
        lambda *a, **k: (_ for _ in ()).throw(OSError(err, os.strerror(err))),
    )

    result = rules._write_project_rule_by_path(target, b"fresh rule", overwrite=False)

    assert result == target
    assert target.read_bytes() == b"fresh rule"
    assert [p.name for p in tmp_path.iterdir()] == [rules.RULE_FILENAME]

    with pytest.raises(FileExistsError):
        rules._write_project_rule_by_path(target, b"other", overwrite=False)

    assert target.read_bytes() == b"fresh rule"
    assert [p.name for p in tmp_path.iterdir()] == [rules.RULE_FILENAME]


def test_write_project_rule_by_path_passes_target_and_content_to_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    calls: list[tuple[Path, bytes]] = []
    monkeypatch.setattr(rules, "_write_temp_rule_path", lambda directory, content: tmp_path / "t")
    monkeypatch.setattr(
        rules.os,
        "link",
        lambda *a, **k: (_ for _ in ()).throw(OSError(errno.EPERM, os.strerror(errno.EPERM))),
    )
    monkeypatch.setattr(
        rules, "_write_rule_exclusive_path", lambda path, content: calls.append((path, content))
    )
    monkeypatch.setattr(rules, "_unlink_quietly", lambda path: None)

    assert rules._write_project_rule_by_path(target, b"data", overwrite=False) == target
    assert calls == [(target, b"data")]


def test_write_project_rule_by_path_does_not_fall_back_on_unrelated_link_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    monkeypatch.setattr(
        rules.os,
        "link",
        lambda *a, **k: (_ for _ in ()).throw(OSError(errno.EIO, "link boom")),
    )
    monkeypatch.setattr(
        rules,
        "_write_rule_exclusive_path",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not fall back")),
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._write_project_rule_by_path(target, b"fresh rule", overwrite=False)

    assert "link boom" in str(excinfo.value)
    assert list(tmp_path.iterdir()) == []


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


@_REQUIRES_DIR_FD
def test_reset_project_rule_by_fd_overwrites_and_truncates(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    rule_path = tmp_path / rules.PROJECTS_DIRNAME / "app" / rules.RULE_FILENAME
    rule_path.parent.mkdir(parents=True)
    rule_path.write_bytes(b"a much longer previous rule content")

    with rules.open_project_rule("app") as target:
        assert target is not None
        assert target._parent_fd is not None
        assert target._dir_fd is not None
        assert target._file_fd is not None
        result = rules._reset_project_rule_by_fd("app", target, b"short")

    assert result == rule_path
    assert rule_path.read_bytes() == b"short"


@_REQUIRES_DIR_FD
def test_reset_project_rule_by_fd_writes_fsyncs_and_replaces_atomically(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    rule_path = tmp_path / rules.PROJECTS_DIRNAME / "app" / rules.RULE_FILENAME
    rule_path.parent.mkdir(parents=True)
    rule_path.write_bytes(b"old")
    events: list[str] = []
    real_write_all = rules._write_all
    real_fsync = os.fsync
    real_replace = os.replace

    def record_write_all(fd: int, data: bytes) -> None:
        events.append("write")
        real_write_all(fd, data)

    def record_fsync(fd: int) -> None:
        events.append("fsync")
        real_fsync(fd)

    def record_replace(
        src: str, dst: str, *, src_dir_fd: int | None = None, dst_dir_fd: int | None = None
    ) -> None:
        events.append("replace")
        real_replace(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)

    monkeypatch.setattr(rules, "_write_all", record_write_all)
    monkeypatch.setattr(rules.os, "fsync", record_fsync)
    monkeypatch.setattr(rules.os, "replace", record_replace)

    with rules.open_project_rule("app") as target:
        assert target is not None
        original_ino = target.ino
        rules._reset_project_rule_by_fd("app", target, b"new")

    assert events == ["write", "fsync", "replace"]
    assert rule_path.read_bytes() == b"new"
    assert rule_path.stat().st_ino != original_ino
    assert [p.name for p in rule_path.parent.iterdir()] == [rules.RULE_FILENAME]


def test_reset_project_rule_by_fd_requires_both_fds(tmp_path: Path) -> None:
    expected = rules.ProjectTarget(
        name="app",
        path=tmp_path / "rule.txt",
        dev=1,
        ino=2,
        _parent_fd=10,
        _dir_fd=None,
    )
    with pytest.raises(AssertionError):
        rules._reset_project_rule_by_fd("app", expected, b"data")


def test_reset_project_rule_by_fd_passes_name_to_stat_rule_entry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[tuple[str, rules.ProjectTarget]] = []
    expected = rules.ProjectTarget(
        name="app",
        path=tmp_path / "rule.txt",
        dev=1,
        ino=2,
        dir_dev=3,
        dir_ino=4,
        _parent_fd=10,
        _dir_fd=11,
        _file_fd=12,
    )
    monkeypatch.setattr(rules, "_verify_projects_root_matches", lambda *a, **k: None)
    monkeypatch.setattr(rules, "_verify_dir_entry_matches", lambda *a, **k: None)

    def fake_stat(name: str, target: rules.ProjectTarget) -> os.stat_result:
        seen.append((name, target))
        raise GdiffError("stop")

    monkeypatch.setattr(rules, "_stat_rule_entry", fake_stat)

    with pytest.raises(GdiffError, match="stop"):
        rules._reset_project_rule_by_fd("app", expected, b"data")

    assert seen == [("app", expected)]


def test_reset_project_rule_by_fd_verifies_root_and_dir_with_rule_true(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[tuple[object, ...]] = []
    expected = rules.ProjectTarget(
        name="app",
        path=tmp_path / "rule.txt",
        dev=1,
        ino=2,
        dir_dev=3,
        dir_ino=4,
        _parent_fd=10,
        _dir_fd=11,
        _file_fd=12,
    )

    def record_root(name: str, parent_fd: int, *, rule: bool) -> None:
        seen.append(("root", name, parent_fd, rule))

    def record_dir(
        name: str,
        parent_fd: int,
        dev: int | None,
        ino: int | None,
        *,
        rule: bool,
    ) -> None:
        seen.append(("dir", name, parent_fd, dev, ino, rule))
        raise GdiffError("stop")

    monkeypatch.setattr(rules, "_verify_projects_root_matches", record_root)
    monkeypatch.setattr(rules, "_verify_dir_entry_matches", record_dir)

    with pytest.raises(GdiffError, match="stop"):
        rules._reset_project_rule_by_fd("app", expected, b"data")

    assert seen == [
        ("root", "app", 10, True),
        ("dir", "app", 10, 3, 4, True),
    ]


@pytest.mark.parametrize(
    ("mode", "dev", "ino", "nlink"),
    [
        (stat.S_IFDIR | 0o755, 1, 2, 1),
        (stat.S_IFREG | 0o644, 9, 2, 1),
        (stat.S_IFREG | 0o644, 1, 9, 1),
        (stat.S_IFREG | 0o644, 1, 2, 0),
    ],
)
def test_reset_project_rule_by_fd_rejects_changed_or_unlinked_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    mode: int,
    dev: int,
    ino: int,
    nlink: int,
) -> None:
    expected = rules.ProjectTarget(
        name="app",
        path=tmp_path / "rule.txt",
        dev=1,
        ino=2,
        dir_dev=3,
        dir_ino=4,
        _parent_fd=10,
        _dir_fd=11,
        _file_fd=12,
    )
    monkeypatch.setattr(rules, "_verify_projects_root_matches", lambda *a, **k: None)
    monkeypatch.setattr(rules, "_verify_dir_entry_matches", lambda *a, **k: None)
    monkeypatch.setattr(
        rules.os,
        "stat",
        lambda path, *, dir_fd, follow_symlinks: SimpleNamespace(
            st_mode=mode, st_dev=dev, st_ino=ino, st_nlink=nlink
        ),
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._reset_project_rule_by_fd("app", expected, b"data")

    assert str(excinfo.value) == "Project rule for 'app' changed while waiting for confirmation."


@_REQUIRES_DIR_FD
def test_reset_project_rule_by_fd_preserves_live_rule_on_write_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    rule_path = tmp_path / rules.PROJECTS_DIRNAME / "app" / rules.RULE_FILENAME
    rule_path.parent.mkdir(parents=True)
    rule_path.write_bytes(b"original content")

    def fail_write(fd: int, data: bytes) -> None:
        os.write(fd, data[:3])
        raise OSError("io")

    monkeypatch.setattr(rules, "_write_all", fail_write)

    with rules.open_project_rule("app") as target:
        assert target is not None
        with pytest.raises(GdiffError) as excinfo:
            rules._reset_project_rule_by_fd("app", target, b"replacement")

    assert str(excinfo.value) == f"Cannot write {rule_path}: io"
    assert rule_path.read_bytes() == b"original content"
    assert [p.name for p in rule_path.parent.iterdir()] == [rules.RULE_FILENAME]


def test_reset_project_rule_by_fd_revalidates_and_preserves_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = rules.ProjectTarget(
        name="app",
        path=tmp_path / "rule.txt",
        dev=1,
        ino=2,
        dir_dev=3,
        dir_ino=4,
        _parent_fd=10,
        _dir_fd=11,
        _file_fd=12,
    )
    events: list[tuple[object, ...]] = []
    unlinked: list[tuple[str | Path, int | None]] = []

    monkeypatch.setattr(
        rules,
        "_verify_projects_root_matches",
        lambda name, parent_fd, *, rule: events.append(("root", name, parent_fd, rule)),
    )
    monkeypatch.setattr(
        rules,
        "_verify_dir_entry_matches",
        lambda name, parent_fd, dev, ino, *, rule: events.append(
            ("dir", name, parent_fd, dev, ino, rule)
        ),
    )
    monkeypatch.setattr(
        rules,
        "_stat_rule_entry",
        lambda name, target: (
            events.append(("stat", name, target))
            or SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_dev=1, st_ino=2, st_nlink=1)
        ),
    )
    monkeypatch.setattr(
        rules,
        "_write_temp_rule_fd",
        lambda dir_fd, content, *, mode=0o666: (
            events.append(("write", dir_fd, content, mode)) or "tmp-name"
        ),
    )
    monkeypatch.setattr(
        rules, "_unlink_quietly", lambda path, *, dir_fd=None: unlinked.append((path, dir_fd))
    )
    monkeypatch.setattr(rules.os, "replace", lambda *a, **k: None)

    assert rules._reset_project_rule_by_fd("app", expected, b"new") == expected.path
    assert events == [
        ("root", "app", 10, True),
        ("dir", "app", 10, 3, 4, True),
        ("stat", "app", expected),
        ("write", 11, b"new", 0o600),
        ("root", "app", 10, True),
        ("dir", "app", 10, 3, 4, True),
        ("stat", "app", expected),
    ]
    assert unlinked == []


def test_reset_project_rule_by_fd_cleanup_behavior_on_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = rules.ProjectTarget(
        name="app",
        path=tmp_path / "rule.txt",
        dev=1,
        ino=2,
        dir_dev=3,
        dir_ino=4,
        _parent_fd=10,
        _dir_fd=11,
        _file_fd=12,
    )
    unlinked: list[tuple[str | Path, int | None]] = []
    monkeypatch.setattr(rules, "_verify_projects_root_matches", lambda *a, **k: None)
    monkeypatch.setattr(rules, "_verify_dir_entry_matches", lambda *a, **k: None)
    monkeypatch.setattr(
        rules,
        "_stat_rule_entry",
        lambda name, target: SimpleNamespace(st_mode=stat.S_IFREG | 0o644),
    )
    monkeypatch.setattr(
        rules, "_unlink_quietly", lambda path, *, dir_fd=None: unlinked.append((path, dir_fd))
    )

    monkeypatch.setattr(
        rules, "_write_temp_rule_fd", lambda *a, **k: (_ for _ in ()).throw(OSError("full"))
    )
    with pytest.raises(GdiffError):
        rules._reset_project_rule_by_fd("app", expected, b"new")
    assert unlinked == []

    monkeypatch.setattr(rules, "_write_temp_rule_fd", lambda *a, **k: "tmp-name")
    monkeypatch.setattr(rules.os, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError("busy")))
    with pytest.raises(GdiffError):
        rules._reset_project_rule_by_fd("app", expected, b"new")
    assert unlinked == [("tmp-name", 11)]


# _stat_rule_entry


def test_stat_rule_entry_uses_nofollow_and_dir_fd(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[tuple[str, int, bool]] = []
    expected = rules.ProjectTarget(name="app", path=tmp_path / "rule.txt", dev=1, ino=2, _dir_fd=7)
    st = SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_dev=1, st_ino=2, st_nlink=1)

    def fake_stat(path: str, *, dir_fd: int, follow_symlinks: bool) -> object:
        seen.append((path, dir_fd, follow_symlinks))
        return st

    monkeypatch.setattr(rules.os, "stat", fake_stat)

    assert rules._stat_rule_entry("app", expected) is st
    assert seen == [(rules.RULE_FILENAME, 7, False)]


def test_stat_rule_entry_raises_missing_on_file_not_found(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = rules.ProjectTarget(name="app", path=tmp_path / "rule.txt", dev=1, ino=2, _dir_fd=7)
    monkeypatch.setattr(
        rules.os,
        "stat",
        lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("gone")),
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._stat_rule_entry("app", expected)

    assert str(excinfo.value) == "Project rule for 'app' no longer exists."
    assert excinfo.value.hint == "Run 'gdiff project create' to create one."


@pytest.mark.parametrize("code", [errno.ELOOP, errno.EISDIR, errno.ENOTDIR])
def test_stat_rule_entry_raises_changed_on_structural_errno(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, code: int
) -> None:
    expected = rules.ProjectTarget(name="app", path=tmp_path / "rule.txt", dev=1, ino=2, _dir_fd=7)
    monkeypatch.setattr(
        rules.os,
        "stat",
        lambda *a, **k: (_ for _ in ()).throw(OSError(code, "bad")),
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._stat_rule_entry("app", expected)

    assert str(excinfo.value) == "Project rule for 'app' changed while waiting for confirmation."


def test_stat_rule_entry_wraps_other_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rule_path = tmp_path / "rule.txt"
    expected = rules.ProjectTarget(name="app", path=rule_path, dev=1, ino=2, _dir_fd=7)
    monkeypatch.setattr(
        rules.os,
        "stat",
        lambda *a, **k: (_ for _ in ()).throw(OSError(errno.EACCES, "denied")),
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._stat_rule_entry("app", expected)

    assert str(excinfo.value) == f"Cannot write {rule_path}: [Errno {errno.EACCES}] denied"


@pytest.mark.parametrize(
    ("mode", "dev", "ino", "nlink"),
    [
        (stat.S_IFDIR | 0o755, 1, 2, 1),
        (stat.S_IFREG | 0o644, 9, 2, 1),
        (stat.S_IFREG | 0o644, 1, 9, 1),
        (stat.S_IFREG | 0o644, 1, 2, 0),
    ],
)
def test_stat_rule_entry_rejects_mismatch_or_unlinked(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    mode: int,
    dev: int,
    ino: int,
    nlink: int,
) -> None:
    expected = rules.ProjectTarget(name="app", path=tmp_path / "rule.txt", dev=1, ino=2, _dir_fd=7)
    monkeypatch.setattr(
        rules.os,
        "stat",
        lambda path, *, dir_fd, follow_symlinks: SimpleNamespace(
            st_mode=mode, st_dev=dev, st_ino=ino, st_nlink=nlink
        ),
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._stat_rule_entry("app", expected)

    assert str(excinfo.value) == "Project rule for 'app' changed while waiting for confirmation."


# _reset_project_rule_by_path


def test_reset_project_rule_by_path_overwrites_and_truncates(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(rules, "_SUPPORTS_DIR_FD", False)
    rule_path = tmp_path / rules.PROJECTS_DIRNAME / "app" / rules.RULE_FILENAME
    rule_path.parent.mkdir(parents=True)
    rule_path.write_bytes(b"a much longer previous rule content")

    with rules.open_project_rule("app") as target:
        assert target is not None
        original_ino = target.ino
        result = rules._reset_project_rule_by_path("app", target, b"short")
        assert result == rule_path
        assert rule_path.read_bytes() == b"short"
        assert rule_path.stat().st_ino != original_ino

    with rules.open_project_rule("app") as target:
        assert target is not None
        rules._reset_project_rule_by_path("app", target, b"")
        assert rule_path.read_bytes() == b""
    assert [p.name for p in rule_path.parent.iterdir()] == [rules.RULE_FILENAME]


def test_reset_project_rule_by_path_fails_when_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    expected = rules.ProjectTarget(
        name="app", path=tmp_path / "rule.txt", dev=1, ino=2, dir_dev=3, dir_ino=4
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._reset_project_rule_by_path("app", expected, b"data")

    assert str(excinfo.value) == "Project rule for 'app' no longer exists."
    assert excinfo.value.hint == "Run 'gdiff project create' to create one."


def test_reset_project_rule_by_path_handles_lstat_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    rule_path = tmp_path / rules.PROJECTS_DIRNAME / "app" / rules.RULE_FILENAME
    rule_path.parent.mkdir(parents=True)
    rule_path.write_bytes(b"old")
    expected = rules.ProjectTarget(name="app", path=rule_path, dev=1, ino=2, dir_dev=3, dir_ino=4)

    real_lstat = os.lstat

    def raise_not_found(path: Path) -> object:
        if path in (rule_path, rule_path.parent):
            raise FileNotFoundError("gone")
        return real_lstat(path)

    monkeypatch.setattr(rules.os, "lstat", raise_not_found)
    with pytest.raises(GdiffError) as excinfo:
        rules._reset_project_rule_by_path("app", expected, b"data")
    assert str(excinfo.value) == "Project rule for 'app' no longer exists."

    def raise_oserror(path: Path) -> object:
        if path in (rule_path, rule_path.parent):
            raise OSError("boom")
        return real_lstat(path)

    monkeypatch.setattr(rules.os, "lstat", raise_oserror)
    with pytest.raises(GdiffError) as excinfo:
        rules._reset_project_rule_by_path("app", expected, b"data")
    assert str(excinfo.value) == f"Cannot write {rule_path}: boom"


@pytest.mark.parametrize(
    ("dir_mode", "dir_dev", "dir_ino", "file_mode", "file_dev", "file_ino"),
    [
        (stat.S_IFLNK | 0o777, 10, 20, stat.S_IFREG | 0o644, 1, 2),
        (stat.S_IFDIR | 0o755, 99, 20, stat.S_IFREG | 0o644, 1, 2),
        (stat.S_IFDIR | 0o755, 10, 99, stat.S_IFREG | 0o644, 1, 2),
        (stat.S_IFDIR | 0o755, 10, 20, stat.S_IFLNK | 0o777, 1, 2),
        (stat.S_IFDIR | 0o755, 10, 20, stat.S_IFREG | 0o644, 9, 2),
        (stat.S_IFDIR | 0o755, 10, 20, stat.S_IFREG | 0o644, 1, 9),
    ],
)
def test_reset_project_rule_by_path_rejects_changed_dir_or_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    dir_mode: int,
    dir_dev: int,
    dir_ino: int,
    file_mode: int,
    file_dev: int,
    file_ino: int,
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    rule_path = tmp_path / rules.PROJECTS_DIRNAME / "app" / rules.RULE_FILENAME
    rule_path.parent.mkdir(parents=True)
    rule_path.write_bytes(b"old")
    expected = rules.ProjectTarget(name="app", path=rule_path, dev=1, ino=2, dir_dev=10, dir_ino=20)

    real_lstat = os.lstat

    def fake_lstat(path: Path) -> object:
        if path == rule_path.parent:
            return SimpleNamespace(st_mode=dir_mode, st_dev=dir_dev, st_ino=dir_ino)
        if path == rule_path:
            return SimpleNamespace(st_mode=file_mode, st_dev=file_dev, st_ino=file_ino)
        return real_lstat(path)

    monkeypatch.setattr(rules.os, "lstat", fake_lstat)

    with pytest.raises(GdiffError) as excinfo:
        rules._reset_project_rule_by_path("app", expected, b"data")

    assert str(excinfo.value) == "Project rule for 'app' changed while waiting for confirmation."


def test_reset_project_rule_by_path_rejects_dir_mismatch_even_when_file_matches(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(rules, "_SUPPORTS_DIR_FD", False)
    rule_path = tmp_path / rules.PROJECTS_DIRNAME / "app" / rules.RULE_FILENAME
    rule_path.parent.mkdir(parents=True)
    rule_path.write_bytes(b"original")
    file_stat = os.lstat(rule_path)
    dir_stat = os.lstat(rule_path.parent)
    expected = rules.ProjectTarget(
        name="app",
        path=rule_path,
        dev=file_stat.st_dev,
        ino=file_stat.st_ino,
        dir_dev=dir_stat.st_dev,
        dir_ino=dir_stat.st_ino + 1,
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._reset_project_rule_by_path("app", expected, b"new")

    assert str(excinfo.value) == "Project rule for 'app' changed while waiting for confirmation."
    assert rule_path.read_bytes() == b"original"


def test_reset_project_rule_by_path_rejects_non_dir_parent_even_when_file_matches(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(rules, "_SUPPORTS_DIR_FD", False)
    rule_path = tmp_path / rules.PROJECTS_DIRNAME / "app" / rules.RULE_FILENAME
    rule_path.parent.mkdir(parents=True)
    rule_path.write_bytes(b"original")
    file_stat = os.lstat(rule_path)
    dir_stat = os.lstat(rule_path.parent)
    expected = rules.ProjectTarget(
        name="app",
        path=rule_path,
        dev=file_stat.st_dev,
        ino=file_stat.st_ino,
        dir_dev=dir_stat.st_dev,
        dir_ino=dir_stat.st_ino,
    )
    real_lstat = os.lstat
    monkeypatch.setattr(
        rules.os,
        "lstat",
        lambda path: (
            SimpleNamespace(
                st_mode=stat.S_IFLNK | 0o777,
                st_dev=dir_stat.st_dev,
                st_ino=dir_stat.st_ino,
            )
            if path == rule_path.parent
            else real_lstat(path)
        ),
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._reset_project_rule_by_path("app", expected, b"new")

    assert str(excinfo.value) == "Project rule for 'app' changed while waiting for confirmation."
    assert rule_path.read_bytes() == b"original"


def test_reset_project_rule_by_path_rejects_target_changed_before_replace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(rules, "_SUPPORTS_DIR_FD", False)
    rule_path = tmp_path / rules.PROJECTS_DIRNAME / "app" / rules.RULE_FILENAME
    rule_path.parent.mkdir(parents=True)
    rule_path.write_bytes(b"original")
    real_write_temp = rules._write_temp_rule_path

    def replace_during_write(directory: Path, content: bytes, mode: int = 0o666) -> Path:
        tmp_path_created = real_write_temp(directory, content, mode=mode)
        replacement = directory / "swapped"
        replacement.write_bytes(b"concurrent")
        os.replace(replacement, rule_path)
        return tmp_path_created

    monkeypatch.setattr(rules, "_write_temp_rule_path", replace_during_write)

    with rules.open_project_rule("app") as target:
        assert target is not None
        with pytest.raises(GdiffError) as excinfo:
            rules._reset_project_rule_by_path("app", target, b"new")

    assert str(excinfo.value) == "Project rule for 'app' changed while waiting for confirmation."
    assert rule_path.read_bytes() == b"concurrent"
    assert [p.name for p in rule_path.parent.iterdir()] == [rules.RULE_FILENAME]


def test_reset_project_rule_by_path_preserves_live_rule_on_write_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(rules, "_SUPPORTS_DIR_FD", False)
    rule_path = tmp_path / rules.PROJECTS_DIRNAME / "app" / rules.RULE_FILENAME
    rule_path.parent.mkdir(parents=True)
    rule_path.write_bytes(b"original")

    def fail_write(fd: int, data: bytes) -> None:
        os.write(fd, data[:2])
        raise OSError("disk full")

    monkeypatch.setattr(rules, "_write_all", fail_write)

    with rules.open_project_rule("app") as target:
        assert target is not None
        with pytest.raises(GdiffError) as excinfo:
            rules._reset_project_rule_by_path("app", target, b"new")

    assert str(excinfo.value) == f"Cannot write {rule_path}: disk full"
    assert rule_path.read_bytes() == b"original"
    assert [p.name for p in rule_path.parent.iterdir()] == [rules.RULE_FILENAME]


def test_reset_project_rule_by_path_preserves_mode_and_skips_unlink_on_success(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rule_path = tmp_path / rules.RULE_FILENAME
    expected = rules.ProjectTarget(name="app", path=rule_path, dev=1, ino=2, dir_dev=3, dir_ino=4)
    tmp_file = tmp_path / "tmp-rule"
    seen_modes: list[int] = []
    unlinked: list[Path] = []
    monkeypatch.setattr(rules, "existing_project_rule", lambda name: rule_path)
    monkeypatch.setattr(
        rules,
        "_verify_rule_path_matches",
        lambda name, current_path, target: SimpleNamespace(st_mode=stat.S_IFREG | 0o600),
    )
    monkeypatch.setattr(
        rules,
        "_write_temp_rule_path",
        lambda directory, content, *, mode=0o666: seen_modes.append(mode) or tmp_file,
    )
    monkeypatch.setattr(rules, "_unlink_quietly", unlinked.append)
    monkeypatch.setattr(rules.os, "replace", lambda *a, **k: None)

    assert rules._reset_project_rule_by_path("app", expected, b"new") == rule_path
    assert seen_modes == [0o600]
    assert unlinked == []

    monkeypatch.setattr(
        rules, "_write_temp_rule_path", lambda *a, **k: (_ for _ in ()).throw(OSError("full"))
    )
    with pytest.raises(GdiffError):
        rules._reset_project_rule_by_path("app", expected, b"new")
    assert unlinked == []


# _verify_rule_path_matches


def test_verify_rule_path_matches_handles_errors_and_non_dir_parent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rule_path = tmp_path / rules.RULE_FILENAME
    expected = rules.ProjectTarget(name="app", path=rule_path, dev=1, ino=2, dir_dev=10, dir_ino=20)
    monkeypatch.setattr(
        rules.os, "lstat", lambda path: (_ for _ in ()).throw(FileNotFoundError("gone"))
    )
    with pytest.raises(GdiffError) as excinfo:
        rules._verify_rule_path_matches("app", rule_path, expected)
    assert str(excinfo.value) == "Project rule for 'app' no longer exists."

    monkeypatch.setattr(rules.os, "lstat", lambda path: (_ for _ in ()).throw(OSError("denied")))
    with pytest.raises(GdiffError) as excinfo:
        rules._verify_rule_path_matches("app", rule_path, expected)
    assert str(excinfo.value) == f"Cannot write {rule_path}: denied"

    monkeypatch.setattr(
        rules.os,
        "lstat",
        lambda path: (
            SimpleNamespace(st_mode=stat.S_IFLNK | 0o777, st_dev=10, st_ino=20)
            if path == rule_path.parent
            else SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_dev=1, st_ino=2)
        ),
    )
    with pytest.raises(GdiffError) as excinfo:
        rules._verify_rule_path_matches("app", rule_path, expected)
    assert str(excinfo.value) == "Project rule for 'app' changed while waiting for confirmation."


# _matches_regular_file


def test_matches_regular_file() -> None:
    expected = rules.ProjectTarget(name="app", path=Path("rule.txt"), dev=1, ino=2)
    assert rules._matches_regular_file(
        SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_dev=1, st_ino=2),  # type: ignore[arg-type]
        expected,
    )
    assert not rules._matches_regular_file(
        SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2),  # type: ignore[arg-type]
        expected,
    )
    assert not rules._matches_regular_file(
        SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_dev=9, st_ino=2),  # type: ignore[arg-type]
        expected,
    )
    assert not rules._matches_regular_file(
        SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_dev=1, st_ino=9),  # type: ignore[arg-type]
        expected,
    )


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


@_REQUIRES_DIR_FD
def test_remove_project_by_fd_deletes_nested_contents_and_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    project_dir = tmp_path / rules.PROJECTS_DIRNAME / "app"
    nested = project_dir / "nested" / "deep"
    nested.mkdir(parents=True)
    (project_dir / rules.RULE_FILENAME).write_text(RULE_TEXT)
    (nested / "file.txt").write_text("data")
    outside = tmp_path / "outside.txt"
    outside.write_text("keep")
    (project_dir / "link").symlink_to(outside)

    with rules.open_project_dir("app") as target:
        assert target is not None
        assert target._parent_fd is not None
        assert target._dir_fd is not None
        result = rules._remove_project_by_fd("app", target)

    assert result == project_dir
    assert not project_dir.exists()
    assert outside.read_text() == "keep"


def test_remove_project_by_fd_requires_both_fds(tmp_path: Path) -> None:
    expected = rules.ProjectTarget(
        name="app", path=tmp_path / "app", dev=1, ino=2, _parent_fd=10, _dir_fd=None
    )
    with pytest.raises(AssertionError):
        rules._remove_project_by_fd("app", expected)


def test_remove_project_by_fd_verifies_root_and_dir_with_rule_false(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[tuple[object, ...]] = []
    expected = rules.ProjectTarget(
        name="app", path=tmp_path / "app", dev=1, ino=2, _parent_fd=10, _dir_fd=11
    )

    monkeypatch.setattr(
        rules,
        "_verify_projects_root_matches",
        lambda name, parent_fd, *, rule: seen.append(("root", name, parent_fd, rule)),
    )

    def record_dir(
        name: str,
        parent_fd: int,
        dev: int | None,
        ino: int | None,
        *,
        rule: bool,
    ) -> None:
        seen.append(("dir", name, parent_fd, dev, ino, rule))
        raise GdiffError("stop")

    monkeypatch.setattr(rules, "_verify_dir_entry_matches", record_dir)

    with pytest.raises(GdiffError, match="stop"):
        rules._remove_project_by_fd("app", expected)

    assert seen == [
        ("root", "app", 10, False),
        ("dir", "app", 10, 1, 2, False),
    ]


def test_remove_project_by_fd_handles_rmdir_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    project_dir = tmp_path / "app"
    expected = rules.ProjectTarget(
        name="app", path=project_dir, dev=1, ino=2, _parent_fd=10, _dir_fd=11
    )
    monkeypatch.setattr(rules, "_verify_projects_root_matches", lambda *a, **k: None)
    monkeypatch.setattr(rules, "_verify_dir_entry_matches", lambda *a, **k: None)
    monkeypatch.setattr(rules, "_create_staging_dir_fd", lambda fd: (".gdiff-remove-test", 12))
    monkeypatch.setattr(rules.os, "rename", lambda *a, **k: None)
    monkeypatch.setattr(
        rules.os,
        "stat",
        lambda *a, **k: SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2),
    )
    monkeypatch.setattr(rules, "_remove_dir_contents", lambda fd: None)
    monkeypatch.setattr(rules, "_close_fd", lambda fd: None)
    monkeypatch.setattr(rules, "_rmdir_quietly", lambda *a, **k: None)

    monkeypatch.setattr(
        rules.os, "rmdir", lambda name, *, dir_fd: (_ for _ in ()).throw(FileNotFoundError("gone"))
    )
    with pytest.raises(GdiffError) as excinfo:
        rules._remove_project_by_fd("app", expected)
    assert str(excinfo.value) == "Project 'app' no longer exists."
    assert excinfo.value.hint == "Run 'gdiff project list' to see existing projects."

    monkeypatch.setattr(
        rules.os, "rmdir", lambda name, *, dir_fd: (_ for _ in ()).throw(OSError("busy"))
    )
    with pytest.raises(GdiffError) as excinfo:
        rules._remove_project_by_fd("app", expected)
    assert str(excinfo.value) == f"Cannot remove project directory {project_dir}: busy"


@_REQUIRES_DIR_FD
def test_remove_project_by_fd_preserves_replacement_created_during_contents_removal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    project_dir = projects / "app"
    project_dir.mkdir(parents=True)
    (project_dir / rules.RULE_FILENAME).write_text("old")
    real_remove_contents = rules._remove_dir_contents

    def remove_and_recreate(dir_fd: int) -> None:
        real_remove_contents(dir_fd)
        project_dir.mkdir()
        (project_dir / rules.RULE_FILENAME).write_text("new")

    monkeypatch.setattr(rules, "_remove_dir_contents", remove_and_recreate)

    with rules.open_project_dir("app") as target:
        assert target is not None
        rules._remove_project_by_fd("app", target)

    assert project_dir.is_dir()
    assert (project_dir / rules.RULE_FILENAME).read_text() == "new"
    assert [p.name for p in projects.iterdir()] == ["app"]


@_REQUIRES_DIR_FD
def test_remove_project_by_fd_stops_if_entry_replaced_before_rename(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    project_dir = projects / "app"
    project_dir.mkdir(parents=True)
    (project_dir / rules.RULE_FILENAME).write_text("old")
    real_rename = os.rename

    def swap_then_rename(
        src: str, dst: str, *, src_dir_fd: int | None = None, dst_dir_fd: int | None = None
    ) -> None:
        if src == "app" and src_dir_fd is not None and dst_dir_fd is not None:
            backup = projects / "old-app"
            real_rename(project_dir, backup)
            project_dir.mkdir()
            (project_dir / rules.RULE_FILENAME).write_text("replacement")
        real_rename(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)

    monkeypatch.setattr(rules.os, "rename", swap_then_rename)

    with rules.open_project_dir("app") as target:
        assert target is not None
        with pytest.raises(GdiffError) as excinfo:
            rules._remove_project_by_fd("app", target)

    assert str(excinfo.value) == "Project 'app' changed while waiting for confirmation."
    assert project_dir.is_dir()
    assert (project_dir / rules.RULE_FILENAME).read_text() == "replacement"
    assert (projects / "old-app" / rules.RULE_FILENAME).read_text() == "old"
    assert sorted(p.name for p in projects.iterdir()) == ["app", "old-app"]


def test_remove_project_by_path_isolates_dir_and_preserves_replacement(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(rules, "_SUPPORTS_DIR_FD", False)
    projects = tmp_path / rules.PROJECTS_DIRNAME
    project_dir = projects / "app"
    project_dir.mkdir(parents=True)
    (project_dir / rules.RULE_FILENAME).write_text("old")
    real_rmtree = rules.shutil.rmtree

    def recreate_before_rmtree(path: str | os.PathLike[str]) -> None:
        assert Path(path) != project_dir
        project_dir.mkdir()
        (project_dir / rules.RULE_FILENAME).write_text("new")
        real_rmtree(path)

    monkeypatch.setattr(rules.shutil, "rmtree", recreate_before_rmtree)

    with rules.open_project_dir("app") as target:
        assert target is not None
        assert rules._remove_project_by_path("app", target) == project_dir

    assert project_dir.is_dir()
    assert (project_dir / rules.RULE_FILENAME).read_text() == "new"
    assert [p.name for p in projects.iterdir()] == ["app"]


def test_remove_project_by_path_stops_if_entry_replaced_before_rename(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(rules, "_SUPPORTS_DIR_FD", False)
    projects = tmp_path / rules.PROJECTS_DIRNAME
    project_dir = projects / "app"
    project_dir.mkdir(parents=True)
    (project_dir / rules.RULE_FILENAME).write_text("old")
    real_rename = os.rename

    def swap_then_rename(src: Path, dst: Path) -> None:
        if src == project_dir:
            real_rename(project_dir, projects / "old-app")
            project_dir.mkdir()
            (project_dir / rules.RULE_FILENAME).write_text("replacement")
        real_rename(src, dst)

    monkeypatch.setattr(rules.os, "rename", swap_then_rename)

    with rules.open_project_dir("app") as target:
        assert target is not None
        with pytest.raises(GdiffError) as excinfo:
            rules._remove_project_by_path("app", target)

    assert str(excinfo.value) == "Project 'app' changed while waiting for confirmation."
    assert project_dir.is_dir()
    assert (project_dir / rules.RULE_FILENAME).read_text() == "replacement"
    assert (projects / "old-app" / rules.RULE_FILENAME).read_text() == "old"
    assert sorted(p.name for p in projects.iterdir()) == ["app", "old-app"]


def test_remove_project_by_fd_staging_contract(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    project_dir = tmp_path / "app"
    expected = rules.ProjectTarget(
        name="app", path=project_dir, dev=1, ino=2, _parent_fd=10, _dir_fd=11
    )
    events: list[tuple[object, ...]] = []
    monkeypatch.setattr(rules, "_verify_projects_root_matches", lambda *a, **k: None)
    monkeypatch.setattr(rules, "_verify_dir_entry_matches", lambda *a, **k: None)
    monkeypatch.setattr(rules, "_create_staging_dir_fd", lambda fd: (".gdiff-remove-test", 12))
    monkeypatch.setattr(
        rules.os,
        "rename",
        lambda src, dst, *, src_dir_fd, dst_dir_fd: events.append(
            ("rename", src, dst, src_dir_fd, dst_dir_fd)
        ),
    )
    monkeypatch.setattr(
        rules.os,
        "stat",
        lambda path, *, dir_fd, follow_symlinks: (
            events.append(("stat", path, dir_fd, follow_symlinks))
            or SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2)
        ),
    )
    monkeypatch.setattr(rules, "_remove_dir_contents", lambda fd: events.append(("contents", fd)))
    monkeypatch.setattr(
        rules.os, "rmdir", lambda name, *, dir_fd: events.append(("rmdir", name, dir_fd))
    )
    monkeypatch.setattr(rules, "_close_fd", lambda fd: events.append(("close", fd)))
    monkeypatch.setattr(
        rules,
        "_rmdir_quietly",
        lambda name, *, dir_fd=None: events.append(("rmdir_quietly", name, dir_fd)),
    )

    assert rules._remove_project_by_fd("app", expected) == project_dir
    assert events == [
        ("rename", "app", "target", 10, 12),
        ("stat", "target", 12, False),
        ("contents", 11),
        ("rmdir", "target", 12),
        ("close", 12),
        ("rmdir_quietly", ".gdiff-remove-test", 10),
    ]

    events.clear()
    monkeypatch.setattr(
        rules,
        "_create_staging_dir_fd",
        lambda fd: (_ for _ in ()).throw(OSError("no space")),
    )
    with pytest.raises(GdiffError) as excinfo:
        rules._remove_project_by_fd("app", expected)
    assert str(excinfo.value) == f"Cannot remove project directory {project_dir}: no space"
    assert events == [("close", None)]


def test_remove_project_by_path_staging_and_error_contracts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(rules, "_SUPPORTS_DIR_FD", False)
    project_dir = tmp_path / rules.PROJECTS_DIRNAME / "app"
    project_dir.mkdir(parents=True)
    st = os.lstat(project_dir)
    expected = rules.ProjectTarget(name="app", path=project_dir, dev=st.st_dev, ino=st.st_ino)
    stage_dir = project_dir.parent / ".gdiff-remove-test"
    events: list[tuple[object, ...]] = []

    monkeypatch.setattr(rules, "_create_staging_dir_path", lambda parent: stage_dir)
    monkeypatch.setattr(rules.os, "rename", lambda src, dst: events.append(("rename", src, dst)))
    monkeypatch.setattr(rules.os, "lstat", lambda path: st)
    monkeypatch.setattr(
        rules,
        "_rmtree_or_error",
        lambda target, *, display_path=None: (
            events.append(("rmtree", target, display_path)) or display_path or target
        ),
    )
    monkeypatch.setattr(
        rules, "_rmdir_quietly", lambda path, *, dir_fd=None: events.append(("cleanup", path))
    )

    assert rules._remove_project_by_path("app", expected) == project_dir
    assert events == [
        ("rename", project_dir, stage_dir / "target"),
        ("rmtree", stage_dir / "target", project_dir),
        ("cleanup", stage_dir),
    ]

    monkeypatch.setattr(
        rules.os, "rename", lambda src, dst: (_ for _ in ()).throw(FileNotFoundError("gone"))
    )
    with pytest.raises(GdiffError) as excinfo:
        rules._remove_project_by_path("app", expected)
    assert str(excinfo.value) == "Project 'app' no longer exists."
    assert excinfo.value.hint == "Run 'gdiff project list' to see existing projects."

    monkeypatch.setattr(rules.os, "rename", lambda src, dst: (_ for _ in ()).throw(OSError("busy")))
    with pytest.raises(GdiffError) as excinfo:
        rules._remove_project_by_path("app", expected)
    assert str(excinfo.value) == f"Cannot remove project directory {project_dir}: busy"

    events.clear()
    monkeypatch.setattr(
        rules,
        "_create_staging_dir_path",
        lambda parent: (_ for _ in ()).throw(OSError("no space")),
    )
    with pytest.raises(GdiffError) as excinfo:
        rules._remove_project_by_path("app", expected)
    assert str(excinfo.value) == f"Cannot remove project directory {project_dir}: no space"
    assert events == []

    # Non-directory entry must be rejected before creating a staging directory or renaming.
    rename_called = False
    monkeypatch.setattr(
        rules.os,
        "lstat",
        lambda path: SimpleNamespace(
            st_mode=stat.S_IFLNK | 0o777, st_dev=st.st_dev, st_ino=st.st_ino
        ),
    )
    monkeypatch.setattr(
        rules.os,
        "rename",
        lambda src, dst: (_ for _ in ()).throw(AssertionError("should not rename")),
    )
    with pytest.raises(GdiffError) as excinfo:
        rules._remove_project_by_path("app", expected)
    assert str(excinfo.value) == "Project 'app' changed while waiting for confirmation."
    assert not rename_called


def test_rmtree_or_error_uses_display_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    staged = tmp_path / "staged"
    public = tmp_path / "public"
    monkeypatch.setattr(rules.shutil, "rmtree", lambda path: None)
    assert rules._rmtree_or_error(staged, display_path=public) == public

    monkeypatch.setattr(
        rules.shutil, "rmtree", lambda path: (_ for _ in ()).throw(OSError("denied"))
    )
    with pytest.raises(GdiffError) as excinfo:
        rules._rmtree_or_error(staged, display_path=public)
    assert str(excinfo.value) == f"Cannot remove project directory {public}: denied"


def test_temp_remove_name_uses_8_random_bytes() -> None:
    name = rules._temp_remove_name()
    assert name.startswith(".gdiff-remove-")
    suffix = name.removeprefix(".gdiff-remove-")
    assert len(suffix) == 16
    int(suffix, 16)


def test_create_staging_dir_fd_retries_mode_flags_and_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rules, "_temp_remove_name", lambda: ".gdiff-remove-test")
    attempts = 0
    seen: list[tuple[object, ...]] = []

    def fake_mkdir(name: str, mode: int, *, dir_fd: int) -> None:
        nonlocal attempts
        attempts += 1
        seen.append(("mkdir", name, mode, dir_fd))
        raise FileExistsError("exists")

    monkeypatch.setattr(rules.os, "mkdir", fake_mkdir)
    with pytest.raises(OSError) as excinfo:
        rules._create_staging_dir_fd(10)
    assert attempts == 16
    assert excinfo.value.errno == errno.EEXIST
    assert excinfo.value.strerror == os.strerror(errno.EEXIST)
    assert all(call == ("mkdir", ".gdiff-remove-test", 0o700, 10) for call in seen)

    attempts = 0
    seen.clear()

    def succeed_on_second(name: str, mode: int, *, dir_fd: int) -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise FileExistsError("exists")

    monkeypatch.setattr(rules.os, "mkdir", succeed_on_second)
    monkeypatch.setattr(
        rules.os,
        "open",
        lambda name, flags, *, dir_fd: seen.append(("open", name, flags, dir_fd)) or 99,
    )
    assert rules._create_staging_dir_fd(10) == (".gdiff-remove-test", 99)
    assert attempts == 2
    assert seen == [
        (
            "open",
            ".gdiff-remove-test",
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
            10,
        )
    ]

    seen.clear()
    monkeypatch.setattr(rules.os, "mkdir", lambda name, mode, *, dir_fd: None)
    monkeypatch.setattr(
        rules.os, "open", lambda name, flags, *, dir_fd: (_ for _ in ()).throw(OSError("open fail"))
    )
    monkeypatch.setattr(
        rules,
        "_rmdir_quietly",
        lambda name, *, dir_fd=None: seen.append(("rmdir_quietly", name, dir_fd)),
    )
    with pytest.raises(OSError, match="open fail"):
        rules._create_staging_dir_fd(10)
    assert seen == [("rmdir_quietly", ".gdiff-remove-test", 10)]


def test_create_staging_dir_path_retries_mode_and_eexist(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(rules, "_temp_remove_name", lambda: ".gdiff-remove-test")
    expected_dir = tmp_path / ".gdiff-remove-test"
    attempts = 0
    modes: list[int] = []

    def fake_mkdir(path: Path, mode: int) -> None:
        nonlocal attempts
        attempts += 1
        modes.append(mode)
        assert path == expected_dir
        raise FileExistsError("exists")

    monkeypatch.setattr(rules.os, "mkdir", fake_mkdir)
    with pytest.raises(OSError) as excinfo:
        rules._create_staging_dir_path(tmp_path)
    assert attempts == 16
    assert excinfo.value.errno == errno.EEXIST
    assert excinfo.value.strerror == os.strerror(errno.EEXIST)
    assert modes == [0o700] * 16

    attempts = 0

    def succeed_on_second(path: Path, mode: int) -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise FileExistsError("exists")

    monkeypatch.setattr(rules.os, "mkdir", succeed_on_second)
    assert rules._create_staging_dir_path(tmp_path) == expected_dir
    assert attempts == 2


def test_restore_if_absent_fd_uses_dir_fd_and_nofollow(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[object, ...]] = []

    def fake_stat(name: str, *, dir_fd: int, follow_symlinks: bool) -> None:
        seen.append(("stat", name, dir_fd, follow_symlinks))
        raise FileNotFoundError("absent")

    monkeypatch.setattr(rules.os, "stat", fake_stat)
    monkeypatch.setattr(
        rules.os,
        "rename",
        lambda src, dst, *, src_dir_fd, dst_dir_fd: seen.append(
            ("rename", src, dst, src_dir_fd, dst_dir_fd)
        ),
    )

    rules._restore_if_absent_fd(12, "target", 10, "app")
    assert seen == [
        ("stat", "app", 10, False),
        ("rename", "target", "app", 12, 10),
    ]


def test_remove_project_by_path_deletes_matching_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(rules, "_SUPPORTS_DIR_FD", False)
    project_dir = tmp_path / rules.PROJECTS_DIRNAME / "app"
    project_dir.mkdir(parents=True)
    (project_dir / rules.RULE_FILENAME).write_text(RULE_TEXT)

    with rules.open_project_dir("app") as target:
        assert target is not None
        assert rules._remove_project_by_path("app", target) == project_dir

    assert not project_dir.exists()


def test_remove_project_by_path_handles_missing_and_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    expected = rules.ProjectTarget(name="app", path=tmp_path / "app", dev=1, ino=2)

    with pytest.raises(GdiffError) as excinfo:
        rules._remove_project_by_path("app", expected)
    assert str(excinfo.value) == "Project 'app' no longer exists."

    project_dir = tmp_path / rules.PROJECTS_DIRNAME / "app"
    project_dir.mkdir(parents=True)

    real_lstat = os.lstat

    def raise_not_found(path: Path) -> object:
        if path == project_dir:
            raise FileNotFoundError("gone")
        return real_lstat(path)

    monkeypatch.setattr(rules.os, "lstat", raise_not_found)
    with pytest.raises(GdiffError) as excinfo:
        rules._remove_project_by_path("app", expected)
    assert str(excinfo.value) == "Project 'app' no longer exists."

    def raise_oserror(path: Path) -> object:
        if path == project_dir:
            raise OSError("perm")
        return real_lstat(path)

    monkeypatch.setattr(rules.os, "lstat", raise_oserror)
    with pytest.raises(GdiffError) as excinfo:
        rules._remove_project_by_path("app", expected)
    assert str(excinfo.value) == f"Cannot remove project directory {project_dir}: perm"


@pytest.mark.parametrize(
    ("mode", "dev", "ino"),
    [
        (stat.S_IFLNK | 0o777, 1, 2),
        (stat.S_IFDIR | 0o755, 9, 2),
        (stat.S_IFDIR | 0o755, 1, 9),
    ],
)
def test_remove_project_by_path_rejects_changed_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mode: int, dev: int, ino: int
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    project_dir = tmp_path / rules.PROJECTS_DIRNAME / "app"
    project_dir.mkdir(parents=True)
    expected = rules.ProjectTarget(name="app", path=project_dir, dev=1, ino=2)
    real_lstat = os.lstat
    monkeypatch.setattr(
        rules.os,
        "lstat",
        lambda p: (
            SimpleNamespace(st_mode=mode, st_dev=dev, st_ino=ino)
            if p == project_dir
            else real_lstat(p)
        ),
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._remove_project_by_path("app", expected)

    assert str(excinfo.value) == "Project 'app' changed while waiting for confirmation."


# _close_fd


def test_close_fd_handles_none_valid_and_oserror(monkeypatch: pytest.MonkeyPatch) -> None:
    closed: list[int] = []

    def fake_close(fd: int) -> None:
        closed.append(fd)
        if fd == 99:
            raise OSError("already closed")

    monkeypatch.setattr(rules.os, "close", fake_close)

    rules._close_fd(None)
    rules._close_fd(5)
    rules._close_fd(99)

    assert closed == [5, 99]


# _open_exact_project_dir_fd


@_REQUIRES_DIR_FD
def test_open_exact_project_dir_fd_matches_exact_case(tmp_path: Path) -> None:
    projects = tmp_path / "projects"
    (projects / "MyApp").mkdir(parents=True)

    parent_fd, dir_fd = rules._open_exact_project_dir_fd(projects, "MyApp")
    try:
        assert parent_fd is not None
        assert dir_fd is not None
    finally:
        rules._close_fd(dir_fd)
        rules._close_fd(parent_fd)

    assert rules._open_exact_project_dir_fd(projects, "myapp") == (None, None)


@_REQUIRES_DIR_FD
def test_open_exact_project_dir_fd_uses_expected_flags_and_closes_on_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[object, int, int | None]] = []
    closed: list[int] = []
    monkeypatch.setattr(rules, "_close_fd", closed.append)
    monkeypatch.setattr(rules.os, "listdir", lambda fd: ["app"])

    def fake_open(path: object, flags: int, *, dir_fd: int | None = None) -> int:
        calls.append((path, flags, dir_fd))
        if dir_fd is None:
            return 10
        raise OSError("symlink")

    monkeypatch.setattr(rules.os, "open", fake_open)

    assert rules._open_exact_project_dir_fd(tmp_path, "app") == (None, None)
    assert calls == [
        (tmp_path, os.O_RDONLY | os.O_DIRECTORY, None),
        ("app", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, 10),
    ]
    assert closed == [10]


@_REQUIRES_DIR_FD
def test_open_exact_project_dir_fd_closes_parent_when_name_absent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    closed: list[int] = []
    monkeypatch.setattr(rules, "_close_fd", closed.append)
    monkeypatch.setattr(rules.os, "open", lambda path, flags: 10)
    monkeypatch.setattr(rules.os, "listdir", lambda fd: ["other"])

    assert rules._open_exact_project_dir_fd(tmp_path, "app") == (None, None)
    assert closed == [10]


@_REQUIRES_DIR_FD
def test_open_exact_project_dir_fd_closes_none_when_opening_root_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    closed: list[int | None] = []
    monkeypatch.setattr(rules, "_close_fd", closed.append)
    monkeypatch.setattr(
        rules.os, "open", lambda path, flags: (_ for _ in ()).throw(OSError("missing"))
    )

    assert rules._open_exact_project_dir_fd(tmp_path, "app") == (None, None)
    assert closed == [None]


# _verify_projects_root_matches


@_REQUIRES_DIR_FD
def test_verify_projects_root_matches_succeeds_on_same_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    root = tmp_path / rules.PROJECTS_DIRNAME
    root.mkdir()
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        rules._verify_projects_root_matches("app", fd, rule=True)
        rules._verify_projects_root_matches("app", fd, rule=False)
    finally:
        os.close(fd)


@pytest.mark.parametrize(
    ("exc", "rule", "expected_message"),
    [
        (FileNotFoundError("gone"), True, "Project rule for 'app' no longer exists."),
        (FileNotFoundError("gone"), False, "Project 'app' no longer exists."),
        (OSError("boom"), True, "Project rule for 'app' changed while waiting for confirmation."),
        (OSError("boom"), False, "Project 'app' changed while waiting for confirmation."),
    ],
)
def test_verify_projects_root_matches_handles_stat_errors(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    exc: OSError,
    rule: bool,
    expected_message: str,
) -> None:
    real_stat = os.stat
    root = tmp_path / rules.PROJECTS_DIRNAME
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(
        rules.os,
        "stat",
        lambda path: (_ for _ in ()).throw(exc) if path == root else real_stat(path),
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._verify_projects_root_matches("app", 10, rule=rule)

    assert str(excinfo.value) == expected_message


@pytest.mark.parametrize(
    ("root_dev", "root_ino", "rule", "expected_message"),
    [
        (9, 2, True, "Project rule for 'app' changed while waiting for confirmation."),
        (1, 9, False, "Project 'app' changed while waiting for confirmation."),
    ],
)
def test_verify_projects_root_matches_rejects_mismatch(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    root_dev: int,
    root_ino: int,
    rule: bool,
    expected_message: str,
) -> None:
    real_stat = os.stat
    real_fstat = os.fstat
    root = tmp_path / rules.PROJECTS_DIRNAME
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(
        rules.os,
        "stat",
        lambda path: (
            SimpleNamespace(st_dev=root_dev, st_ino=root_ino) if path == root else real_stat(path)
        ),
    )
    monkeypatch.setattr(
        rules.os,
        "fstat",
        lambda fd: SimpleNamespace(st_dev=1, st_ino=2) if fd == 987654 else real_fstat(fd),
    )

    with pytest.raises(GdiffError) as excinfo:
        rules._verify_projects_root_matches("app", 987654, rule=rule)

    assert str(excinfo.value) == expected_message


# _verify_dir_entry_matches


def test_verify_dir_entry_matches_uses_dir_fd_and_nofollow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, int, bool]] = []

    real_stat = os.stat

    def fake_stat(name: str, *, dir_fd: int | None = None, follow_symlinks: bool = True) -> object:
        if dir_fd == 10:
            calls.append((name, dir_fd, follow_symlinks))
            return SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2)
        return real_stat(name, dir_fd=dir_fd, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(rules.os, "stat", fake_stat)

    rules._verify_dir_entry_matches("app", 10, 1, 2, rule=True)
    assert calls == [("app", 10, False)]


@pytest.mark.parametrize(
    ("exc", "rule", "expected_message"),
    [
        (FileNotFoundError("gone"), True, "Project rule for 'app' no longer exists."),
        (FileNotFoundError("gone"), False, "Project 'app' no longer exists."),
        (OSError("boom"), True, "Project rule for 'app' changed while waiting for confirmation."),
        (OSError("boom"), False, "Project 'app' changed while waiting for confirmation."),
    ],
)
def test_verify_dir_entry_matches_handles_stat_errors(
    monkeypatch: pytest.MonkeyPatch,
    exc: OSError,
    rule: bool,
    expected_message: str,
) -> None:
    real_stat = os.stat

    def fake_stat(name: str, *, dir_fd: int | None = None, follow_symlinks: bool = True) -> object:
        if dir_fd == 10:
            raise exc
        return real_stat(name, dir_fd=dir_fd, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(rules.os, "stat", fake_stat)

    with pytest.raises(GdiffError) as excinfo:
        rules._verify_dir_entry_matches("app", 10, 1, 2, rule=rule)

    assert str(excinfo.value) == expected_message


@pytest.mark.parametrize(
    ("mode", "dev", "ino", "rule", "expected_message"),
    [
        (
            stat.S_IFLNK | 0o777,
            1,
            2,
            True,
            "Project rule for 'app' changed while waiting for confirmation.",
        ),
        (
            stat.S_IFDIR | 0o755,
            9,
            2,
            False,
            "Project 'app' changed while waiting for confirmation.",
        ),
        (
            stat.S_IFDIR | 0o755,
            1,
            9,
            True,
            "Project rule for 'app' changed while waiting for confirmation.",
        ),
    ],
)
def test_verify_dir_entry_matches_rejects_mismatch(
    monkeypatch: pytest.MonkeyPatch,
    mode: int,
    dev: int,
    ino: int,
    rule: bool,
    expected_message: str,
) -> None:
    real_stat = os.stat

    def fake_stat(name: str, *, dir_fd: int | None = None, follow_symlinks: bool = True) -> object:
        if dir_fd == 10:
            return SimpleNamespace(st_mode=mode, st_dev=dev, st_ino=ino)
        return real_stat(name, dir_fd=dir_fd, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(rules.os, "stat", fake_stat)

    with pytest.raises(GdiffError) as excinfo:
        rules._verify_dir_entry_matches("app", 10, 1, 2, rule=rule)

    assert str(excinfo.value) == expected_message


# _remove_dir_contents


@pytest.mark.parametrize("bad_fd", [None, -1, True, False, "10"])
def test_remove_dir_contents_rejects_invalid_fd(bad_fd: object) -> None:
    with pytest.raises(ValueError, match="Expected a valid directory fd"):
        rules._remove_dir_contents(bad_fd)  # type: ignore[arg-type]


def test_remove_dir_contents_accepts_fd_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[int] = []

    class EmptyScandir:
        def __enter__(self) -> list[object]:
            return []

        def __exit__(self, *args: object) -> None:
            pass

    def fake_scandir(fd: int) -> EmptyScandir:
        seen.append(fd)
        return EmptyScandir()

    monkeypatch.setattr(rules.os, "scandir", fake_scandir)

    rules._remove_dir_contents(0)

    assert seen == [0]


@_REQUIRES_DIR_FD
def test_remove_dir_contents_removes_files_symlinks_and_nested_dirs(tmp_path: Path) -> None:
    root = tmp_path / "root"
    sub = root / "sub"
    sub.mkdir(parents=True)
    (root / "a.txt").write_text("a")
    (sub / "b.txt").write_text("b")
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    (outside_dir / "keep.txt").write_text("keep")
    (root / "dir_link").symlink_to(outside_dir)

    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        rules._remove_dir_contents(fd)
    finally:
        os.close(fd)

    assert list(root.iterdir()) == []
    assert (outside_dir / "keep.txt").read_text() == "keep"


@_REQUIRES_DIR_FD
def test_remove_dir_contents_closes_child_fd_on_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed: list[int] = []

    class FakeEntry:
        name = "sub"

        def is_dir(self, *, follow_symlinks: bool) -> bool:
            assert follow_symlinks is False
            return True

    class FakeScandir:
        def __enter__(self) -> list[FakeEntry]:
            return [FakeEntry()]

        def __exit__(self, *args: object) -> None:
            pass

    seen_flags: list[int] = []

    def fake_open(name: str, flags: int, *, dir_fd: int) -> int:
        seen_flags.append(flags)
        return 20

    monkeypatch.setattr(
        rules.os,
        "scandir",
        lambda fd: FakeScandir() if fd == 10 else (_ for _ in ()).throw(OSError("boom")),
    )
    monkeypatch.setattr(rules.os, "open", fake_open)
    monkeypatch.setattr(rules, "_close_fd", closed.append)

    with pytest.raises(OSError, match="boom"):
        rules._remove_dir_contents(10)

    assert seen_flags == [os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW]
    assert closed == [20]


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


# _write_all


def test_write_all_loops_until_all_bytes_written(monkeypatch: pytest.MonkeyPatch) -> None:
    chunks: list[bytes] = []

    def fake_write(fd: int, data: memoryview) -> int:
        assert fd == 7
        assert len(chunks) < 3
        chunk = bytes(data[:3])
        chunks.append(chunk)
        return len(chunk)

    monkeypatch.setattr(rules.os, "write", fake_write)

    rules._write_all(7, b"abcdefgh")

    assert chunks == [b"abc", b"def", b"gh"]


# _temp_rule_name


def test_temp_rule_name_uses_8_random_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[int | None] = []

    def fake_token_hex(nbytes: int | None = None) -> str:
        seen.append(nbytes)
        return "0123456789abcdef"

    monkeypatch.setattr(rules.secrets, "token_hex", fake_token_hex)

    assert rules._temp_rule_name() == f".{rules.RULE_FILENAME}.0123456789abcdef.tmp"
    assert seen == [8]


# _write_temp_rule_fd


@_REQUIRES_DIR_FD
def test_write_temp_rule_fd_sets_flags_default_mode_and_binary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, int, int, int]] = []
    closed: list[int] = []
    monkeypatch.setattr(rules, "_temp_rule_name", lambda: "tmp-rule")
    monkeypatch.setattr(rules.os, "O_BINARY", 0x8000, raising=False)
    monkeypatch.setattr(
        rules.os,
        "open",
        lambda name, flags, mode, *, dir_fd: calls.append((name, flags, mode, dir_fd)) or 42,
    )
    monkeypatch.setattr(rules, "_write_all", lambda fd, data: None)
    monkeypatch.setattr(rules.os, "fsync", lambda fd: None)
    monkeypatch.setattr(rules.os, "close", closed.append)

    assert rules._write_temp_rule_fd(7, b"data") == "tmp-rule"
    assert calls == [
        (
            "tmp-rule",
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | 0x8000,
            0o666,
            7,
        )
    ]
    assert closed == [42]

    calls.clear()
    closed.clear()
    fchmod_calls: list[tuple[int, int]] = []
    monkeypatch.setattr(rules.os, "fchmod", lambda fd, mode: fchmod_calls.append((fd, mode)))

    assert rules._write_temp_rule_fd(7, b"data", mode=0o600) == "tmp-rule"
    assert calls == [
        (
            "tmp-rule",
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | 0x8000,
            0o600,
            7,
        )
    ]
    assert fchmod_calls == [(42, 0o600)]
    assert closed == [42]


@_REQUIRES_DIR_FD
def test_write_temp_rule_fd_restores_mode_only_when_specified(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    if not hasattr(os, "fchmod"):
        pytest.skip("os.fchmod is not available on this platform")
    old_umask = os.umask(0o077)
    try:
        dir_fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            created_name = rules._write_temp_rule_fd(dir_fd, b"fresh")
            assert stat.S_IMODE(os.stat(created_name, dir_fd=dir_fd).st_mode) == 0o600

            reset_name = rules._write_temp_rule_fd(dir_fd, b"reset", mode=0o644)
            assert stat.S_IMODE(os.stat(reset_name, dir_fd=dir_fd).st_mode) == 0o644
        finally:
            os.close(dir_fd)
    finally:
        os.umask(old_umask)


@_REQUIRES_DIR_FD
def test_write_temp_rule_fd_retries_and_raises_eexist_after_16_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0

    def fail_once(name: str, flags: int, mode: int, *, dir_fd: int) -> int:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise FileExistsError("collision")
        return 42

    monkeypatch.setattr(rules, "_temp_rule_name", lambda: "tmp-rule")
    monkeypatch.setattr(rules.os, "open", fail_once)
    monkeypatch.setattr(rules, "_write_all", lambda fd, data: None)
    monkeypatch.setattr(rules.os, "fsync", lambda fd: None)
    monkeypatch.setattr(rules.os, "close", lambda fd: None)

    assert rules._write_temp_rule_fd(7, b"data") == "tmp-rule"
    assert attempts == 2

    attempts = 0

    def always_exists(name: str, flags: int, mode: int, *, dir_fd: int) -> int:
        nonlocal attempts
        attempts += 1
        raise FileExistsError("collision")

    monkeypatch.setattr(rules.os, "open", always_exists)
    with pytest.raises(OSError) as excinfo:
        rules._write_temp_rule_fd(7, b"data")

    assert attempts == 16
    assert excinfo.value.errno == errno.EEXIST
    assert excinfo.value.strerror == os.strerror(errno.EEXIST)


@_REQUIRES_DIR_FD
def test_write_temp_rule_fd_cleans_up_respecting_closed_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed: list[int | None] = []
    unlinked: list[tuple[str | Path, int | None]] = []
    monkeypatch.setattr(rules, "_temp_rule_name", lambda: "tmp-rule")
    monkeypatch.setattr(rules.os, "open", lambda *a, **k: 42)
    monkeypatch.setattr(rules, "_close_fd", closed.append)
    monkeypatch.setattr(
        rules, "_unlink_quietly", lambda path, *, dir_fd=None: unlinked.append((path, dir_fd))
    )
    monkeypatch.setattr(rules.os, "fsync", lambda fd: None)
    monkeypatch.setattr(
        rules, "_write_all", lambda fd, data: (_ for _ in ()).throw(OSError("write failed"))
    )

    with pytest.raises(OSError, match="write failed"):
        rules._write_temp_rule_fd(7, b"data")

    assert closed == [42]
    assert unlinked == [("tmp-rule", 7)]

    closed.clear()
    unlinked.clear()
    monkeypatch.setattr(rules, "_write_all", lambda fd, data: None)
    monkeypatch.setattr(
        rules.os, "close", lambda fd: (_ for _ in ()).throw(OSError("close failed"))
    )

    with pytest.raises(OSError, match="close failed"):
        rules._write_temp_rule_fd(7, b"data")

    assert closed == []
    assert unlinked == [("tmp-rule", 7)]


# _write_temp_rule_path


def test_write_temp_rule_path_sets_flags_default_mode_and_binary(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[Path, int, int]] = []
    closed: list[int] = []
    monkeypatch.setattr(rules, "_temp_rule_name", lambda: "tmp-rule")
    monkeypatch.setattr(rules.os, "O_NOFOLLOW", 0x20000, raising=False)
    monkeypatch.setattr(rules.os, "O_BINARY", 0x8000, raising=False)
    monkeypatch.setattr(
        rules.os,
        "open",
        lambda path, flags, mode: calls.append((path, flags, mode)) or 42,
    )
    monkeypatch.setattr(rules, "_write_all", lambda fd, data: None)
    monkeypatch.setattr(rules.os, "fsync", lambda fd: None)
    monkeypatch.setattr(rules.os, "close", closed.append)

    assert rules._write_temp_rule_path(tmp_path, b"data") == tmp_path / "tmp-rule"
    assert calls == [
        (
            tmp_path / "tmp-rule",
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | 0x20000 | 0x8000,
            0o666,
        )
    ]
    assert closed == [42]


def test_write_temp_rule_path_retries_and_raises_eexist_after_16_attempts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    attempts = 0

    def fail_once(path: Path, flags: int, mode: int) -> int:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise FileExistsError("collision")
        return 42

    monkeypatch.setattr(rules, "_temp_rule_name", lambda: "tmp-rule")
    monkeypatch.setattr(rules.os, "open", fail_once)
    monkeypatch.setattr(rules, "_write_all", lambda fd, data: None)
    monkeypatch.setattr(rules.os, "fsync", lambda fd: None)
    monkeypatch.setattr(rules.os, "close", lambda fd: None)

    assert rules._write_temp_rule_path(tmp_path, b"data") == tmp_path / "tmp-rule"
    assert attempts == 2

    attempts = 0

    def always_exists(path: Path, flags: int, mode: int) -> int:
        nonlocal attempts
        attempts += 1
        raise FileExistsError("collision")

    monkeypatch.setattr(rules.os, "open", always_exists)
    with pytest.raises(OSError) as excinfo:
        rules._write_temp_rule_path(tmp_path, b"data")

    assert attempts == 16
    assert excinfo.value.errno == errno.EEXIST
    assert excinfo.value.strerror == os.strerror(errno.EEXIST)


def test_write_temp_rule_path_cleans_up_respecting_closed_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    closed: list[int | None] = []
    unlinked: list[Path] = []
    monkeypatch.setattr(rules, "_temp_rule_name", lambda: "tmp-rule")
    monkeypatch.setattr(rules.os, "open", lambda *a, **k: 42)
    monkeypatch.setattr(rules, "_close_fd", closed.append)
    monkeypatch.setattr(rules, "_unlink_quietly", unlinked.append)
    monkeypatch.setattr(rules.os, "fsync", lambda fd: None)
    monkeypatch.setattr(
        rules, "_write_all", lambda fd, data: (_ for _ in ()).throw(OSError("write failed"))
    )

    with pytest.raises(OSError, match="write failed"):
        rules._write_temp_rule_path(tmp_path, b"data")

    assert closed == [42]
    assert unlinked == [tmp_path / "tmp-rule"]

    closed.clear()
    unlinked.clear()
    monkeypatch.setattr(rules, "_write_all", lambda fd, data: None)
    monkeypatch.setattr(
        rules.os, "close", lambda fd: (_ for _ in ()).throw(OSError("close failed"))
    )

    with pytest.raises(OSError, match="close failed"):
        rules._write_temp_rule_path(tmp_path, b"data")

    assert closed == []
    assert unlinked == [tmp_path / "tmp-rule"]


# _write_rule_exclusive_fd


@_REQUIRES_DIR_FD
def test_write_rule_exclusive_fd_sets_flags_default_mode_and_binary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, int, int, int]] = []
    written: list[tuple[int, bytes]] = []
    synced: list[int] = []
    closed: list[int] = []
    monkeypatch.setattr(rules.os, "O_BINARY", 0x8000, raising=False)
    monkeypatch.setattr(
        rules.os,
        "open",
        lambda name, flags, mode, *, dir_fd: calls.append((name, flags, mode, dir_fd)) or 42,
    )
    monkeypatch.setattr(rules, "_write_all", lambda fd, data: written.append((fd, data)))
    monkeypatch.setattr(rules.os, "fsync", synced.append)
    monkeypatch.setattr(rules.os, "close", closed.append)

    rules._write_rule_exclusive_fd(7, b"data")
    assert calls == [
        (
            rules.RULE_FILENAME,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | 0x8000,
            0o666,
            7,
        )
    ]
    assert written == [(42, b"data")]
    assert synced == [42]
    assert closed == [42]


@_REQUIRES_DIR_FD
def test_write_rule_exclusive_fd_cleans_up_respecting_closed_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed: list[int | None] = []
    unlinked: list[tuple[str | Path, int | None]] = []
    monkeypatch.setattr(rules.os, "open", lambda *a, **k: 42)
    monkeypatch.setattr(rules, "_close_fd", closed.append)
    monkeypatch.setattr(
        rules, "_unlink_quietly", lambda path, *, dir_fd=None: unlinked.append((path, dir_fd))
    )
    monkeypatch.setattr(rules.os, "fsync", lambda fd: None)
    monkeypatch.setattr(
        rules, "_write_all", lambda fd, data: (_ for _ in ()).throw(OSError("write failed"))
    )

    with pytest.raises(OSError, match="write failed"):
        rules._write_rule_exclusive_fd(7, b"data")

    assert closed == [42]
    assert unlinked == [(rules.RULE_FILENAME, 7)]

    closed.clear()
    unlinked.clear()
    monkeypatch.setattr(rules, "_write_all", lambda fd, data: None)
    monkeypatch.setattr(
        rules.os, "close", lambda fd: (_ for _ in ()).throw(OSError("close failed"))
    )

    with pytest.raises(OSError, match="close failed"):
        rules._write_rule_exclusive_fd(7, b"data")

    assert closed == []
    assert unlinked == [(rules.RULE_FILENAME, 7)]


# _write_rule_exclusive_path


def test_write_rule_exclusive_path_sets_flags_default_mode_and_binary(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    calls: list[tuple[Path, int, int]] = []
    written: list[tuple[int, bytes]] = []
    synced: list[int] = []
    closed: list[int] = []
    monkeypatch.setattr(rules.os, "O_NOFOLLOW", 0x20000, raising=False)
    monkeypatch.setattr(rules.os, "O_BINARY", 0x8000, raising=False)
    monkeypatch.setattr(
        rules.os,
        "open",
        lambda path, flags, mode: calls.append((path, flags, mode)) or 42,
    )
    monkeypatch.setattr(rules, "_write_all", lambda fd, data: written.append((fd, data)))
    monkeypatch.setattr(rules.os, "fsync", synced.append)
    monkeypatch.setattr(rules.os, "close", closed.append)

    rules._write_rule_exclusive_path(target, b"data")
    assert calls == [
        (
            target,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | 0x20000 | 0x8000,
            0o666,
        )
    ]
    assert written == [(42, b"data")]
    assert synced == [42]
    assert closed == [42]


def test_write_rule_exclusive_path_cleans_up_respecting_closed_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    closed: list[int | None] = []
    unlinked: list[Path] = []
    monkeypatch.setattr(rules.os, "open", lambda *a, **k: 42)
    monkeypatch.setattr(rules, "_close_fd", closed.append)
    monkeypatch.setattr(rules, "_unlink_quietly", unlinked.append)
    monkeypatch.setattr(rules.os, "fsync", lambda fd: None)
    monkeypatch.setattr(
        rules, "_write_all", lambda fd, data: (_ for _ in ()).throw(OSError("write failed"))
    )

    with pytest.raises(OSError, match="write failed"):
        rules._write_rule_exclusive_path(target, b"data")

    assert closed == [42]
    assert unlinked == [target]

    closed.clear()
    unlinked.clear()
    monkeypatch.setattr(rules, "_write_all", lambda fd, data: None)
    monkeypatch.setattr(
        rules.os, "close", lambda fd: (_ for _ in ()).throw(OSError("close failed"))
    )

    with pytest.raises(OSError, match="close failed"):
        rules._write_rule_exclusive_path(target, b"data")

    assert closed == []
    assert unlinked == [target]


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
