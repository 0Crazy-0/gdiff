"""Tests for staged project removal helpers in gdiff._projects.remove."""

from __future__ import annotations

import errno
import json
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from gdiff import rules
from gdiff._projects import fs as _fs
from gdiff._projects import remove as _project_remove
from gdiff._projects import rules as _project_rules
from gdiff.errors import GdiffError

_REQUIRES_DIR_FD = pytest.mark.skipif(
    not _fs._SUPPORTS_DIR_FD,
    reason="directory FDs are not supported on this platform",
)

RULE_TEXT = "Write a short commit message in the imperative mood.\n"


def _remove_by_fd(name: str, expected: _project_rules.ProjectTarget) -> Path:
    return _project_remove._remove_project_by_fd(rules.projects_dir(), name, expected)


def _remove_by_path(name: str, expected: _project_rules.ProjectTarget) -> Path:
    target = None if expected._stage_name is not None else rules.existing_project_dir(name)
    return _project_remove._remove_project_by_path(target, name, expected)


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
        result = _remove_by_fd("app", target)

    assert result == project_dir
    assert not project_dir.exists()
    assert outside.read_text() == "keep"


def test_remove_project_by_fd_requires_both_fds(tmp_path: Path) -> None:
    expected = _project_rules.ProjectTarget(
        name="app", path=tmp_path / "app", dev=1, ino=2, _parent_fd=10, _dir_fd=None
    )
    with pytest.raises(AssertionError):
        _remove_by_fd("app", expected)


def test_remove_project_by_fd_verifies_root_and_dir_with_rule_false(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[tuple[object, ...]] = []
    expected = _project_rules.ProjectTarget(
        name="app", path=tmp_path / "app", dev=1, ino=2, _parent_fd=10, _dir_fd=11
    )

    monkeypatch.setattr(
        _project_rules,
        "_verify_projects_root_matches",
        lambda root, name, parent_fd, *, rule: seen.append(("root", name, parent_fd, rule)),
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

    monkeypatch.setattr(_project_rules, "_verify_dir_entry_matches", record_dir)

    with pytest.raises(GdiffError, match="stop"):
        _remove_by_fd("app", expected)

    assert seen == [
        ("root", "app", 10, False),
        ("dir", "app", 10, 1, 2, False),
    ]


def test_remove_project_by_fd_handles_rmdir_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    project_dir = tmp_path / "app"
    expected = _project_rules.ProjectTarget(
        name="app", path=project_dir, dev=1, ino=2, _parent_fd=10, _dir_fd=11
    )
    monkeypatch.setattr(_project_rules, "_verify_projects_root_matches", lambda *a, **k: None)
    monkeypatch.setattr(_project_rules, "_verify_dir_entry_matches", lambda *a, **k: None)
    monkeypatch.setattr(_fs, "_create_staging_dir_fd", lambda fd: (".gdiff-remove-test", 12))
    monkeypatch.setattr(_project_remove, "_write_remove_meta_fd", lambda *a, **k: None)
    monkeypatch.setattr(rules.os, "rename", lambda *a, **k: None)
    monkeypatch.setattr(
        rules.os,
        "stat",
        lambda *a, **k: SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2),
    )
    monkeypatch.setattr(_fs, "_remove_dir_contents", lambda fd, **k: None)
    monkeypatch.setattr(_fs, "_unlink_quietly", lambda *a, **k: None)
    monkeypatch.setattr(_fs, "_close_fd", lambda fd: None)
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: None)

    monkeypatch.setattr(
        rules.os, "rmdir", lambda name, *, dir_fd: (_ for _ in ()).throw(FileNotFoundError("gone"))
    )
    with pytest.raises(GdiffError) as excinfo:
        _remove_by_fd("app", expected)
    assert str(excinfo.value) == "Project 'app' no longer exists."
    assert excinfo.value.hint == "Run 'gdiff project list' to see existing projects."

    monkeypatch.setattr(
        rules.os, "rmdir", lambda name, *, dir_fd: (_ for _ in ()).throw(OSError("busy"))
    )
    with pytest.raises(GdiffError) as excinfo:
        _remove_by_fd("app", expected)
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
    real_remove_contents = _fs._remove_dir_contents

    def remove_and_recreate(dir_fd: int, *, defer_name: str | None = None) -> None:
        real_remove_contents(dir_fd, defer_name=defer_name)
        project_dir.mkdir()
        (project_dir / rules.RULE_FILENAME).write_text("new")

    monkeypatch.setattr(_fs, "_remove_dir_contents", remove_and_recreate)

    with rules.open_project_dir("app") as target:
        assert target is not None
        _remove_by_fd("app", target)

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
            _remove_by_fd("app", target)

    assert str(excinfo.value) == "Project 'app' changed while waiting for confirmation."
    assert project_dir.is_dir()
    assert (project_dir / rules.RULE_FILENAME).read_text() == "replacement"
    assert (projects / "old-app" / rules.RULE_FILENAME).read_text() == "old"
    assert sorted(p.name for p in projects.iterdir()) == ["app", "old-app"]


@_REQUIRES_DIR_FD
def test_remove_project_by_fd_reports_staged_entry_when_restore_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    project_dir = projects / "app"
    project_dir.mkdir(parents=True)
    (project_dir / rules.RULE_FILENAME).write_text("old")
    monkeypatch.setattr(_fs, "_restore_if_absent_fd", lambda *a: False)
    real_rename = os.rename

    def swap_then_rename(
        src: str, dst: str, *, src_dir_fd: int | None = None, dst_dir_fd: int | None = None
    ) -> None:
        if src == "app" and src_dir_fd is not None and dst_dir_fd is not None:
            real_rename(project_dir, projects / "old-app")
            project_dir.mkdir()
            (project_dir / rules.RULE_FILENAME).write_text("replacement")
        real_rename(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)

    monkeypatch.setattr(rules.os, "rename", swap_then_rename)

    with rules.open_project_dir("app") as target:
        assert target is not None
        with pytest.raises(GdiffError) as excinfo:
            _remove_by_fd("app", target)

    staged = [
        p / _project_remove._REMOVE_TARGET_NAME
        for p in projects.iterdir()
        if p.name.startswith(_fs._REMOVE_STAGE_PREFIX)
    ]
    assert len(staged) == 1
    assert (staged[0] / rules.RULE_FILENAME).read_text() == "replacement"
    assert str(excinfo.value) == "Project 'app' changed while waiting for confirmation."
    assert excinfo.value.hint is not None
    assert str(staged[0]) in excinfo.value.hint


def test_verify_staged_dir_fd_contracts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    no_parent = _project_rules.ProjectTarget(
        name="app", path=tmp_path / "app", dev=1, ino=2, _parent_fd=None, _dir_fd=11
    )
    with pytest.raises(AssertionError):
        _project_remove._verify_staged_dir_fd("app", ".stage", 12, "target", no_parent)

    expected = _fd_target(tmp_path)
    stat_calls: list[tuple[object, ...]] = []
    cleanup_calls: list[tuple[object, ...]] = []
    wrapper_calls: list[tuple[object, ...]] = []
    st_match = SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2)
    st_mismatch = SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=9, st_ino=2)

    monkeypatch.setattr(
        _project_remove.os,
        "stat",
        lambda path, *, dir_fd, follow_symlinks: (
            stat_calls.append((path, dir_fd, follow_symlinks)) or st_match
        ),
    )
    monkeypatch.setattr(
        _project_remove,
        "_cleanup_failed_stage_fd",
        lambda *a, **k: cleanup_calls.append((a, k)) or True,
    )
    monkeypatch.setattr(
        _project_remove,
        "_project_remove_failed_error",
        lambda *a, **k: wrapper_calls.append((a, k)) or GdiffError("wrapped"),
    )

    _project_remove._verify_staged_dir_fd("app", ".stage", 12, "target", expected)
    assert stat_calls == [("target", 12, False)]
    assert cleanup_calls == []
    assert wrapper_calls == []

    monkeypatch.setattr(_project_remove.os, "stat", lambda *a, **k: st_mismatch)
    with pytest.raises(GdiffError) as excinfo:
        _project_remove._verify_staged_dir_fd("app", ".stage", 12, "target", expected)
    assert str(excinfo.value) == "Project 'app' changed while waiting for confirmation."
    assert cleanup_calls == [((12, "target", 10, "app"), {"renamed": True})]
    assert wrapper_calls == []

    cleanup_calls.clear()
    monkeypatch.setattr(
        _project_remove,
        "_cleanup_failed_stage_fd",
        lambda *a, **k: cleanup_calls.append((a, k)) or False,
    )
    with pytest.raises(GdiffError, match="wrapped"):
        _project_remove._verify_staged_dir_fd("app", ".stage", 12, "target", expected)
    assert cleanup_calls == [((12, "target", 10, "app"), {"renamed": True})]
    assert len(wrapper_calls) == 1
    args, kwargs = wrapper_calls[0]
    assert args[0] == "app"
    assert args[1] == expected.path
    assert args[2] == expected.path.parent / ".stage"
    assert str(args[3]) == "Project 'app' changed while waiting for confirmation."
    assert kwargs == {"restored": False}


def test_remove_project_by_path_isolates_dir_and_preserves_replacement(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(rules, "_SUPPORTS_DIR_FD", False)
    projects = tmp_path / rules.PROJECTS_DIRNAME
    project_dir = projects / "app"
    project_dir.mkdir(parents=True)
    (project_dir / rules.RULE_FILENAME).write_text("old")
    real_rmtree = _fs.shutil.rmtree

    def recreate_before_rmtree(path: str | os.PathLike[str]) -> None:
        assert Path(path) != project_dir
        project_dir.mkdir()
        (project_dir / rules.RULE_FILENAME).write_text("new")
        real_rmtree(path)

    monkeypatch.setattr(_fs.shutil, "rmtree", recreate_before_rmtree)

    with rules.open_project_dir("app") as target:
        assert target is not None
        assert _remove_by_path("app", target) == project_dir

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
            _remove_by_path("app", target)

    assert str(excinfo.value) == "Project 'app' changed while waiting for confirmation."
    assert project_dir.is_dir()
    assert (project_dir / rules.RULE_FILENAME).read_text() == "replacement"
    assert (projects / "old-app" / rules.RULE_FILENAME).read_text() == "old"
    assert sorted(p.name for p in projects.iterdir()) == ["app", "old-app"]


def test_remove_project_by_fd_staging_contract(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    project_dir = tmp_path / "app"
    expected = _project_rules.ProjectTarget(
        name="app", path=project_dir, dev=1, ino=2, _parent_fd=10, _dir_fd=11
    )
    events: list[tuple[object, ...]] = []
    monkeypatch.setattr(_project_rules, "_verify_projects_root_matches", lambda *a, **k: None)
    monkeypatch.setattr(_project_rules, "_verify_dir_entry_matches", lambda *a, **k: None)
    monkeypatch.setattr(_fs, "_create_staging_dir_fd", lambda fd: (".gdiff-remove-test", 12))
    monkeypatch.setattr(
        _project_remove,
        "_write_remove_meta_fd",
        lambda stage_fd, name, dev, ino: events.append(("meta", stage_fd, name, dev, ino)),
    )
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
    monkeypatch.setattr(
        _fs,
        "_remove_dir_contents",
        lambda fd, *, defer_name=None: events.append(("contents", fd, defer_name)),
    )
    monkeypatch.setattr(
        rules.os, "rmdir", lambda name, *, dir_fd: events.append(("rmdir", name, dir_fd))
    )
    monkeypatch.setattr(
        _fs,
        "_unlink_quietly",
        lambda name, *, dir_fd=None: events.append(("unlink", name, dir_fd)),
    )
    monkeypatch.setattr(_fs, "_close_fd", lambda fd: events.append(("close", fd)))
    monkeypatch.setattr(
        _fs,
        "_rmdir_quietly",
        lambda name, *, dir_fd=None: events.append(("rmdir_quietly", name, dir_fd)),
    )

    assert _remove_by_fd("app", expected) == project_dir
    assert events == [
        ("meta", 12, "app", 1, 2),
        ("rename", "app", "target", 10, 12),
        ("stat", "target", 12, False),
        ("contents", 11, rules.RULE_FILENAME),
        ("rmdir", "target", 12),
        ("unlink", _project_remove._REMOVE_META_NAME, 12),
        ("close", 12),
        ("rmdir_quietly", ".gdiff-remove-test", 10),
    ]

    events.clear()
    monkeypatch.setattr(
        _fs,
        "_create_staging_dir_fd",
        lambda fd: (_ for _ in ()).throw(OSError("no space")),
    )
    with pytest.raises(GdiffError) as excinfo:
        _remove_by_fd("app", expected)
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
    expected = _project_rules.ProjectTarget(
        name="app", path=project_dir, dev=st.st_dev, ino=st.st_ino
    )
    stage_dir = project_dir.parent / ".gdiff-remove-test"
    events: list[tuple[object, ...]] = []

    monkeypatch.setattr(_fs, "_create_staging_dir_path", lambda parent: stage_dir)
    monkeypatch.setattr(
        _project_remove,
        "_write_remove_meta_path",
        lambda sdir, name, dev, ino: events.append(("meta", sdir, name, dev, ino)),
    )
    monkeypatch.setattr(rules.os, "rename", lambda src, dst: events.append(("rename", src, dst)))
    monkeypatch.setattr(rules.os, "lstat", lambda path: st)
    monkeypatch.setattr(
        _fs,
        "_remove_non_matching_entries_path",
        lambda target, skip_name: events.append(("non_rule", target)),
    )
    monkeypatch.setattr(
        _fs,
        "_rmtree_or_error",
        lambda target, *, display_path=None: (
            events.append(("rmtree", target, display_path)) or display_path or target
        ),
    )
    monkeypatch.setattr(
        _fs, "_unlink_quietly", lambda path, *, dir_fd=None: events.append(("unlink", path))
    )
    monkeypatch.setattr(
        _fs, "_rmdir_quietly", lambda path, *, dir_fd=None: events.append(("cleanup", path))
    )

    assert _remove_by_path("app", expected) == project_dir
    assert events == [
        ("meta", stage_dir, "app", st.st_dev, st.st_ino),
        ("rename", project_dir, stage_dir / "target"),
        ("non_rule", stage_dir / "target"),
        ("rmtree", stage_dir / "target", project_dir),
        ("unlink", stage_dir / _project_remove._REMOVE_META_NAME),
        ("cleanup", stage_dir),
    ]

    monkeypatch.setattr(
        rules.os, "rename", lambda src, dst: (_ for _ in ()).throw(FileNotFoundError("gone"))
    )
    with pytest.raises(GdiffError) as excinfo:
        _remove_by_path("app", expected)
    assert str(excinfo.value) == "Project 'app' no longer exists."
    assert excinfo.value.hint == "Run 'gdiff project list' to see existing projects."

    monkeypatch.setattr(rules.os, "rename", lambda src, dst: (_ for _ in ()).throw(OSError("busy")))
    with pytest.raises(GdiffError) as excinfo:
        _remove_by_path("app", expected)
    assert str(excinfo.value) == f"Cannot remove project directory {project_dir}: busy"

    events.clear()
    monkeypatch.setattr(
        _fs,
        "_create_staging_dir_path",
        lambda parent: (_ for _ in ()).throw(OSError("no space")),
    )
    with pytest.raises(GdiffError) as excinfo:
        _remove_by_path("app", expected)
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
        _remove_by_path("app", expected)
    assert str(excinfo.value) == "Project 'app' changed while waiting for confirmation."
    assert not rename_called


def test_remove_project_by_fd_restores_rule_on_oserror_after_rename(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    project_dir = projects / "app"
    project_dir.mkdir(parents=True)
    rule_file = project_dir / rules.RULE_FILENAME
    rule_file.write_text("keep me")
    extra_dir = project_dir / "zzz_extra"
    extra_dir.mkdir()
    (extra_dir / "data").write_text("stuck")

    real_unlink = os.unlink

    def fail_on_extra_data(path: str | bytes, *, dir_fd: int | None = None) -> None:
        if path == "data":
            raise PermissionError(errno.EACCES, "denied")
        real_unlink(path, dir_fd=dir_fd)

    monkeypatch.setattr(rules.os, "unlink", fail_on_extra_data)

    with rules.open_project_dir("app") as target:
        assert target is not None
        with pytest.raises(GdiffError) as excinfo:
            _remove_by_fd("app", target)

    assert excinfo.value.hint == "The project directory was restored."
    assert project_dir.is_dir()
    assert rule_file.read_text() == "keep me"
    assert [p.name for p in projects.iterdir()] == ["app"]


@_REQUIRES_DIR_FD
def test_remove_project_by_fd_restores_rule_on_keyboard_interrupt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    projects = tmp_path / rules.PROJECTS_DIRNAME
    project_dir = projects / "app"
    project_dir.mkdir(parents=True)
    rule_file = project_dir / rules.RULE_FILENAME
    rule_file.write_text("keep me")

    def interrupt(dir_fd: int, *, defer_name: str | None = None) -> None:
        raise KeyboardInterrupt("cancelled")

    monkeypatch.setattr(_fs, "_remove_dir_contents", interrupt)

    with rules.open_project_dir("app") as target:
        assert target is not None
        with pytest.raises(KeyboardInterrupt):
            _remove_by_fd("app", target)

    assert project_dir.is_dir()
    assert rule_file.read_text() == "keep me"
    assert [p.name for p in projects.iterdir()] == ["app"]


def test_remove_project_by_path_restores_rule_on_oserror_after_rename(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(rules, "_SUPPORTS_DIR_FD", False)
    projects = tmp_path / rules.PROJECTS_DIRNAME
    project_dir = projects / "app"
    project_dir.mkdir(parents=True)
    rule_file = project_dir / rules.RULE_FILENAME
    rule_file.write_text("keep me")
    (project_dir / "aaa_extra").write_text("stuck")

    real_unlink = os.unlink

    def fail_on_extra(path: str | os.PathLike[str]) -> None:
        if Path(path).name == "aaa_extra":
            raise PermissionError(errno.EACCES, "denied")
        real_unlink(path)

    monkeypatch.setattr(rules.os, "unlink", fail_on_extra)

    with rules.open_project_dir("app") as target:
        assert target is not None
        with pytest.raises(GdiffError) as excinfo:
            _remove_by_path("app", target)

    assert excinfo.value.hint == "The project directory was restored."
    assert project_dir.is_dir()
    assert rule_file.read_text() == "keep me"
    assert [p.name for p in projects.iterdir()] == ["app"]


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
        assert _remove_by_path("app", target) == project_dir

    assert not project_dir.exists()


def test_remove_project_by_path_handles_missing_and_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    expected = _project_rules.ProjectTarget(name="app", path=tmp_path / "app", dev=1, ino=2)

    with pytest.raises(GdiffError) as excinfo:
        _remove_by_path("app", expected)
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
        _remove_by_path("app", expected)
    assert str(excinfo.value) == "Project 'app' no longer exists."

    def raise_oserror(path: Path) -> object:
        if path == project_dir:
            raise OSError("perm")
        return real_lstat(path)

    monkeypatch.setattr(rules.os, "lstat", raise_oserror)
    with pytest.raises(GdiffError) as excinfo:
        _remove_by_path("app", expected)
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
    expected = _project_rules.ProjectTarget(name="app", path=project_dir, dev=1, ino=2)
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
        _remove_by_path("app", expected)

    assert str(excinfo.value) == "Project 'app' changed while waiting for confirmation."


def _make_pending_stage(
    root: Path, stage_name: str, project_name: str
) -> tuple[Path, os.stat_result]:
    stage_dir = root / stage_name
    staged_target = stage_dir / _project_remove._REMOVE_TARGET_NAME
    staged_target.mkdir(parents=True)
    st = os.lstat(staged_target)
    _project_remove._write_remove_meta_path(stage_dir, project_name, st.st_dev, st.st_ino)
    return stage_dir, st


def _fd_target(tmp_path: Path, **kwargs: object) -> _project_rules.ProjectTarget:
    values: dict[str, object] = {
        "name": "app",
        "path": tmp_path / "app",
        "dev": 1,
        "ino": 2,
        "_parent_fd": 10,
        "_dir_fd": 11,
    }
    values.update(kwargs)
    return _project_rules.ProjectTarget(**values)  # type: ignore[arg-type]


def _path_target(tmp_path: Path, **kwargs: object) -> _project_rules.ProjectTarget:
    values: dict[str, object] = {
        "name": "app",
        "path": tmp_path / "app",
        "dev": 1,
        "ino": 2,
    }
    values.update(kwargs)
    return _project_rules.ProjectTarget(**values)  # type: ignore[arg-type]


def test_encode_remove_meta_produces_compact_utf8_json() -> None:
    assert _project_remove._encode_remove_meta("app", 12, 34) == b'{"name":"app","dev":12,"ino":34}'


def test_encode_remove_meta_requests_utf8_codec(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str | None] = []

    class Encoded:
        def encode(self, encoding: str | None = None) -> bytes:
            seen.append(encoding)
            return b"encoded"

    monkeypatch.setattr(_project_remove.json, "dumps", lambda *a, **k: Encoded())

    assert _project_remove._encode_remove_meta("app", 1, 2) == b"encoded"
    assert seen == ["utf-8"]


def test_write_remove_meta_fd_uses_flags_mode_and_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[tuple[object, ...]] = []

    class FakeOs:
        O_WRONLY = 1
        O_CREAT = 2
        O_EXCL = 4
        O_NOFOLLOW = 8
        O_BINARY = 32

        @staticmethod
        def open(path: object, flags: int, mode: int = -1, *, dir_fd: int | None = None) -> int:
            events.append(("open", path, flags, mode, dir_fd))
            return 42

        @staticmethod
        def fsync(fd: int) -> None:
            events.append(("fsync", fd))

        @staticmethod
        def close(fd: int) -> None:
            events.append(("close", fd))

    monkeypatch.setattr(_project_remove, "os", FakeOs)
    monkeypatch.setattr(
        _project_remove,
        "_encode_remove_meta",
        lambda *args: events.append(("meta", args)) or b"data",
    )
    monkeypatch.setattr(_fs, "_write_all", lambda fd, data: events.append(("write", fd, data)))

    _project_remove._write_remove_meta_fd(12, "app", 7, 9)

    assert events == [
        ("meta", ("app", 7, 9)),
        ("open", "operation.json", 1 | 2 | 4 | 8 | 32, 0o600, 12),
        ("write", 42, b"data"),
        ("fsync", 42),
        ("close", 42),
    ]


def test_write_remove_meta_fd_closes_and_unlinks_on_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeOs:
        O_WRONLY = 1
        O_CREAT = 2
        O_EXCL = 4
        O_NOFOLLOW = 8
        O_BINARY = 32

        @staticmethod
        def open(path: object, flags: int, mode: int = -1, *, dir_fd: int | None = None) -> int:
            return 42

    monkeypatch.setattr(_project_remove, "os", FakeOs)
    monkeypatch.setattr(_project_remove, "_encode_remove_meta", lambda *a: b"data")
    monkeypatch.setattr(_fs, "_write_all", lambda fd, data: (_ for _ in ()).throw(OSError("full")))
    closed: list[int | None] = []
    unlinked: list[tuple[object, dict[str, object]]] = []
    monkeypatch.setattr(_fs, "_close_fd", closed.append)
    monkeypatch.setattr(
        _fs,
        "_unlink_quietly",
        lambda *args, **kwargs: unlinked.append((args, kwargs)),
    )

    with pytest.raises(OSError, match="full"):
        _project_remove._write_remove_meta_fd(12, "app", 7, 9)

    assert closed == [42]
    assert unlinked == [(("operation.json",), {"dir_fd": 12})]


def test_write_remove_meta_path_uses_flags_mode_and_arguments(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[tuple[object, ...]] = []

    class FakeOs:
        O_WRONLY = 1
        O_CREAT = 2
        O_EXCL = 4
        O_NOFOLLOW = 8
        O_BINARY = 32

        @staticmethod
        def open(path: object, flags: int, mode: int = -1) -> int:
            events.append(("open", path, flags, mode))
            return 42

        @staticmethod
        def fsync(fd: int) -> None:
            events.append(("fsync", fd))

        @staticmethod
        def close(fd: int) -> None:
            events.append(("close", fd))

    monkeypatch.setattr(_project_remove, "os", FakeOs)
    monkeypatch.setattr(
        _project_remove,
        "_encode_remove_meta",
        lambda *args: events.append(("meta", args)) or b"data",
    )
    monkeypatch.setattr(_fs, "_write_all", lambda fd, data: events.append(("write", fd, data)))
    stage_dir = tmp_path / "stage"

    _project_remove._write_remove_meta_path(stage_dir, "app", 7, 9)

    assert events == [
        ("meta", ("app", 7, 9)),
        ("open", stage_dir / "operation.json", 1 | 2 | 4 | 8 | 32, 0o600),
        ("write", 42, b"data"),
        ("fsync", 42),
        ("close", 42),
    ]


def test_write_remove_meta_path_closes_and_unlinks_on_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class FakeOs:
        O_WRONLY = 1
        O_CREAT = 2
        O_EXCL = 4
        O_NOFOLLOW = 8
        O_BINARY = 32

        @staticmethod
        def open(path: object, flags: int, mode: int = -1) -> int:
            return 42

    monkeypatch.setattr(_project_remove, "os", FakeOs)
    monkeypatch.setattr(_project_remove, "_encode_remove_meta", lambda *a: b"data")
    monkeypatch.setattr(_fs, "_write_all", lambda fd, data: (_ for _ in ()).throw(OSError("full")))
    closed: list[int | None] = []
    unlinked: list[object] = []
    monkeypatch.setattr(_fs, "_close_fd", closed.append)
    monkeypatch.setattr(_fs, "_unlink_quietly", lambda path, **kwargs: unlinked.append(path))
    stage_dir = tmp_path / "stage"

    with pytest.raises(OSError, match="full"):
        _project_remove._write_remove_meta_path(stage_dir, "app", 7, 9)

    assert closed == [42]
    assert unlinked == [stage_dir / "operation.json"]


def test_read_remove_meta_parses_valid_meta(tmp_path: Path) -> None:
    (tmp_path / _project_remove._REMOVE_META_NAME).write_text(
        '{"name":"app","dev":11,"ino":22}', encoding="utf-8"
    )

    assert _project_remove._read_remove_meta(tmp_path) == ("app", 11, 22)


def test_read_remove_meta_reads_with_explicit_utf8_encoding(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[str | None] = []
    monkeypatch.setattr(_fs, "_is_file", lambda path: True)

    def fake_read_text(self: Path, *, encoding: str | None = None) -> str:
        seen.append(encoding)
        return '{"name":"app","dev":1,"ino":2}'

    monkeypatch.setattr(Path, "read_text", fake_read_text)

    assert _project_remove._read_remove_meta(tmp_path) == ("app", 1, 2)
    assert seen == ["utf-8"]


def test_read_remove_meta_rejects_invalid_project_name(tmp_path: Path) -> None:
    (tmp_path / _project_remove._REMOVE_META_NAME).write_text(
        '{"name":"a/b","dev":1,"ino":2}', encoding="utf-8"
    )

    assert _project_remove._read_remove_meta(tmp_path) is None


@pytest.mark.parametrize("field", ["dev", "ino"])
@pytest.mark.parametrize("bad_value", [True, "11"])
def test_read_remove_meta_rejects_invalid_identity_values(
    tmp_path: Path, field: str, bad_value: object
) -> None:
    raw: dict[str, object] = {"name": "app", "dev": 11, "ino": 22}
    raw[field] = bad_value
    (tmp_path / _project_remove._REMOVE_META_NAME).write_text(json.dumps(raw), encoding="utf-8")

    assert (
        _project_remove._read_remove_meta(tmp_path) == ("app", None, 22)
        if field == "dev"
        else (_project_remove._read_remove_meta(tmp_path) == ("app", 11, None))
    )


def test_pending_removal_from_dir_requires_real_stage_and_target(tmp_path: Path) -> None:
    stage_dir = tmp_path / ".gdiff-remove-stage"
    stage_dir.mkdir()
    _project_remove._write_remove_meta_path(stage_dir, "app", 1, 2)

    assert _project_remove._pending_removal_from_dir(stage_dir, None) is None

    (stage_dir / _project_remove._REMOVE_TARGET_NAME).write_text("not a dir")
    assert _project_remove._pending_removal_from_dir(stage_dir, None) is None


def test_find_pending_removals_filters_by_name(tmp_path: Path) -> None:
    other, _ = _make_pending_stage(tmp_path, ".gdiff-remove-aaaa", "other")
    wanted, _ = _make_pending_stage(tmp_path, ".gdiff-remove-bbbb", "app")

    found = _project_remove._find_pending_removals(tmp_path, "app")

    assert [item[0] for item in found] == [wanted]
    assert all(item[0] != other for item in found)


def test_find_pending_removals_sorts_by_name_then_stage(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    first = tmp_path / ".gdiff-remove-a"
    second = tmp_path / ".gdiff-remove-b"
    item_first = (first, "z", 1, 2)
    item_second = (second, "a", 99, 2)
    mapping = {first: item_first, second: item_second}
    monkeypatch.setattr(_fs, "_is_dir", lambda path: True)
    monkeypatch.setattr(Path, "iterdir", lambda self: [first, second])
    monkeypatch.setattr(
        _project_remove,
        "_pending_removal_from_dir",
        lambda entry, name: mapping[entry],
    )

    assert _project_remove._find_pending_removals(tmp_path) == [item_second, item_first]


def test_project_remove_failed_error_uses_expected_messages_and_hints(
    tmp_path: Path,
) -> None:
    display = tmp_path / "app"
    stage = tmp_path / "stage"

    restored = _project_remove._project_remove_failed_error(
        "app", display, stage, OSError("boom"), restored=True
    )
    assert str(restored) == f"Cannot remove project directory {display}: boom"
    assert restored.hint == "The project directory was restored."

    staged = _project_remove._project_remove_failed_error(
        "app", display, stage, OSError("boom"), restored=False
    )
    assert str(staged) == f"Cannot remove project directory {display}: boom"
    assert staged.hint == (
        f"Remaining contents stay staged at {stage / 'target'}. "
        "Run 'gdiff project remove app' to retry removal."
    )

    unwrapped = _project_remove._project_remove_failed_error(
        "app", display, None, GdiffError("inner"), restored=False
    )
    assert str(unwrapped) == "inner"
    assert unwrapped.hint is None


def test_pending_project_target_requires_matching_removal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[tuple[Path, str | None]] = []
    monkeypatch.setattr(
        _project_remove,
        "_find_pending_removals",
        lambda root, name: seen.append((root, name)) or [],
    )

    with pytest.raises(GdiffError) as excinfo:
        _project_remove._pending_project_target(tmp_path, "app")

    assert str(excinfo.value) == "Project 'app' not found."
    assert excinfo.value.hint == "Run 'gdiff project list' to see existing projects."
    assert seen == [(tmp_path, "app")]


def test_pending_project_target_cleans_stage_when_target_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stage_dir = tmp_path / ".gdiff-remove-stage"
    removed: list[tuple[object, dict[str, object]]] = []
    rmdirs: list[tuple[object, dict[str, object]]] = []
    monkeypatch.setattr(
        _project_remove,
        "_find_pending_removals",
        lambda root, name: [(stage_dir, "app", 1, 2)],
    )
    monkeypatch.setattr(
        _project_remove.os,
        "lstat",
        lambda path: (_ for _ in ()).throw(FileNotFoundError("gone")),
    )
    monkeypatch.setattr(
        _fs,
        "_unlink_quietly",
        lambda *args, **kwargs: removed.append((args, kwargs)),
    )
    monkeypatch.setattr(
        _fs,
        "_rmdir_quietly",
        lambda *args, **kwargs: rmdirs.append((args, kwargs)),
    )

    with pytest.raises(GdiffError) as excinfo:
        _project_remove._pending_project_target(tmp_path, "app")

    assert str(excinfo.value) == "Project 'app' not found."
    assert excinfo.value.hint == "Run 'gdiff project list' to see existing projects."
    assert removed == [((stage_dir / "operation.json",), {})]
    assert rmdirs == [((stage_dir,), {})]


def test_pending_project_target_wraps_lstat_oserror_with_args(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stage_dir = tmp_path / ".gdiff-remove-stage"
    error = OSError("perm")
    monkeypatch.setattr(
        _project_remove,
        "_find_pending_removals",
        lambda root, name: [(stage_dir, "app", 1, 2)],
    )
    monkeypatch.setattr(
        _project_remove.os,
        "lstat",
        lambda path: (_ for _ in ()).throw(error),
    )
    calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
    monkeypatch.setattr(
        _project_remove,
        "_project_remove_failed_error",
        lambda *args, **kwargs: calls.append((args, kwargs)) or GdiffError("wrapped"),
    )

    with pytest.raises(GdiffError, match="wrapped"):
        _project_remove._pending_project_target(tmp_path, "app")

    assert calls == [(("app", tmp_path / "app", stage_dir, error), {"restored": False})]


@pytest.mark.parametrize(
    ("st_mode", "st_dev", "st_ino", "meta_dev", "meta_ino"),
    [
        (stat.S_IFLNK | 0o777, 1, 2, 1, 2),
        (stat.S_IFDIR | 0o755, 9, 2, 1, 2),
        (stat.S_IFDIR | 0o755, 1, 9, 1, 2),
        (stat.S_IFDIR | 0o755, 1, 2, 9, 2),
        (stat.S_IFDIR | 0o755, 1, 2, 1, 9),
    ],
)
def test_pending_project_target_rejects_changed_target(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    st_mode: int,
    st_dev: int,
    st_ino: int,
    meta_dev: int,
    meta_ino: int,
) -> None:
    stage_dir = tmp_path / ".gdiff-remove-stage"
    monkeypatch.setattr(
        _project_remove,
        "_find_pending_removals",
        lambda root, name: [(stage_dir, "app", meta_dev, meta_ino)],
    )
    monkeypatch.setattr(
        _project_remove.os,
        "lstat",
        lambda path: SimpleNamespace(st_mode=st_mode, st_dev=st_dev, st_ino=st_ino),
    )

    with pytest.raises(GdiffError) as excinfo:
        _project_remove._pending_project_target(tmp_path, "app")

    assert str(excinfo.value) == "Project 'app' changed while waiting for confirmation."


def test_pending_project_target_returns_target_with_stage(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stage_dir = tmp_path / ".gdiff-remove-stage"
    monkeypatch.setattr(
        _project_remove,
        "_find_pending_removals",
        lambda root, name: [(stage_dir, "app", 1, 2)],
    )
    monkeypatch.setattr(
        _project_remove.os,
        "lstat",
        lambda path: SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2),
    )

    assert _project_remove._pending_project_target(tmp_path, "app") == (
        _project_rules.ProjectTarget(
            name="app",
            path=tmp_path / "app",
            dev=1,
            ino=2,
            _stage_name=stage_dir.name,
        )
    )


# write_remove_meta defaults


def test_write_remove_meta_fd_defaults_o_binary_to_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[object, ...]] = []

    class FakeOs:
        O_WRONLY = 2
        O_CREAT = 4
        O_EXCL = 8
        O_NOFOLLOW = 16

        @staticmethod
        def open(path: object, flags: int, mode: int = -1, *, dir_fd: int | None = None) -> int:
            seen.append(("open", path, flags, mode, dir_fd))
            return 42

        @staticmethod
        def fsync(fd: int) -> None:
            seen.append(("fsync", fd))

        @staticmethod
        def close(fd: int) -> None:
            seen.append(("close", fd))

    monkeypatch.setattr(_project_remove, "os", FakeOs)
    monkeypatch.setattr(_project_remove, "_encode_remove_meta", lambda *a: b"data")
    monkeypatch.setattr(_fs, "_write_all", lambda fd, data: seen.append(("write", fd, data)))

    _project_remove._write_remove_meta_fd(12, "app", 7, 9)

    assert seen[0] == ("open", "operation.json", 2 | 4 | 8 | 16, 0o600, 12)


def test_write_remove_meta_path_defaults_optional_flags_to_zero(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[tuple[object, ...]] = []

    class FakeOs:
        O_WRONLY = 2
        O_CREAT = 4
        O_EXCL = 8

        @staticmethod
        def open(path: object, flags: int, mode: int = -1) -> int:
            seen.append(("open", path, flags, mode))
            return 42

        @staticmethod
        def fsync(fd: int) -> None:
            seen.append(("fsync", fd))

        @staticmethod
        def close(fd: int) -> None:
            seen.append(("close", fd))

    monkeypatch.setattr(_project_remove, "os", FakeOs)
    monkeypatch.setattr(_project_remove, "_encode_remove_meta", lambda *a: b"data")
    monkeypatch.setattr(_fs, "_write_all", lambda fd, data: seen.append(("write", fd, data)))
    stage_dir = tmp_path / "stage"

    _project_remove._write_remove_meta_path(stage_dir, "app", 7, 9)

    assert seen[0] == ("open", stage_dir / "operation.json", 2 | 4 | 8, 0o600)


# cleanup_failed_stage_fd


def test_cleanup_failed_stage_fd_without_stage_fd(monkeypatch: pytest.MonkeyPatch) -> None:
    restored_calls: list[object] = []
    unlink_calls: list[object] = []
    monkeypatch.setattr(_fs, "_restore_if_absent_fd", lambda *a: restored_calls.append(a) or False)
    monkeypatch.setattr(_fs, "_unlink_quietly", lambda *a, **k: unlink_calls.append((a, k)))

    assert (
        _project_remove._cleanup_failed_stage_fd(None, "target", 10, "app", renamed=True) is False
    )
    assert restored_calls == []
    assert unlink_calls == []


def test_cleanup_failed_stage_fd_does_not_restore_without_rename(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    restored_calls: list[object] = []
    unlink_calls: list[object] = []
    monkeypatch.setattr(_fs, "_restore_if_absent_fd", lambda *a: restored_calls.append(a) or True)
    monkeypatch.setattr(_fs, "_unlink_quietly", lambda *a, **k: unlink_calls.append((a, k)))

    assert _project_remove._cleanup_failed_stage_fd(12, "target", 10, "app", renamed=False) is False
    assert restored_calls == []
    assert unlink_calls == [(("operation.json",), {"dir_fd": 12})]


def test_cleanup_failed_stage_fd_unlinks_meta_based_on_renamed_and_restored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    restored_calls: list[object] = []
    unlink_calls: list[object] = []
    restore_result = False
    monkeypatch.setattr(
        _fs, "_restore_if_absent_fd", lambda *a: restored_calls.append(a) or restore_result
    )
    monkeypatch.setattr(_fs, "_unlink_quietly", lambda *a, **k: unlink_calls.append((a, k)))

    assert _project_remove._cleanup_failed_stage_fd(12, "target", 10, "app", renamed=True) is False
    assert restored_calls == [(12, "target", 10, "app")]
    assert unlink_calls == []

    unlink_calls.clear()
    restore_result = True
    assert _project_remove._cleanup_failed_stage_fd(12, "target", 10, "app", renamed=True) is True
    assert unlink_calls == [(("operation.json",), {"dir_fd": 12})]


# cleanup_failed_stage_path


def test_cleanup_failed_stage_path_without_stage_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    restored_calls: list[object] = []
    unlink_calls: list[object] = []
    monkeypatch.setattr(
        _fs, "_restore_if_absent_path", lambda *a: restored_calls.append(a) or False
    )
    monkeypatch.setattr(_fs, "_unlink_quietly", lambda *a, **k: unlink_calls.append((a, k)))

    assert (
        _project_remove._cleanup_failed_stage_path(
            None, tmp_path / "target", tmp_path / "app", renamed=True
        )
        is False
    )
    assert restored_calls == []
    assert unlink_calls == []


def test_cleanup_failed_stage_path_requires_renamed_and_staged_target(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    restored_calls: list[object] = []
    unlink_calls: list[object] = []
    monkeypatch.setattr(_fs, "_restore_if_absent_path", lambda *a: restored_calls.append(a) or True)
    monkeypatch.setattr(_fs, "_unlink_quietly", lambda *a, **k: unlink_calls.append((a, k)))
    stage_dir = tmp_path / "stage"
    staged = stage_dir / "target"
    target = tmp_path / "app"

    assert (
        _project_remove._cleanup_failed_stage_path(stage_dir, staged, target, renamed=False)
        is False
    )
    assert restored_calls == []
    assert unlink_calls == [((stage_dir / "operation.json",), {})]

    unlink_calls.clear()
    assert (
        _project_remove._cleanup_failed_stage_path(stage_dir, None, target, renamed=True) is False
    )
    assert restored_calls == []
    assert unlink_calls == []


def test_cleanup_failed_stage_path_unlinks_meta_based_on_renamed_and_restored(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    restored_calls: list[object] = []
    unlink_calls: list[object] = []
    restore_result = False
    monkeypatch.setattr(
        _fs, "_restore_if_absent_path", lambda *a: restored_calls.append(a) or restore_result
    )
    monkeypatch.setattr(_fs, "_unlink_quietly", lambda *a, **k: unlink_calls.append((a, k)))
    stage_dir = tmp_path / "stage"
    staged = stage_dir / "target"
    target = tmp_path / "app"

    assert (
        _project_remove._cleanup_failed_stage_path(stage_dir, staged, target, renamed=True) is False
    )
    assert restored_calls == [(staged, target)]
    assert unlink_calls == []

    unlink_calls.clear()
    restore_result = True
    assert (
        _project_remove._cleanup_failed_stage_path(stage_dir, staged, target, renamed=True) is True
    )
    assert unlink_calls == [((stage_dir / "operation.json",), {})]


# remove_project_by_fd


def test_remove_project_by_fd_resume_passes_name_and_expected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _fd_target(tmp_path, _stage_name=".stage")
    seen: list[tuple[str, _project_rules.ProjectTarget]] = []
    monkeypatch.setattr(
        _project_remove,
        "_resume_remove_project_by_fd",
        lambda name, target: seen.append((name, target)) or target.path,
    )

    assert _remove_by_fd("app", expected) == expected.path
    assert seen == [("app", expected)]


def test_remove_project_by_fd_error_before_rename_cleanup_and_wrap_args(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _fd_target(tmp_path)
    error = OSError("meta")
    cleanup_calls: list[tuple[object, object]] = []
    wrapper_calls: list[tuple[object, object]] = []
    closed: list[object] = []
    rmdirs: list[tuple[object, object]] = []
    monkeypatch.setattr(_project_rules, "_verify_projects_root_matches", lambda *a, **k: None)
    monkeypatch.setattr(_project_rules, "_verify_dir_entry_matches", lambda *a, **k: None)
    monkeypatch.setattr(_fs, "_create_staging_dir_fd", lambda fd: (".stage", 12))
    monkeypatch.setattr(
        _project_remove, "_write_remove_meta_fd", lambda *a, **k: (_ for _ in ()).throw(error)
    )
    monkeypatch.setattr(
        _project_remove.os,
        "rename",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not rename")),
    )
    monkeypatch.setattr(
        _project_remove,
        "_cleanup_failed_stage_fd",
        lambda *a, **k: cleanup_calls.append((a, k)) or False,
    )
    monkeypatch.setattr(
        _project_remove,
        "_project_remove_failed_error",
        lambda *a, **k: wrapper_calls.append((a, k)) or GdiffError("wrapped"),
    )
    monkeypatch.setattr(_fs, "_close_fd", lambda fd: closed.append(fd))
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: rmdirs.append((a, k)))

    with pytest.raises(GdiffError, match="wrapped"):
        _remove_by_fd("app", expected)

    assert cleanup_calls == [((12, "target", 10, "app"), {"renamed": False})]
    assert wrapper_calls == [(("app", expected.path, None, error), {"restored": False})]
    assert closed == [12]
    assert rmdirs == [((".stage",), {"dir_fd": 10})]


def test_remove_project_by_fd_oserror_after_rename_reports_stage(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _fd_target(tmp_path)
    error = OSError("busy")
    cleanup_calls: list[tuple[object, object]] = []
    wrapper_calls: list[tuple[object, object]] = []
    monkeypatch.setattr(_project_rules, "_verify_projects_root_matches", lambda *a, **k: None)
    monkeypatch.setattr(_project_rules, "_verify_dir_entry_matches", lambda *a, **k: None)
    monkeypatch.setattr(_fs, "_create_staging_dir_fd", lambda fd: (".stage", 12))
    monkeypatch.setattr(_project_remove, "_write_remove_meta_fd", lambda *a, **k: None)
    monkeypatch.setattr(_project_remove.os, "rename", lambda *a, **k: None)
    monkeypatch.setattr(
        _project_remove.os,
        "stat",
        lambda *a, **k: SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2),
    )
    monkeypatch.setattr(
        _fs,
        "_remove_dir_contents",
        lambda *a, **k: (_ for _ in ()).throw(error),
    )
    monkeypatch.setattr(
        _project_remove,
        "_cleanup_failed_stage_fd",
        lambda *a, **k: cleanup_calls.append((a, k)) or False,
    )
    monkeypatch.setattr(
        _project_remove,
        "_project_remove_failed_error",
        lambda *a, **k: wrapper_calls.append((a, k)) or GdiffError("wrapped"),
    )
    monkeypatch.setattr(_fs, "_close_fd", lambda fd: None)
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: None)

    with pytest.raises(GdiffError, match="wrapped"):
        _remove_by_fd("app", expected)

    assert cleanup_calls == [((12, "target", 10, "app"), {"renamed": True})]
    assert wrapper_calls == [
        (("app", expected.path, expected.path.parent / ".stage", error), {"restored": False})
    ]


def test_remove_project_by_fd_changed_target_cleanup_args(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _fd_target(tmp_path)
    cleanup_calls: list[tuple[object, object]] = []
    monkeypatch.setattr(_project_rules, "_verify_projects_root_matches", lambda *a, **k: None)
    monkeypatch.setattr(_project_rules, "_verify_dir_entry_matches", lambda *a, **k: None)
    monkeypatch.setattr(_fs, "_create_staging_dir_fd", lambda fd: (".stage", 12))
    monkeypatch.setattr(_project_remove, "_write_remove_meta_fd", lambda *a, **k: None)
    monkeypatch.setattr(_project_remove.os, "rename", lambda *a, **k: None)
    monkeypatch.setattr(
        _project_remove.os,
        "stat",
        lambda *a, **k: SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=9, st_ino=2),
    )
    monkeypatch.setattr(
        _fs,
        "_remove_dir_contents",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not remove")),
    )
    monkeypatch.setattr(
        _project_remove,
        "_cleanup_failed_stage_fd",
        lambda *a, **k: cleanup_calls.append((a, k)) or True,
    )
    monkeypatch.setattr(
        _project_remove,
        "_project_remove_failed_error",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not wrap")),
    )
    monkeypatch.setattr(_fs, "_close_fd", lambda fd: None)
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: None)

    with pytest.raises(GdiffError) as excinfo:
        _remove_by_fd("app", expected)

    assert str(excinfo.value) == "Project 'app' changed while waiting for confirmation."
    assert cleanup_calls == [
        ((12, "target", 10, "app"), {"renamed": True}),
        ((12, "target", 10, "app"), {"renamed": True}),
    ]


def test_remove_project_by_fd_file_not_found_after_rename_unlinks_meta(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _fd_target(tmp_path)
    error = FileNotFoundError("gone")
    unlink_calls: list[tuple[object, object]] = []
    monkeypatch.setattr(_project_rules, "_verify_projects_root_matches", lambda *a, **k: None)
    monkeypatch.setattr(_project_rules, "_verify_dir_entry_matches", lambda *a, **k: None)
    monkeypatch.setattr(_fs, "_create_staging_dir_fd", lambda fd: (".stage", 12))
    monkeypatch.setattr(_project_remove, "_write_remove_meta_fd", lambda *a, **k: None)
    monkeypatch.setattr(_project_remove.os, "rename", lambda *a, **k: None)
    monkeypatch.setattr(
        _project_remove.os,
        "stat",
        lambda *a, **k: SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2),
    )
    monkeypatch.setattr(
        _fs,
        "_remove_dir_contents",
        lambda *a, **k: (_ for _ in ()).throw(error),
    )
    monkeypatch.setattr(_fs, "_unlink_quietly", lambda *a, **k: unlink_calls.append((a, k)))
    monkeypatch.setattr(_fs, "_close_fd", lambda fd: None)
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: None)

    with pytest.raises(GdiffError) as excinfo:
        _remove_by_fd("app", expected)

    assert str(excinfo.value) == "Project 'app' no longer exists."
    assert excinfo.value.hint == "Run 'gdiff project list' to see existing projects."
    assert unlink_calls == [(("operation.json",), {"dir_fd": 12})]


def test_remove_project_by_fd_file_not_found_before_rename_skips_meta_unlink(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _fd_target(tmp_path)
    error = FileNotFoundError("gone")
    unlink_calls: list[tuple[object, object]] = []
    monkeypatch.setattr(_project_rules, "_verify_projects_root_matches", lambda *a, **k: None)
    monkeypatch.setattr(_project_rules, "_verify_dir_entry_matches", lambda *a, **k: None)
    monkeypatch.setattr(_fs, "_create_staging_dir_fd", lambda fd: (".stage", 12))
    monkeypatch.setattr(
        _project_remove, "_write_remove_meta_fd", lambda *a, **k: (_ for _ in ()).throw(error)
    )
    monkeypatch.setattr(
        _project_remove.os,
        "rename",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not rename")),
    )
    monkeypatch.setattr(_fs, "_unlink_quietly", lambda *a, **k: unlink_calls.append((a, k)))
    monkeypatch.setattr(_fs, "_close_fd", lambda fd: None)
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: None)

    with pytest.raises(GdiffError):
        _remove_by_fd("app", expected)

    assert unlink_calls == []


def test_remove_project_by_fd_oserror_with_missing_stage_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _fd_target(tmp_path)
    error = OSError("busy")
    wrapper_calls: list[tuple[object, object]] = []
    monkeypatch.setattr(_project_rules, "_verify_projects_root_matches", lambda *a, **k: None)
    monkeypatch.setattr(_project_rules, "_verify_dir_entry_matches", lambda *a, **k: None)
    monkeypatch.setattr(_fs, "_create_staging_dir_fd", lambda fd: (None, 12))
    monkeypatch.setattr(_project_remove, "_write_remove_meta_fd", lambda *a, **k: None)
    monkeypatch.setattr(_project_remove.os, "rename", lambda *a, **k: None)
    monkeypatch.setattr(
        _project_remove.os,
        "stat",
        lambda *a, **k: SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2),
    )
    monkeypatch.setattr(
        _fs,
        "_remove_dir_contents",
        lambda *a, **k: (_ for _ in ()).throw(error),
    )
    monkeypatch.setattr(
        _project_remove,
        "_cleanup_failed_stage_fd",
        lambda *a, **k: False,
    )
    monkeypatch.setattr(
        _project_remove,
        "_project_remove_failed_error",
        lambda *a, **k: wrapper_calls.append((a, k)) or GdiffError("wrapped"),
    )
    monkeypatch.setattr(_fs, "_close_fd", lambda fd: None)
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: None)

    with pytest.raises(GdiffError, match="wrapped"):
        _remove_by_fd("app", expected)

    assert wrapper_calls == [(("app", expected.path, None, error), {"restored": False})]


# resume_remove_project_by_fd


def test_resume_remove_project_by_fd_success_contract(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _fd_target(tmp_path, _stage_name=".stage")
    events: list[tuple[object, ...]] = []
    target_stat = SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2)

    class FakeOs:
        O_RDONLY = 0x10
        O_DIRECTORY = 0x20
        O_NOFOLLOW = 0x40

        @staticmethod
        def open(path: object, flags: int, *, dir_fd: int | None = None) -> int:
            events.append(("open", path, flags, dir_fd))
            return 12

        @staticmethod
        def stat(
            path: object, *, dir_fd: int | None = None, follow_symlinks: bool = True
        ) -> object:
            events.append(("stat", path, dir_fd, follow_symlinks))
            return target_stat

        @staticmethod
        def rmdir(name: object, *, dir_fd: int | None = None) -> None:
            events.append(("rmdir", name, dir_fd))

    monkeypatch.setattr(_project_remove, "os", FakeOs)
    monkeypatch.setattr(
        _fs,
        "_remove_dir_contents",
        lambda fd, *, defer_name=None: events.append(("contents", fd, defer_name)),
    )
    monkeypatch.setattr(
        _fs,
        "_unlink_quietly",
        lambda *a, **k: events.append(("unlink", a, k)),
    )
    monkeypatch.setattr(_fs, "_close_fd", lambda fd: events.append(("close", fd)))
    monkeypatch.setattr(
        _fs,
        "_rmdir_quietly",
        lambda *a, **k: events.append(("rmdir_quietly", a, k)),
    )

    assert _project_remove._resume_remove_project_by_fd("app", expected) == expected.path
    assert events == [
        ("open", ".stage", 0x10 | 0x20 | 0x40, 10),
        ("stat", "target", 12, False),
        ("contents", 11, _project_rules.RULE_FILENAME),
        ("rmdir", "target", 12),
        ("unlink", ("operation.json",), {"dir_fd": 12}),
        ("close", 12),
        ("rmdir_quietly", (".stage",), {"dir_fd": 10}),
    ]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"_parent_fd": 10, "_dir_fd": None, "_stage_name": ".stage"},
        {"_parent_fd": None, "_dir_fd": 11, "_stage_name": ".stage"},
    ],
)
def test_resume_remove_project_by_fd_requires_parent_dir_and_stage(
    tmp_path: Path, kwargs: dict[str, object]
) -> None:
    expected = _fd_target(tmp_path, **kwargs)

    with pytest.raises(AssertionError):
        _project_remove._resume_remove_project_by_fd("app", expected)


def test_resume_remove_project_by_fd_missing_stage_on_open(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _fd_target(tmp_path, _stage_name=".stage")
    unlink_calls: list[tuple[object, object]] = []
    close_calls: list[object] = []
    rmdir_calls: list[tuple[object, object]] = []
    monkeypatch.setattr(
        _project_remove,
        "os",
        SimpleNamespace(
            O_RDONLY=1,
            O_DIRECTORY=2,
            O_NOFOLLOW=4,
            open=lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("gone")),
        ),
    )
    monkeypatch.setattr(_fs, "_unlink_quietly", lambda *a, **k: unlink_calls.append((a, k)))
    monkeypatch.setattr(_fs, "_close_fd", lambda fd: close_calls.append(fd))
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: rmdir_calls.append((a, k)))

    with pytest.raises(GdiffError) as excinfo:
        _project_remove._resume_remove_project_by_fd("app", expected)

    assert str(excinfo.value) == "Project 'app' no longer exists."
    assert excinfo.value.hint == "Run 'gdiff project list' to see existing projects."
    assert unlink_calls == []
    assert close_calls == [None]
    assert rmdir_calls == [((".stage",), {"dir_fd": 10})]


def test_resume_remove_project_by_fd_missing_staged_target_unlinks_meta(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _fd_target(tmp_path, _stage_name=".stage")
    unlink_calls: list[tuple[object, object]] = []
    close_calls: list[object] = []
    rmdir_calls: list[tuple[object, object]] = []
    fake_os = SimpleNamespace(
        O_RDONLY=1,
        O_DIRECTORY=2,
        O_NOFOLLOW=4,
        open=lambda *a, **k: 12,
        stat=lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("gone")),
    )
    monkeypatch.setattr(_project_remove, "os", fake_os)
    monkeypatch.setattr(_fs, "_unlink_quietly", lambda *a, **k: unlink_calls.append((a, k)))
    monkeypatch.setattr(_fs, "_close_fd", lambda fd: close_calls.append(fd))
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: rmdir_calls.append((a, k)))

    with pytest.raises(GdiffError) as excinfo:
        _project_remove._resume_remove_project_by_fd("app", expected)

    assert str(excinfo.value) == "Project 'app' no longer exists."
    assert excinfo.value.hint == "Run 'gdiff project list' to see existing projects."
    assert unlink_calls == [(("operation.json",), {"dir_fd": 12})]
    assert close_calls == [12]
    assert rmdir_calls == [((".stage",), {"dir_fd": 10})]


def test_resume_remove_project_by_fd_wraps_stat_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _fd_target(tmp_path, _stage_name=".stage")
    error = OSError("perm")
    wrapper_calls: list[tuple[object, object]] = []
    close_calls: list[object] = []
    rmdir_calls: list[tuple[object, object]] = []
    monkeypatch.setattr(
        _project_remove,
        "os",
        SimpleNamespace(
            O_RDONLY=1,
            O_DIRECTORY=2,
            O_NOFOLLOW=4,
            open=lambda *a, **k: 12,
            stat=lambda *a, **k: (_ for _ in ()).throw(error),
        ),
    )
    monkeypatch.setattr(
        _project_remove,
        "_project_remove_failed_error",
        lambda *a, **k: wrapper_calls.append((a, k)) or GdiffError("wrapped"),
    )
    monkeypatch.setattr(_fs, "_close_fd", lambda fd: close_calls.append(fd))
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: rmdir_calls.append((a, k)))

    with pytest.raises(GdiffError, match="wrapped"):
        _project_remove._resume_remove_project_by_fd("app", expected)

    assert wrapper_calls == [
        (("app", expected.path, expected.path.parent / ".stage", error), {"restored": False})
    ]
    assert close_calls == [12]
    assert rmdir_calls == [((".stage",), {"dir_fd": 10})]


def test_resume_remove_project_by_fd_rejects_changed_target_with_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _fd_target(tmp_path, _stage_name=".stage")
    monkeypatch.setattr(
        _project_remove,
        "os",
        SimpleNamespace(
            O_RDONLY=1,
            O_DIRECTORY=2,
            O_NOFOLLOW=4,
            open=lambda *a, **k: 12,
            stat=lambda *a, **k: SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=9, st_ino=2),
        ),
    )
    monkeypatch.setattr(_fs, "_close_fd", lambda fd: None)
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: None)

    with pytest.raises(GdiffError) as excinfo:
        _project_remove._resume_remove_project_by_fd("app", expected)

    assert str(excinfo.value) == "Project 'app' changed while waiting for confirmation."
    assert excinfo.value.hint == (
        "Nothing was removed. Run 'gdiff project remove app' again to review it."
    )


# remove_staged_dir_path


def test_remove_staged_dir_path_changed_target_cleanup_args(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "app"
    stage_dir = tmp_path / ".stage"
    staged_target = stage_dir / "target"
    expected = _path_target(tmp_path, dev=1, ino=2)
    cleanup_calls: list[tuple[object, object]] = []
    monkeypatch.setattr(
        _project_remove,
        "os",
        SimpleNamespace(
            lstat=lambda path: SimpleNamespace(st_mode=stat.S_IFLNK | 0o777, st_dev=1, st_ino=2)
        ),
    )
    monkeypatch.setattr(
        _project_remove,
        "_cleanup_failed_stage_path",
        lambda *a, **k: cleanup_calls.append((a, k)) or False,
    )

    with pytest.raises(GdiffError) as excinfo:
        _project_remove._remove_staged_dir_path("app", target, stage_dir, staged_target, expected)

    assert str(excinfo.value) == "Project 'app' changed while waiting for confirmation."
    assert cleanup_calls == [((stage_dir, staged_target, target), {"renamed": True})]


def test_remove_staged_dir_path_success_contract(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "app"
    stage_dir = tmp_path / ".stage"
    staged_target = stage_dir / "target"
    expected = _path_target(tmp_path, dev=1, ino=2)
    calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(
        _project_remove,
        "os",
        SimpleNamespace(
            lstat=lambda path: SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2)
        ),
    )
    monkeypatch.setattr(
        _fs,
        "_remove_non_matching_entries_path",
        lambda *a, **k: calls.append(("non_matching", a, k)),
    )
    monkeypatch.setattr(
        _fs,
        "_rmtree_or_error",
        lambda *a, **k: calls.append(("rmtree", a, k)),
    )
    monkeypatch.setattr(
        _fs,
        "_unlink_quietly",
        lambda *a, **k: calls.append(("unlink", a, k)),
    )

    _project_remove._remove_staged_dir_path("app", target, stage_dir, staged_target, expected)

    assert calls == [
        (
            "non_matching",
            (staged_target, _project_rules.RULE_FILENAME),
            {},
        ),
        ("rmtree", (staged_target,), {"display_path": target}),
        ("unlink", (stage_dir / _project_remove._REMOVE_META_NAME,), {}),
    ]


# remove_project_by_path


def test_remove_project_by_path_resume_passes_name_and_expected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _path_target(tmp_path, _stage_name=".stage")
    seen: list[tuple[str, _project_rules.ProjectTarget]] = []
    monkeypatch.setattr(
        _project_remove,
        "_resume_remove_project_by_path",
        lambda name, target: seen.append((name, target)) or target.path,
    )

    assert _remove_by_path("app", expected) == expected.path
    assert seen == [("app", expected)]


def test_remove_project_by_path_error_before_rename_cleanup_and_wrap_args(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "app"
    stage_dir = tmp_path / ".stage"
    expected = _path_target(tmp_path, dev=1, ino=2)
    error = OSError("meta")
    cleanup_calls: list[tuple[object, object]] = []
    wrapper_calls: list[tuple[object, object]] = []
    rmdir_calls: list[tuple[object, object]] = []
    monkeypatch.setattr(
        _project_remove,
        "os",
        SimpleNamespace(
            lstat=lambda path: SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2),
            rename=lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not rename")),
        ),
    )
    monkeypatch.setattr(_fs, "_create_staging_dir_path", lambda parent: stage_dir)
    monkeypatch.setattr(
        _project_remove, "_write_remove_meta_path", lambda *a, **k: (_ for _ in ()).throw(error)
    )
    monkeypatch.setattr(
        _project_remove,
        "_cleanup_failed_stage_path",
        lambda *a, **k: cleanup_calls.append((a, k)) or False,
    )
    monkeypatch.setattr(
        _project_remove,
        "_project_remove_failed_error",
        lambda *a, **k: wrapper_calls.append((a, k)) or GdiffError("wrapped"),
    )
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: rmdir_calls.append((a, k)))

    with pytest.raises(GdiffError, match="wrapped"):
        _project_remove._remove_project_by_path(target, "app", expected)

    assert cleanup_calls == [((stage_dir, None, target), {"renamed": False})]
    assert wrapper_calls == [(("app", target, None, error), {"restored": False})]
    assert rmdir_calls == [((stage_dir,), {})]


def test_remove_project_by_path_gdiff_error_after_rename_cleans_and_wraps(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "app"
    stage_dir = tmp_path / ".stage"
    staged_target = stage_dir / "target"
    expected = _path_target(tmp_path, dev=1, ino=2)
    inner = GdiffError("inner", hint="inner hint")
    cleanup_calls: list[tuple[object, object]] = []
    wrapper_calls: list[tuple[object, object]] = []
    monkeypatch.setattr(
        _project_remove,
        "os",
        SimpleNamespace(
            lstat=lambda path: SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2),
            rename=lambda *a, **k: None,
        ),
    )
    monkeypatch.setattr(_fs, "_create_staging_dir_path", lambda parent: stage_dir)
    monkeypatch.setattr(_project_remove, "_write_remove_meta_path", lambda *a, **k: None)
    monkeypatch.setattr(
        _project_remove,
        "_remove_staged_dir_path",
        lambda *a, **k: (_ for _ in ()).throw(inner),
    )
    monkeypatch.setattr(
        _project_remove,
        "_cleanup_failed_stage_path",
        lambda *a, **k: cleanup_calls.append((a, k)) or False,
    )
    monkeypatch.setattr(
        _project_remove,
        "_project_remove_failed_error",
        lambda *a, **k: wrapper_calls.append((a, k)) or GdiffError("wrapped"),
    )
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: None)

    with pytest.raises(GdiffError, match="wrapped"):
        _project_remove._remove_project_by_path(target, "app", expected)

    assert cleanup_calls == [((stage_dir, staged_target, target), {"renamed": True})]
    assert wrapper_calls == [(("app", target, stage_dir, inner), {"restored": False})]
    assert wrapper_calls[0][0][3] is inner


def test_remove_project_by_path_file_not_found_before_rename_skips_unlink(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "app"
    stage_dir = tmp_path / ".stage"
    expected = _path_target(tmp_path, dev=1, ino=2)
    error = FileNotFoundError("meta gone")
    unlink_calls: list[tuple[object, object]] = []
    monkeypatch.setattr(
        _project_remove,
        "os",
        SimpleNamespace(
            lstat=lambda path: SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2),
            rename=lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not rename")),
        ),
    )
    monkeypatch.setattr(_fs, "_create_staging_dir_path", lambda parent: stage_dir)
    monkeypatch.setattr(
        _project_remove, "_write_remove_meta_path", lambda *a, **k: (_ for _ in ()).throw(error)
    )
    monkeypatch.setattr(_fs, "_unlink_quietly", lambda *a, **k: unlink_calls.append((a, k)))
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: None)

    with pytest.raises(GdiffError) as excinfo:
        _project_remove._remove_project_by_path(target, "app", expected)

    assert str(excinfo.value) == "Project 'app' no longer exists."
    assert excinfo.value.hint == "Run 'gdiff project list' to see existing projects."
    assert unlink_calls == []


def test_remove_project_by_path_file_not_found_after_rename_unlinks_meta(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "app"
    stage_dir = tmp_path / ".stage"
    expected = _path_target(tmp_path, dev=1, ino=2)
    error = FileNotFoundError("gone")
    unlink_calls: list[tuple[object, object]] = []
    monkeypatch.setattr(
        _project_remove,
        "os",
        SimpleNamespace(
            lstat=lambda path: SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2),
            rename=lambda *a, **k: None,
        ),
    )
    monkeypatch.setattr(_fs, "_create_staging_dir_path", lambda parent: stage_dir)
    monkeypatch.setattr(_project_remove, "_write_remove_meta_path", lambda *a, **k: None)
    monkeypatch.setattr(
        _project_remove,
        "_remove_staged_dir_path",
        lambda *a, **k: (_ for _ in ()).throw(error),
    )
    monkeypatch.setattr(_fs, "_unlink_quietly", lambda *a, **k: unlink_calls.append((a, k)))
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: None)

    with pytest.raises(GdiffError) as excinfo:
        _project_remove._remove_project_by_path(target, "app", expected)

    assert str(excinfo.value) == "Project 'app' no longer exists."
    assert excinfo.value.hint == "Run 'gdiff project list' to see existing projects."
    assert unlink_calls == [((stage_dir / _project_remove._REMOVE_META_NAME,), {})]


def test_remove_project_by_path_keyboard_interrupt_cleanup_args(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "app"
    stage_dir = tmp_path / ".stage"
    staged_target = stage_dir / "target"
    expected = _path_target(tmp_path, dev=1, ino=2)
    cleanup_calls: list[tuple[object, object]] = []
    monkeypatch.setattr(
        _project_remove,
        "os",
        SimpleNamespace(
            lstat=lambda path: SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2),
            rename=lambda *a, **k: None,
        ),
    )
    monkeypatch.setattr(_fs, "_create_staging_dir_path", lambda parent: stage_dir)
    monkeypatch.setattr(_project_remove, "_write_remove_meta_path", lambda *a, **k: None)
    monkeypatch.setattr(
        _project_remove,
        "_remove_staged_dir_path",
        lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt("stop")),
    )
    monkeypatch.setattr(
        _project_remove,
        "_cleanup_failed_stage_path",
        lambda *a, **k: cleanup_calls.append((a, k)) or False,
    )
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: None)

    with pytest.raises(KeyboardInterrupt):
        _project_remove._remove_project_by_path(target, "app", expected)

    assert cleanup_calls == [((stage_dir, staged_target, target), {"renamed": True})]


# resume_remove_project_by_path


def test_resume_remove_project_by_path_success_contract(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _path_target(tmp_path, _stage_name=".stage")
    target = expected.path
    stage_dir = target.parent / ".stage"
    staged_target = stage_dir / "target"
    calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(
        _project_remove,
        "os",
        SimpleNamespace(
            lstat=lambda path: (
                calls.append(("lstat", path))
                or SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2)
            )
        ),
    )
    monkeypatch.setattr(
        _fs,
        "_remove_non_matching_entries_path",
        lambda *a, **k: calls.append(("non_matching", a, k)),
    )
    monkeypatch.setattr(
        _fs,
        "_rmtree_or_error",
        lambda *a, **k: calls.append(("rmtree", a, k)),
    )
    monkeypatch.setattr(
        _fs,
        "_unlink_quietly",
        lambda *a, **k: calls.append(("unlink", a, k)),
    )
    monkeypatch.setattr(
        _fs,
        "_rmdir_quietly",
        lambda *a, **k: calls.append(("rmdir_quietly", a, k)),
    )

    assert _project_remove._resume_remove_project_by_path("app", expected) == target
    assert calls == [
        ("lstat", staged_target),
        (
            "non_matching",
            (staged_target, _project_rules.RULE_FILENAME),
            {},
        ),
        ("rmtree", (staged_target,), {"display_path": target}),
        ("unlink", (stage_dir / _project_remove._REMOVE_META_NAME,), {}),
        ("rmdir_quietly", (stage_dir,), {}),
    ]


def test_resume_remove_project_by_path_missing_stage_cleans_and_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _path_target(tmp_path, _stage_name=".stage")
    target = expected.path
    stage_dir = target.parent / ".stage"
    unlink_calls: list[tuple[object, object]] = []
    rmdir_calls: list[tuple[object, object]] = []
    monkeypatch.setattr(
        _project_remove,
        "os",
        SimpleNamespace(lstat=lambda path: (_ for _ in ()).throw(FileNotFoundError("gone"))),
    )
    monkeypatch.setattr(_fs, "_unlink_quietly", lambda *a, **k: unlink_calls.append((a, k)))
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: rmdir_calls.append((a, k)))

    with pytest.raises(GdiffError) as excinfo:
        _project_remove._resume_remove_project_by_path("app", expected)

    assert str(excinfo.value) == "Project 'app' no longer exists."
    assert excinfo.value.hint == "Run 'gdiff project list' to see existing projects."
    assert unlink_calls == [((stage_dir / _project_remove._REMOVE_META_NAME,), {})]
    assert rmdir_calls == [((stage_dir,), {})]


def test_resume_remove_project_by_path_wraps_lstat_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _path_target(tmp_path, _stage_name=".stage")
    target = expected.path
    stage_dir = target.parent / ".stage"
    error = OSError("perm")
    wrapper_calls: list[tuple[object, object]] = []
    rmdir_calls: list[tuple[object, object]] = []
    monkeypatch.setattr(
        _project_remove,
        "os",
        SimpleNamespace(lstat=lambda path: (_ for _ in ()).throw(error)),
    )
    monkeypatch.setattr(
        _project_remove,
        "_project_remove_failed_error",
        lambda *a, **k: wrapper_calls.append((a, k)) or GdiffError("wrapped"),
    )
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: rmdir_calls.append((a, k)))

    with pytest.raises(GdiffError, match="wrapped"):
        _project_remove._resume_remove_project_by_path("app", expected)

    assert wrapper_calls == [(("app", target, stage_dir, error), {"restored": False})]
    assert wrapper_calls[0][0][3] is error
    assert rmdir_calls == []


@pytest.mark.parametrize(
    ("mode", "dev", "ino"),
    [
        (stat.S_IFLNK | 0o777, 1, 2),
        (stat.S_IFDIR | 0o755, 9, 2),
        (stat.S_IFDIR | 0o755, 1, 9),
    ],
)
def test_resume_remove_project_by_path_rejects_changed_dir(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    mode: int,
    dev: int,
    ino: int,
) -> None:
    expected = _path_target(tmp_path, _stage_name=".stage", dev=1, ino=2)
    monkeypatch.setattr(
        _project_remove,
        "os",
        SimpleNamespace(lstat=lambda path: SimpleNamespace(st_mode=mode, st_dev=dev, st_ino=ino)),
    )
    monkeypatch.setattr(_fs, "_remove_non_matching_entries_path", lambda *a, **k: None)
    monkeypatch.setattr(_fs, "_rmtree_or_error", lambda *a, **k: None)
    monkeypatch.setattr(_fs, "_unlink_quietly", lambda *a, **k: None)
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: None)

    with pytest.raises(GdiffError) as excinfo:
        _project_remove._resume_remove_project_by_path("app", expected)

    assert str(excinfo.value) == "Project 'app' changed while waiting for confirmation."
    assert excinfo.value.hint == (
        "Nothing was removed. Run 'gdiff project remove app' again to review it."
    )


def test_resume_remove_project_by_path_wraps_gdiff_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _path_target(tmp_path, _stage_name=".stage")
    target = expected.path
    stage_dir = target.parent / ".stage"
    error = GdiffError("rmfail")
    wrapper_calls: list[tuple[object, object]] = []
    monkeypatch.setattr(
        _project_remove,
        "os",
        SimpleNamespace(
            lstat=lambda path: SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2)
        ),
    )
    monkeypatch.setattr(_fs, "_remove_non_matching_entries_path", lambda *a, **k: None)
    monkeypatch.setattr(
        _fs,
        "_rmtree_or_error",
        lambda *a, **k: (_ for _ in ()).throw(error),
    )
    monkeypatch.setattr(
        _project_remove,
        "_project_remove_failed_error",
        lambda *a, **k: wrapper_calls.append((a, k)) or GdiffError("wrapped"),
    )
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: None)

    with pytest.raises(GdiffError, match="wrapped"):
        _project_remove._resume_remove_project_by_path("app", expected)

    assert wrapper_calls == [(("app", target, stage_dir, error), {"restored": False})]
    assert wrapper_calls[0][0][3] is error


def test_resume_remove_project_by_path_wraps_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _path_target(tmp_path, _stage_name=".stage")
    target = expected.path
    stage_dir = target.parent / ".stage"
    error = OSError("boom")
    wrapper_calls: list[tuple[object, object]] = []
    monkeypatch.setattr(
        _project_remove,
        "os",
        SimpleNamespace(
            lstat=lambda path: SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2)
        ),
    )
    monkeypatch.setattr(_fs, "_remove_non_matching_entries_path", lambda *a, **k: None)
    monkeypatch.setattr(
        _fs,
        "_rmtree_or_error",
        lambda *a, **k: (_ for _ in ()).throw(error),
    )
    monkeypatch.setattr(
        _project_remove,
        "_project_remove_failed_error",
        lambda *a, **k: wrapper_calls.append((a, k)) or GdiffError("wrapped"),
    )
    monkeypatch.setattr(_fs, "_rmdir_quietly", lambda *a, **k: None)

    with pytest.raises(GdiffError, match="wrapped"):
        _project_remove._resume_remove_project_by_path("app", expected)

    assert wrapper_calls == [(("app", target, stage_dir, error), {"restored": False})]
    assert wrapper_calls[0][0][3] is error
