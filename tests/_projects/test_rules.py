"""Tests for identity-bound project rule helpers in gdiff._projects.rules."""

from __future__ import annotations

import ctypes
import errno
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from gdiff import rules
from gdiff._projects import fs as _fs
from gdiff._projects import rules as _project_rules
from gdiff.errors import GdiffError

_REQUIRES_DIR_FD = pytest.mark.skipif(
    not _fs._SUPPORTS_DIR_FD,
    reason="directory FDs are not supported on this platform",
)


def _reset_by_fd(name: str, expected: _project_rules.ProjectTarget, content: bytes) -> Path:
    return _project_rules._reset_project_rule_by_fd(rules.projects_dir(), name, expected, content)


def _reset_by_path(name: str, expected: _project_rules.ProjectTarget, content: bytes) -> Path:
    return _project_rules._reset_project_rule_by_path(expected.path, name, expected, content)


def _verify_root(name: str, parent_fd: int, *, rule: bool) -> None:
    _project_rules._verify_projects_root_matches(rules.projects_dir(), name, parent_fd, rule=rule)


@_REQUIRES_DIR_FD
def test_write_project_rule_by_fd_overwrites_atomically(tmp_path: Path) -> None:
    target = tmp_path / rules.RULE_FILENAME
    target.write_bytes(b"old rule")

    result = _project_rules._write_project_rule_by_fd(target, b"new rule", overwrite=True)

    assert result == target
    assert target.read_bytes() == b"new rule"
    assert [p.name for p in tmp_path.iterdir()] == [rules.RULE_FILENAME]


@_REQUIRES_DIR_FD
def test_write_project_rule_by_fd_creates_exclusively_and_cleans_temp(tmp_path: Path) -> None:
    target = tmp_path / rules.RULE_FILENAME

    result = _project_rules._write_project_rule_by_fd(target, b"fresh rule", overwrite=False)

    assert result == target
    assert target.read_bytes() == b"fresh rule"
    assert [p.name for p in tmp_path.iterdir()] == [rules.RULE_FILENAME]

    with pytest.raises(FileExistsError):
        _project_rules._write_project_rule_by_fd(target, b"other", overwrite=False)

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
        _fs, "_unlink_quietly", lambda path, *, dir_fd=None: unlinked.append((path, dir_fd))
    )
    monkeypatch.setattr(_fs, "_close_fd", closed.append)
    monkeypatch.setattr(rules.os, "open", lambda path, flags: 10)
    monkeypatch.setattr(_project_rules, "_write_temp_rule_fd", lambda dir_fd, content: "tmp-name")
    monkeypatch.setattr(
        rules.os,
        "replace",
        lambda *a, **k: (_ for _ in ()).throw(FileExistsError("exists")),
    )

    with pytest.raises(GdiffError) as excinfo:
        _project_rules._write_project_rule_by_fd(target, b"data", overwrite=True)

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
        _project_rules._write_project_rule_by_fd(target, b"data", overwrite=True)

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
        _fs, "_unlink_quietly", lambda path, *, dir_fd=None: unlinked.append((path, dir_fd))
    )
    monkeypatch.setattr(_fs, "_close_fd", closed.append)
    monkeypatch.setattr(rules.os, "open", lambda path, flags: 10)
    monkeypatch.setattr(
        _project_rules,
        "_write_temp_rule_fd",
        lambda *a, **k: (_ for _ in ()).throw(OSError("full")),
    )

    with pytest.raises(GdiffError) as excinfo:
        _project_rules._write_project_rule_by_fd(target, b"data", overwrite=True)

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
        _fs, "_unlink_quietly", lambda path, *, dir_fd=None: unlinked.append((path, dir_fd))
    )
    monkeypatch.setattr(_fs, "_close_fd", closed.append)
    monkeypatch.setattr(
        rules.os, "open", lambda path, flags: (_ for _ in ()).throw(OSError("no dir"))
    )

    with pytest.raises(GdiffError) as excinfo:
        _project_rules._write_project_rule_by_fd(target, b"data", overwrite=True)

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
        _fs, "_unlink_quietly", lambda path, *, dir_fd=None: unlinked.append((path, dir_fd))
    )
    monkeypatch.setattr(_fs, "_close_fd", closed.append)
    monkeypatch.setattr(rules.os, "open", lambda path, flags: 10)
    monkeypatch.setattr(_project_rules, "_write_temp_rule_fd", lambda dir_fd, content: "tmp-name")
    monkeypatch.setattr(rules.os, "replace", lambda *a, **k: None)

    assert _project_rules._write_project_rule_by_fd(target, b"data", overwrite=True) == target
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
        _project_rules,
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
    monkeypatch.setattr(_fs, "_close_fd", lambda fd: None)

    assert _project_rules._write_project_rule_by_fd(target, b"data", overwrite=True) == target
    assert seen_open == [(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)]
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

    result = _project_rules._write_project_rule_by_fd(target, b"fresh rule", overwrite=False)

    assert result == target
    assert target.read_bytes() == b"fresh rule"
    assert [p.name for p in tmp_path.iterdir()] == [rules.RULE_FILENAME]

    with pytest.raises(FileExistsError):
        _project_rules._write_project_rule_by_fd(target, b"other", overwrite=False)

    assert target.read_bytes() == b"fresh rule"
    assert [p.name for p in tmp_path.iterdir()] == [rules.RULE_FILENAME]


@_REQUIRES_DIR_FD
def test_write_project_rule_by_fd_passes_dir_fd_and_content_to_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    calls: list[tuple[int, bytes]] = []
    monkeypatch.setattr(rules.os, "open", lambda path, flags: 10)
    monkeypatch.setattr(_project_rules, "_write_temp_rule_fd", lambda dir_fd, content: "tmp-name")
    monkeypatch.setattr(
        rules.os,
        "link",
        lambda *a, **k: (_ for _ in ()).throw(OSError(errno.EPERM, os.strerror(errno.EPERM))),
    )
    monkeypatch.setattr(_project_rules, "_rename_noreplace_fd", lambda src, dst, dir_fd: False)
    monkeypatch.setattr(
        _project_rules,
        "_write_rule_exclusive_fd",
        lambda dir_fd, content: calls.append((dir_fd, content)),
    )
    monkeypatch.setattr(_fs, "_unlink_quietly", lambda path, *, dir_fd=None: None)
    monkeypatch.setattr(_fs, "_close_fd", lambda fd: None)

    assert _project_rules._write_project_rule_by_fd(target, b"data", overwrite=False) == target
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
        _project_rules,
        "_write_rule_exclusive_fd",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not fall back")),
    )

    with pytest.raises(GdiffError) as excinfo:
        _project_rules._write_project_rule_by_fd(target, b"fresh rule", overwrite=False)

    assert "link boom" in str(excinfo.value)
    assert list(tmp_path.iterdir()) == []


def test_write_project_rule_by_path_overwrites_atomically(tmp_path: Path) -> None:
    target = tmp_path / rules.RULE_FILENAME
    target.write_bytes(b"old rule")

    result = _project_rules._write_project_rule_by_path(target, b"new rule", overwrite=True)

    assert result == target
    assert target.read_bytes() == b"new rule"
    assert [p.name for p in tmp_path.iterdir()] == [rules.RULE_FILENAME]


def test_write_project_rule_by_path_creates_exclusively_and_cleans_temp(tmp_path: Path) -> None:
    target = tmp_path / rules.RULE_FILENAME

    result = _project_rules._write_project_rule_by_path(target, b"fresh rule", overwrite=False)

    assert result == target
    assert target.read_bytes() == b"fresh rule"
    assert [p.name for p in tmp_path.iterdir()] == [rules.RULE_FILENAME]

    with pytest.raises(FileExistsError):
        _project_rules._write_project_rule_by_path(target, b"other", overwrite=False)

    assert target.read_bytes() == b"fresh rule"
    assert [p.name for p in tmp_path.iterdir()] == [rules.RULE_FILENAME]


def test_write_project_rule_by_path_wraps_errors_and_cleans_up(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    tmp_file = tmp_path / "tmp-rule"
    unlinked: list[Path] = []
    monkeypatch.setattr(_fs, "_unlink_quietly", unlinked.append)
    monkeypatch.setattr(
        _project_rules, "_write_temp_rule_path", lambda directory, content: tmp_file
    )
    monkeypatch.setattr(
        rules.os,
        "replace",
        lambda *a, **k: (_ for _ in ()).throw(FileExistsError("exists")),
    )

    with pytest.raises(GdiffError) as excinfo:
        _project_rules._write_project_rule_by_path(target, b"data", overwrite=True)

    assert str(excinfo.value) == f"Cannot write {target}: file already exists"
    assert unlinked == [tmp_file]

    unlinked.clear()
    monkeypatch.setattr(
        rules.os,
        "replace",
        lambda *a, **k: (_ for _ in ()).throw(OSError("boom")),
    )

    with pytest.raises(GdiffError) as excinfo:
        _project_rules._write_project_rule_by_path(target, b"data", overwrite=True)

    assert str(excinfo.value) == f"Cannot write {target}: boom"
    assert unlinked == [tmp_file]


def test_write_project_rule_by_path_does_not_unlink_when_temp_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    unlinked: list[Path] = []
    monkeypatch.setattr(_fs, "_unlink_quietly", unlinked.append)
    monkeypatch.setattr(
        _project_rules,
        "_write_temp_rule_path",
        lambda *a, **k: (_ for _ in ()).throw(OSError("full")),
    )

    with pytest.raises(GdiffError) as excinfo:
        _project_rules._write_project_rule_by_path(target, b"data", overwrite=True)

    assert str(excinfo.value) == f"Cannot write {target}: full"
    assert unlinked == []


def test_write_project_rule_by_path_does_not_unlink_after_replace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    tmp_file = tmp_path / "tmp-rule"
    unlinked: list[Path] = []
    monkeypatch.setattr(_fs, "_unlink_quietly", unlinked.append)
    monkeypatch.setattr(
        _project_rules, "_write_temp_rule_path", lambda directory, content: tmp_file
    )
    monkeypatch.setattr(rules.os, "replace", lambda *a, **k: None)

    assert _project_rules._write_project_rule_by_path(target, b"data", overwrite=True) == target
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

    result = _project_rules._write_project_rule_by_path(target, b"fresh rule", overwrite=False)

    assert result == target
    assert target.read_bytes() == b"fresh rule"
    assert [p.name for p in tmp_path.iterdir()] == [rules.RULE_FILENAME]

    with pytest.raises(FileExistsError):
        _project_rules._write_project_rule_by_path(target, b"other", overwrite=False)

    assert target.read_bytes() == b"fresh rule"
    assert [p.name for p in tmp_path.iterdir()] == [rules.RULE_FILENAME]


def test_write_project_rule_by_path_passes_target_and_content_to_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    calls: list[tuple[Path, bytes]] = []
    monkeypatch.setattr(
        _project_rules, "_write_temp_rule_path", lambda directory, content: tmp_path / "t"
    )
    monkeypatch.setattr(
        rules.os,
        "link",
        lambda *a, **k: (_ for _ in ()).throw(OSError(errno.EPERM, os.strerror(errno.EPERM))),
    )
    monkeypatch.setattr(
        _project_rules,
        "_write_rule_exclusive_path",
        lambda path, content: calls.append((path, content)),
    )
    monkeypatch.setattr(_fs, "_unlink_quietly", lambda path: None)

    assert _project_rules._write_project_rule_by_path(target, b"data", overwrite=False) == target
    assert calls == [(target, b"data")]


def test_ensure_real_dir_path_raises_exact_oserror_for_symlink_and_non_dir(tmp_path: Path) -> None:
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    _project_rules._ensure_real_dir_path(real_dir)

    not_a_dir = tmp_path / "file"
    not_a_dir.write_bytes(b"x")
    with pytest.raises(OSError) as excinfo:
        _project_rules._ensure_real_dir_path(not_a_dir)
    assert excinfo.value.errno == errno.ENOTDIR
    assert excinfo.value.strerror == os.strerror(errno.ENOTDIR)
    assert excinfo.value.filename == str(not_a_dir)

    linked = tmp_path / "linked"
    try:
        linked.symlink_to(real_dir)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlinks unavailable in {tmp_path}: {exc}")
    with pytest.raises(OSError) as excinfo:
        _project_rules._ensure_real_dir_path(linked)
    assert excinfo.value.errno == errno.ELOOP
    assert excinfo.value.strerror == os.strerror(errno.ELOOP)
    assert excinfo.value.filename == str(linked)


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
        _project_rules,
        "_write_rule_exclusive_path",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not fall back")),
    )

    with pytest.raises(GdiffError) as excinfo:
        _project_rules._write_project_rule_by_path(target, b"fresh rule", overwrite=False)

    assert "link boom" in str(excinfo.value)
    assert list(tmp_path.iterdir()) == []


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
        result = _reset_by_fd("app", target, b"short")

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

    monkeypatch.setattr(_fs, "_write_all", record_write_all)
    monkeypatch.setattr(rules.os, "fsync", record_fsync)
    monkeypatch.setattr(rules.os, "replace", record_replace)

    with rules.open_project_rule("app") as target:
        assert target is not None
        original_ino = target.ino
        _reset_by_fd("app", target, b"new")

    assert events == ["write", "fsync", "replace"]
    assert rule_path.read_bytes() == b"new"
    assert rule_path.stat().st_ino != original_ino
    assert [p.name for p in rule_path.parent.iterdir()] == [rules.RULE_FILENAME]


def test_reset_project_rule_by_fd_requires_both_fds(tmp_path: Path) -> None:
    expected = _project_rules.ProjectTarget(
        name="app",
        path=tmp_path / "rule.txt",
        dev=1,
        ino=2,
        _parent_fd=10,
        _dir_fd=None,
    )
    with pytest.raises(AssertionError):
        _reset_by_fd("app", expected, b"data")


def test_reset_project_rule_by_fd_passes_name_to_stat_rule_entry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[tuple[str, _project_rules.ProjectTarget]] = []
    expected = _project_rules.ProjectTarget(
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
    monkeypatch.setattr(_project_rules, "_verify_projects_root_matches", lambda *a, **k: None)
    monkeypatch.setattr(_project_rules, "_verify_dir_entry_matches", lambda *a, **k: None)

    def fake_stat(name: str, target: _project_rules.ProjectTarget) -> os.stat_result:
        seen.append((name, target))
        raise GdiffError("stop")

    monkeypatch.setattr(_project_rules, "_stat_rule_entry", fake_stat)

    with pytest.raises(GdiffError, match="stop"):
        _reset_by_fd("app", expected, b"data")

    assert seen == [("app", expected)]


def test_reset_project_rule_by_fd_verifies_root_and_dir_with_rule_true(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[tuple[object, ...]] = []
    expected = _project_rules.ProjectTarget(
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

    def record_root(root: Path, name: str, parent_fd: int, *, rule: bool) -> None:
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

    monkeypatch.setattr(_project_rules, "_verify_projects_root_matches", record_root)
    monkeypatch.setattr(_project_rules, "_verify_dir_entry_matches", record_dir)

    with pytest.raises(GdiffError, match="stop"):
        _reset_by_fd("app", expected, b"data")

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
    expected = _project_rules.ProjectTarget(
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
    monkeypatch.setattr(_project_rules, "_verify_projects_root_matches", lambda *a, **k: None)
    monkeypatch.setattr(_project_rules, "_verify_dir_entry_matches", lambda *a, **k: None)
    monkeypatch.setattr(
        rules.os,
        "stat",
        lambda path, *, dir_fd, follow_symlinks: SimpleNamespace(
            st_mode=mode, st_dev=dev, st_ino=ino, st_nlink=nlink
        ),
    )

    with pytest.raises(GdiffError) as excinfo:
        _reset_by_fd("app", expected, b"data")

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

    monkeypatch.setattr(_fs, "_write_all", fail_write)

    with rules.open_project_rule("app") as target:
        assert target is not None
        with pytest.raises(GdiffError) as excinfo:
            _reset_by_fd("app", target, b"replacement")

    assert str(excinfo.value) == f"Cannot write {rule_path}: io"
    assert rule_path.read_bytes() == b"original content"
    assert [p.name for p in rule_path.parent.iterdir()] == [rules.RULE_FILENAME]


def test_reset_project_rule_by_fd_revalidates_and_preserves_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _project_rules.ProjectTarget(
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
        _project_rules,
        "_verify_projects_root_matches",
        lambda root, name, parent_fd, *, rule: events.append(("root", name, parent_fd, rule)),
    )
    monkeypatch.setattr(
        _project_rules,
        "_verify_dir_entry_matches",
        lambda name, parent_fd, dev, ino, *, rule: events.append(
            ("dir", name, parent_fd, dev, ino, rule)
        ),
    )
    monkeypatch.setattr(
        _project_rules,
        "_stat_rule_entry",
        lambda name, target: (
            events.append(("stat", name, target))
            or SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_dev=1, st_ino=2, st_nlink=1)
        ),
    )
    monkeypatch.setattr(
        _project_rules,
        "_write_temp_rule_fd",
        lambda dir_fd, content, *, mode=0o666: (
            events.append(("write", dir_fd, content, mode)) or "tmp-name"
        ),
    )
    monkeypatch.setattr(
        _fs, "_unlink_quietly", lambda path, *, dir_fd=None: unlinked.append((path, dir_fd))
    )
    monkeypatch.setattr(rules.os, "replace", lambda *a, **k: None)

    assert _reset_by_fd("app", expected, b"new") == expected.path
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
    expected = _project_rules.ProjectTarget(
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
    monkeypatch.setattr(_project_rules, "_verify_projects_root_matches", lambda *a, **k: None)
    monkeypatch.setattr(_project_rules, "_verify_dir_entry_matches", lambda *a, **k: None)
    monkeypatch.setattr(
        _project_rules,
        "_stat_rule_entry",
        lambda name, target: SimpleNamespace(st_mode=stat.S_IFREG | 0o644),
    )
    monkeypatch.setattr(
        _fs, "_unlink_quietly", lambda path, *, dir_fd=None: unlinked.append((path, dir_fd))
    )

    monkeypatch.setattr(
        _project_rules,
        "_write_temp_rule_fd",
        lambda *a, **k: (_ for _ in ()).throw(OSError("full")),
    )
    with pytest.raises(GdiffError):
        _reset_by_fd("app", expected, b"new")
    assert unlinked == []

    monkeypatch.setattr(_project_rules, "_write_temp_rule_fd", lambda *a, **k: "tmp-name")
    monkeypatch.setattr(rules.os, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError("busy")))
    with pytest.raises(GdiffError):
        _reset_by_fd("app", expected, b"new")
    assert unlinked == [("tmp-name", 11)]


def test_stat_rule_entry_uses_nofollow_and_dir_fd(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[tuple[str, int, bool]] = []
    expected = _project_rules.ProjectTarget(
        name="app", path=tmp_path / "rule.txt", dev=1, ino=2, _dir_fd=7
    )
    st = SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_dev=1, st_ino=2, st_nlink=1)

    def fake_stat(path: str, *, dir_fd: int, follow_symlinks: bool) -> object:
        seen.append((path, dir_fd, follow_symlinks))
        return st

    monkeypatch.setattr(rules.os, "stat", fake_stat)

    assert _project_rules._stat_rule_entry("app", expected) is st
    assert seen == [(rules.RULE_FILENAME, 7, False)]


def test_stat_rule_entry_raises_missing_on_file_not_found(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = _project_rules.ProjectTarget(
        name="app", path=tmp_path / "rule.txt", dev=1, ino=2, _dir_fd=7
    )
    monkeypatch.setattr(
        rules.os,
        "stat",
        lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("gone")),
    )

    with pytest.raises(GdiffError) as excinfo:
        _project_rules._stat_rule_entry("app", expected)

    assert str(excinfo.value) == "Project rule for 'app' no longer exists."
    assert excinfo.value.hint == "Run 'gdiff project create' to create one."


@pytest.mark.parametrize("code", [errno.ELOOP, errno.EISDIR, errno.ENOTDIR])
def test_stat_rule_entry_raises_changed_on_structural_errno(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, code: int
) -> None:
    expected = _project_rules.ProjectTarget(
        name="app", path=tmp_path / "rule.txt", dev=1, ino=2, _dir_fd=7
    )
    monkeypatch.setattr(
        rules.os,
        "stat",
        lambda *a, **k: (_ for _ in ()).throw(OSError(code, "bad")),
    )

    with pytest.raises(GdiffError) as excinfo:
        _project_rules._stat_rule_entry("app", expected)

    assert str(excinfo.value) == "Project rule for 'app' changed while waiting for confirmation."


def test_stat_rule_entry_wraps_other_oserror(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rule_path = tmp_path / "rule.txt"
    expected = _project_rules.ProjectTarget(name="app", path=rule_path, dev=1, ino=2, _dir_fd=7)
    monkeypatch.setattr(
        rules.os,
        "stat",
        lambda *a, **k: (_ for _ in ()).throw(OSError(errno.EACCES, "denied")),
    )

    with pytest.raises(GdiffError) as excinfo:
        _project_rules._stat_rule_entry("app", expected)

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
    expected = _project_rules.ProjectTarget(
        name="app", path=tmp_path / "rule.txt", dev=1, ino=2, _dir_fd=7
    )
    monkeypatch.setattr(
        rules.os,
        "stat",
        lambda path, *, dir_fd, follow_symlinks: SimpleNamespace(
            st_mode=mode, st_dev=dev, st_ino=ino, st_nlink=nlink
        ),
    )

    with pytest.raises(GdiffError) as excinfo:
        _project_rules._stat_rule_entry("app", expected)

    assert str(excinfo.value) == "Project rule for 'app' changed while waiting for confirmation."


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
        result = _reset_by_path("app", target, b"short")
        assert result == rule_path
        assert rule_path.read_bytes() == b"short"
        assert rule_path.stat().st_ino != original_ino

    with rules.open_project_rule("app") as target:
        assert target is not None
        _reset_by_path("app", target, b"")
        assert rule_path.read_bytes() == b""
    assert [p.name for p in rule_path.parent.iterdir()] == [rules.RULE_FILENAME]


def test_reset_project_rule_by_path_fails_when_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    expected = _project_rules.ProjectTarget(
        name="app", path=tmp_path / "rule.txt", dev=1, ino=2, dir_dev=3, dir_ino=4
    )

    with pytest.raises(GdiffError) as excinfo:
        _reset_by_path("app", expected, b"data")

    assert str(excinfo.value) == "Project rule for 'app' no longer exists."
    assert excinfo.value.hint == "Run 'gdiff project create' to create one."


def test_reset_project_rule_by_path_handles_lstat_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    rule_path = tmp_path / rules.PROJECTS_DIRNAME / "app" / rules.RULE_FILENAME
    rule_path.parent.mkdir(parents=True)
    rule_path.write_bytes(b"old")
    expected = _project_rules.ProjectTarget(
        name="app", path=rule_path, dev=1, ino=2, dir_dev=3, dir_ino=4
    )

    real_lstat = os.lstat

    def raise_not_found(path: Path) -> object:
        if path in (rule_path, rule_path.parent):
            raise FileNotFoundError("gone")
        return real_lstat(path)

    monkeypatch.setattr(rules.os, "lstat", raise_not_found)
    with pytest.raises(GdiffError) as excinfo:
        _reset_by_path("app", expected, b"data")
    assert str(excinfo.value) == "Project rule for 'app' no longer exists."

    def raise_oserror(path: Path) -> object:
        if path in (rule_path, rule_path.parent):
            raise OSError("boom")
        return real_lstat(path)

    monkeypatch.setattr(rules.os, "lstat", raise_oserror)
    with pytest.raises(GdiffError) as excinfo:
        _reset_by_path("app", expected, b"data")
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
    expected = _project_rules.ProjectTarget(
        name="app", path=rule_path, dev=1, ino=2, dir_dev=10, dir_ino=20
    )

    real_lstat = os.lstat

    def fake_lstat(path: Path) -> object:
        if path == rule_path.parent:
            return SimpleNamespace(st_mode=dir_mode, st_dev=dir_dev, st_ino=dir_ino)
        if path == rule_path:
            return SimpleNamespace(st_mode=file_mode, st_dev=file_dev, st_ino=file_ino)
        return real_lstat(path)

    monkeypatch.setattr(rules.os, "lstat", fake_lstat)

    with pytest.raises(GdiffError) as excinfo:
        _reset_by_path("app", expected, b"data")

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
    expected = _project_rules.ProjectTarget(
        name="app",
        path=rule_path,
        dev=file_stat.st_dev,
        ino=file_stat.st_ino,
        dir_dev=dir_stat.st_dev,
        dir_ino=dir_stat.st_ino + 1,
    )

    with pytest.raises(GdiffError) as excinfo:
        _reset_by_path("app", expected, b"new")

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
    expected = _project_rules.ProjectTarget(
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
        _reset_by_path("app", expected, b"new")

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
    real_write_temp = _project_rules._write_temp_rule_path

    def replace_during_write(directory: Path, content: bytes, mode: int = 0o666) -> Path:
        tmp_path_created = real_write_temp(directory, content, mode=mode)
        replacement = directory / "swapped"
        replacement.write_bytes(b"concurrent")
        os.replace(replacement, rule_path)
        return tmp_path_created

    monkeypatch.setattr(_project_rules, "_write_temp_rule_path", replace_during_write)

    with rules.open_project_rule("app") as target:
        assert target is not None
        with pytest.raises(GdiffError) as excinfo:
            _reset_by_path("app", target, b"new")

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

    monkeypatch.setattr(_fs, "_write_all", fail_write)

    with rules.open_project_rule("app") as target:
        assert target is not None
        with pytest.raises(GdiffError) as excinfo:
            _reset_by_path("app", target, b"new")

    assert str(excinfo.value) == f"Cannot write {rule_path}: disk full"
    assert rule_path.read_bytes() == b"original"
    assert [p.name for p in rule_path.parent.iterdir()] == [rules.RULE_FILENAME]


def test_reset_project_rule_by_path_preserves_mode_and_skips_unlink_on_success(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rule_path = tmp_path / rules.RULE_FILENAME
    expected = _project_rules.ProjectTarget(
        name="app", path=rule_path, dev=1, ino=2, dir_dev=3, dir_ino=4
    )
    tmp_file = tmp_path / "tmp-rule"
    seen_modes: list[int] = []
    unlinked: list[Path] = []
    monkeypatch.setattr(rules, "existing_project_rule", lambda name: rule_path)
    monkeypatch.setattr(
        _project_rules,
        "_verify_rule_path_matches",
        lambda name, current_path, target: SimpleNamespace(st_mode=stat.S_IFREG | 0o600),
    )
    monkeypatch.setattr(
        _project_rules,
        "_write_temp_rule_path",
        lambda directory, content, *, mode=0o666: seen_modes.append(mode) or tmp_file,
    )
    monkeypatch.setattr(_fs, "_unlink_quietly", unlinked.append)
    monkeypatch.setattr(rules.os, "replace", lambda *a, **k: None)

    assert _reset_by_path("app", expected, b"new") == rule_path
    assert seen_modes == [0o600]
    assert unlinked == []

    monkeypatch.setattr(
        _project_rules,
        "_write_temp_rule_path",
        lambda *a, **k: (_ for _ in ()).throw(OSError("full")),
    )
    with pytest.raises(GdiffError):
        _reset_by_path("app", expected, b"new")
    assert unlinked == []


def test_verify_rule_path_matches_handles_errors_and_non_dir_parent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rule_path = tmp_path / rules.RULE_FILENAME
    expected = _project_rules.ProjectTarget(
        name="app", path=rule_path, dev=1, ino=2, dir_dev=10, dir_ino=20
    )
    monkeypatch.setattr(
        rules.os, "lstat", lambda path: (_ for _ in ()).throw(FileNotFoundError("gone"))
    )
    with pytest.raises(GdiffError) as excinfo:
        _project_rules._verify_rule_path_matches("app", rule_path, expected)
    assert str(excinfo.value) == "Project rule for 'app' no longer exists."

    monkeypatch.setattr(rules.os, "lstat", lambda path: (_ for _ in ()).throw(OSError("denied")))
    with pytest.raises(GdiffError) as excinfo:
        _project_rules._verify_rule_path_matches("app", rule_path, expected)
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
        _project_rules._verify_rule_path_matches("app", rule_path, expected)
    assert str(excinfo.value) == "Project rule for 'app' changed while waiting for confirmation."


def test_matches_regular_file() -> None:
    expected = _project_rules.ProjectTarget(name="app", path=Path("rule.txt"), dev=1, ino=2)
    assert _project_rules._matches_regular_file(
        SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_dev=1, st_ino=2),  # type: ignore[arg-type]
        expected,
    )
    assert not _project_rules._matches_regular_file(
        SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_dev=1, st_ino=2),  # type: ignore[arg-type]
        expected,
    )
    assert not _project_rules._matches_regular_file(
        SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_dev=9, st_ino=2),  # type: ignore[arg-type]
        expected,
    )
    assert not _project_rules._matches_regular_file(
        SimpleNamespace(st_mode=stat.S_IFREG | 0o644, st_dev=1, st_ino=9),  # type: ignore[arg-type]
        expected,
    )


@_REQUIRES_DIR_FD
def test_open_exact_project_dir_fd_matches_exact_case(tmp_path: Path) -> None:
    projects = tmp_path / "projects"
    (projects / "MyApp").mkdir(parents=True)

    parent_fd, dir_fd = _project_rules._open_exact_project_dir_fd(projects, "MyApp")
    try:
        assert parent_fd is not None
        assert dir_fd is not None
    finally:
        rules._close_fd(dir_fd)
        rules._close_fd(parent_fd)

    assert _project_rules._open_exact_project_dir_fd(projects, "myapp") == (None, None)


@_REQUIRES_DIR_FD
def test_open_exact_project_dir_fd_uses_expected_flags_and_closes_on_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[object, int, int | None]] = []
    closed: list[int] = []
    monkeypatch.setattr(_fs, "_close_fd", closed.append)
    monkeypatch.setattr(rules.os, "listdir", lambda fd: ["app"])

    def fake_open(path: object, flags: int, *, dir_fd: int | None = None) -> int:
        calls.append((path, flags, dir_fd))
        if dir_fd is None:
            return 10
        raise OSError("symlink")

    monkeypatch.setattr(rules.os, "open", fake_open)

    assert _project_rules._open_exact_project_dir_fd(tmp_path, "app") == (None, None)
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
    monkeypatch.setattr(_fs, "_close_fd", closed.append)
    monkeypatch.setattr(rules.os, "open", lambda path, flags: 10)
    monkeypatch.setattr(rules.os, "listdir", lambda fd: ["other"])

    assert _project_rules._open_exact_project_dir_fd(tmp_path, "app") == (None, None)
    assert closed == [10]


@_REQUIRES_DIR_FD
def test_open_exact_project_dir_fd_closes_none_when_opening_root_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    closed: list[int | None] = []
    monkeypatch.setattr(_fs, "_close_fd", closed.append)
    monkeypatch.setattr(
        rules.os, "open", lambda path, flags: (_ for _ in ()).throw(OSError("missing"))
    )

    assert _project_rules._open_exact_project_dir_fd(tmp_path, "app") == (None, None)
    assert closed == [None]


@_REQUIRES_DIR_FD
def test_verify_projects_root_matches_succeeds_on_same_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GDIFF_CONFIG_HOME", str(tmp_path))
    root = tmp_path / rules.PROJECTS_DIRNAME
    root.mkdir()
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        _verify_root("app", fd, rule=True)
        _verify_root("app", fd, rule=False)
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
        _verify_root("app", 10, rule=rule)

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
        _verify_root("app", 987654, rule=rule)

    assert str(excinfo.value) == expected_message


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

    _project_rules._verify_dir_entry_matches("app", 10, 1, 2, rule=True)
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
        _project_rules._verify_dir_entry_matches("app", 10, 1, 2, rule=rule)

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
        _project_rules._verify_dir_entry_matches("app", 10, 1, 2, rule=rule)

    assert str(excinfo.value) == expected_message


def test_temp_rule_name_uses_8_random_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[int | None] = []

    def fake_token_hex(nbytes: int | None = None) -> str:
        seen.append(nbytes)
        return "0123456789abcdef"

    monkeypatch.setattr(_project_rules.secrets, "token_hex", fake_token_hex)

    assert _project_rules._temp_rule_name() == f".{rules.RULE_FILENAME}.0123456789abcdef.tmp"
    assert seen == [8]


@_REQUIRES_DIR_FD
def test_write_temp_rule_fd_sets_flags_default_mode_and_binary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, int, int, int]] = []
    closed: list[int] = []
    monkeypatch.setattr(_project_rules, "_temp_rule_name", lambda: "tmp-rule")
    monkeypatch.setattr(rules.os, "O_BINARY", 0x8000, raising=False)
    monkeypatch.setattr(
        rules.os,
        "open",
        lambda name, flags, mode, *, dir_fd: calls.append((name, flags, mode, dir_fd)) or 42,
    )
    monkeypatch.setattr(_fs, "_write_all", lambda fd, data: None)
    monkeypatch.setattr(rules.os, "fsync", lambda fd: None)
    monkeypatch.setattr(rules.os, "close", closed.append)

    assert _project_rules._write_temp_rule_fd(7, b"data") == "tmp-rule"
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

    assert _project_rules._write_temp_rule_fd(7, b"data", mode=0o600) == "tmp-rule"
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
            created_name = _project_rules._write_temp_rule_fd(dir_fd, b"fresh")
            assert stat.S_IMODE(os.stat(created_name, dir_fd=dir_fd).st_mode) == 0o600

            reset_name = _project_rules._write_temp_rule_fd(dir_fd, b"reset", mode=0o644)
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

    monkeypatch.setattr(_project_rules, "_temp_rule_name", lambda: "tmp-rule")
    monkeypatch.setattr(rules.os, "open", fail_once)
    monkeypatch.setattr(_fs, "_write_all", lambda fd, data: None)
    monkeypatch.setattr(rules.os, "fsync", lambda fd: None)
    monkeypatch.setattr(rules.os, "close", lambda fd: None)

    assert _project_rules._write_temp_rule_fd(7, b"data") == "tmp-rule"
    assert attempts == 2

    attempts = 0

    def always_exists(name: str, flags: int, mode: int, *, dir_fd: int) -> int:
        nonlocal attempts
        attempts += 1
        raise FileExistsError("collision")

    monkeypatch.setattr(rules.os, "open", always_exists)
    with pytest.raises(OSError) as excinfo:
        _project_rules._write_temp_rule_fd(7, b"data")

    assert attempts == 16
    assert excinfo.value.errno == errno.EEXIST
    assert excinfo.value.strerror == os.strerror(errno.EEXIST)


@_REQUIRES_DIR_FD
def test_write_temp_rule_fd_cleans_up_respecting_closed_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed: list[int | None] = []
    unlinked: list[tuple[str | Path, int | None]] = []
    monkeypatch.setattr(_project_rules, "_temp_rule_name", lambda: "tmp-rule")
    monkeypatch.setattr(rules.os, "open", lambda *a, **k: 42)
    monkeypatch.setattr(_fs, "_close_fd", closed.append)
    monkeypatch.setattr(
        _fs, "_unlink_quietly", lambda path, *, dir_fd=None: unlinked.append((path, dir_fd))
    )
    monkeypatch.setattr(rules.os, "fsync", lambda fd: None)
    monkeypatch.setattr(
        _fs, "_write_all", lambda fd, data: (_ for _ in ()).throw(OSError("write failed"))
    )

    with pytest.raises(OSError, match="write failed"):
        _project_rules._write_temp_rule_fd(7, b"data")

    assert closed == [42]
    assert unlinked == [("tmp-rule", 7)]

    closed.clear()
    unlinked.clear()
    monkeypatch.setattr(_fs, "_write_all", lambda fd, data: None)
    monkeypatch.setattr(
        rules.os, "close", lambda fd: (_ for _ in ()).throw(OSError("close failed"))
    )

    with pytest.raises(OSError, match="close failed"):
        _project_rules._write_temp_rule_fd(7, b"data")

    assert closed == []
    assert unlinked == [("tmp-rule", 7)]


def test_write_temp_rule_path_sets_flags_default_mode_and_binary(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[Path, int, int]] = []
    closed: list[int] = []
    monkeypatch.setattr(_project_rules, "_temp_rule_name", lambda: "tmp-rule")
    monkeypatch.setattr(rules.os, "O_NOFOLLOW", 0x20000, raising=False)
    monkeypatch.setattr(rules.os, "O_BINARY", 0x8000, raising=False)
    monkeypatch.setattr(
        rules.os,
        "open",
        lambda path, flags, mode: calls.append((path, flags, mode)) or 42,
    )
    monkeypatch.setattr(_fs, "_write_all", lambda fd, data: None)
    monkeypatch.setattr(rules.os, "fsync", lambda fd: None)
    monkeypatch.setattr(rules.os, "close", closed.append)

    assert _project_rules._write_temp_rule_path(tmp_path, b"data") == tmp_path / "tmp-rule"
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

    monkeypatch.setattr(_project_rules, "_temp_rule_name", lambda: "tmp-rule")
    monkeypatch.setattr(rules.os, "open", fail_once)
    monkeypatch.setattr(_fs, "_write_all", lambda fd, data: None)
    monkeypatch.setattr(rules.os, "fsync", lambda fd: None)
    monkeypatch.setattr(rules.os, "close", lambda fd: None)

    assert _project_rules._write_temp_rule_path(tmp_path, b"data") == tmp_path / "tmp-rule"
    assert attempts == 2

    attempts = 0

    def always_exists(path: Path, flags: int, mode: int) -> int:
        nonlocal attempts
        attempts += 1
        raise FileExistsError("collision")

    monkeypatch.setattr(rules.os, "open", always_exists)
    with pytest.raises(OSError) as excinfo:
        _project_rules._write_temp_rule_path(tmp_path, b"data")

    assert attempts == 16
    assert excinfo.value.errno == errno.EEXIST
    assert excinfo.value.strerror == os.strerror(errno.EEXIST)


def test_write_temp_rule_path_cleans_up_respecting_closed_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    closed: list[int | None] = []
    unlinked: list[Path] = []
    monkeypatch.setattr(_project_rules, "_temp_rule_name", lambda: "tmp-rule")
    monkeypatch.setattr(rules.os, "open", lambda *a, **k: 42)
    monkeypatch.setattr(_fs, "_close_fd", closed.append)
    monkeypatch.setattr(_fs, "_unlink_quietly", unlinked.append)
    monkeypatch.setattr(rules.os, "fsync", lambda fd: None)
    monkeypatch.setattr(
        _fs, "_write_all", lambda fd, data: (_ for _ in ()).throw(OSError("write failed"))
    )

    with pytest.raises(OSError, match="write failed"):
        _project_rules._write_temp_rule_path(tmp_path, b"data")

    assert closed == [42]
    assert unlinked == [tmp_path / "tmp-rule"]

    closed.clear()
    unlinked.clear()
    monkeypatch.setattr(_fs, "_write_all", lambda fd, data: None)
    monkeypatch.setattr(
        rules.os, "close", lambda fd: (_ for _ in ()).throw(OSError("close failed"))
    )

    with pytest.raises(OSError, match="close failed"):
        _project_rules._write_temp_rule_path(tmp_path, b"data")

    assert closed == []
    assert unlinked == [tmp_path / "tmp-rule"]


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
    monkeypatch.setattr(_fs, "_write_all", lambda fd, data: written.append((fd, data)))
    monkeypatch.setattr(rules.os, "fsync", synced.append)
    monkeypatch.setattr(rules.os, "close", closed.append)

    _project_rules._write_rule_exclusive_fd(7, b"data")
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
    monkeypatch.setattr(_fs, "_close_fd", closed.append)
    monkeypatch.setattr(
        _fs, "_unlink_quietly", lambda path, *, dir_fd=None: unlinked.append((path, dir_fd))
    )
    monkeypatch.setattr(rules.os, "fsync", lambda fd: None)
    monkeypatch.setattr(
        _fs, "_write_all", lambda fd, data: (_ for _ in ()).throw(OSError("write failed"))
    )

    with pytest.raises(OSError, match="write failed"):
        _project_rules._write_rule_exclusive_fd(7, b"data")

    assert closed == [42]
    assert unlinked == [(rules.RULE_FILENAME, 7)]

    closed.clear()
    unlinked.clear()
    monkeypatch.setattr(_fs, "_write_all", lambda fd, data: None)
    monkeypatch.setattr(
        rules.os, "close", lambda fd: (_ for _ in ()).throw(OSError("close failed"))
    )

    with pytest.raises(OSError, match="close failed"):
        _project_rules._write_rule_exclusive_fd(7, b"data")

    assert closed == []
    assert unlinked == [(rules.RULE_FILENAME, 7)]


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
    monkeypatch.setattr(_fs, "_write_all", lambda fd, data: written.append((fd, data)))
    monkeypatch.setattr(rules.os, "fsync", synced.append)
    monkeypatch.setattr(rules.os, "close", closed.append)

    _project_rules._write_rule_exclusive_path(target, b"data")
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
    monkeypatch.setattr(_fs, "_close_fd", closed.append)
    monkeypatch.setattr(_fs, "_unlink_quietly", unlinked.append)
    monkeypatch.setattr(rules.os, "fsync", lambda fd: None)
    monkeypatch.setattr(
        _fs, "_write_all", lambda fd, data: (_ for _ in ()).throw(OSError("write failed"))
    )

    with pytest.raises(OSError, match="write failed"):
        _project_rules._write_rule_exclusive_path(target, b"data")

    assert closed == [42]
    assert unlinked == [target]

    closed.clear()
    unlinked.clear()
    monkeypatch.setattr(_fs, "_write_all", lambda fd, data: None)
    monkeypatch.setattr(
        rules.os, "close", lambda fd: (_ for _ in ()).throw(OSError("close failed"))
    )

    with pytest.raises(OSError, match="close failed"):
        _project_rules._write_rule_exclusive_path(target, b"data")

    assert closed == []
    assert unlinked == [target]


@pytest.mark.parametrize(
    ("expected_dev", "expected_ino", "result"),
    [
        (None, None, True),
        (None, 2, True),
        (1, None, True),
        (1, 2, True),
        (9, 2, False),
        (1, 9, False),
    ],
)
def test_matches_optional_identity_checks_present_and_matching_identity(
    expected_dev: int | None, expected_ino: int | None, result: bool
) -> None:
    st = SimpleNamespace(st_dev=1, st_ino=2)

    assert _project_rules._matches_optional_identity(st, expected_dev, expected_ino) is result


def test_load_rename_noreplace_returns_cached_value_without_loading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sentinel = (lambda a, b, c, d, e: 0, _project_rules._RENAME_NOREPLACE)
    cdll_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
    monkeypatch.setattr(
        ctypes,
        "CDLL",
        lambda *args, **kwargs: cdll_calls.append((args, kwargs)),
    )

    monkeypatch.setattr(_project_rules, "_RENAME_NOREPLACE_FN", sentinel)
    assert _project_rules._load_rename_noreplace() is sentinel
    assert cdll_calls == []

    monkeypatch.setattr(_project_rules, "_RENAME_NOREPLACE_FN", None)
    assert _project_rules._load_rename_noreplace() is None
    assert cdll_calls == []


def test_load_rename_noreplace_loads_and_caches_renameat2(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    renameat2 = SimpleNamespace()
    renameatx_np = SimpleNamespace()
    fake_libc = SimpleNamespace(renameat2=renameat2, renameatx_np=renameatx_np)
    cdll_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def fake_cdll(*args: object, **kwargs: object) -> SimpleNamespace:
        cdll_calls.append((args, kwargs))
        return fake_libc

    monkeypatch.setattr(_project_rules, "_RENAME_NOREPLACE_FN", False)
    monkeypatch.setattr(ctypes, "CDLL", fake_cdll)

    loaded = _project_rules._load_rename_noreplace()

    assert loaded == (renameat2, _project_rules._RENAME_NOREPLACE)
    assert _project_rules._RENAME_NOREPLACE_FN is loaded
    assert cdll_calls == [((None,), {"use_errno": True})]
    assert renameat2.argtypes == [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    assert renameat2.restype is ctypes.c_int
    assert not hasattr(renameatx_np, "argtypes")

    assert _project_rules._load_rename_noreplace() is loaded
    assert cdll_calls == [((None,), {"use_errno": True})]


def test_load_rename_noreplace_falls_back_to_renameatx_np(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    renameatx_np = SimpleNamespace()
    fake_libc = SimpleNamespace(renameatx_np=renameatx_np)
    monkeypatch.setattr(_project_rules, "_RENAME_NOREPLACE_FN", False)
    monkeypatch.setattr(ctypes, "CDLL", lambda *args, **kwargs: fake_libc)

    loaded = _project_rules._load_rename_noreplace()

    assert loaded == (renameatx_np, _project_rules._RENAME_EXCL)
    assert _project_rules._RENAME_NOREPLACE_FN is loaded
    assert renameatx_np.argtypes == [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    assert renameatx_np.restype is ctypes.c_int


def test_load_rename_noreplace_returns_none_when_symbols_missing_or_load_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_project_rules, "_RENAME_NOREPLACE_FN", False)
    monkeypatch.setattr(ctypes, "CDLL", lambda *args, **kwargs: SimpleNamespace())

    assert _project_rules._load_rename_noreplace() is None
    assert _project_rules._RENAME_NOREPLACE_FN is None

    monkeypatch.setattr(_project_rules, "_RENAME_NOREPLACE_FN", False)
    monkeypatch.setattr(
        ctypes,
        "CDLL",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("no libc")),
    )

    assert _project_rules._load_rename_noreplace() is None
    assert _project_rules._RENAME_NOREPLACE_FN is None


def test_rename_noreplace_fd_handles_success_and_unavailable_errno_branches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_project_rules, "_load_rename_noreplace", lambda: None)
    assert _project_rules._rename_noreplace_fd("src", "dst", 7) is False

    set_errno_calls: list[int] = []
    func_calls: list[tuple[int, bytes, int, bytes, int]] = []
    monkeypatch.setattr(ctypes, "set_errno", set_errno_calls.append)

    def succeed(d1: int, src: bytes, d2: int, dst: bytes, flag: int) -> int:
        func_calls.append((d1, src, d2, dst, flag))
        return 0

    monkeypatch.setattr(
        _project_rules,
        "_load_rename_noreplace",
        lambda: (succeed, _project_rules._RENAME_NOREPLACE),
    )
    assert _project_rules._rename_noreplace_fd("src", "dst", 7) is True
    assert set_errno_calls == [0]
    assert func_calls == [(7, b"src", 7, b"dst", _project_rules._RENAME_NOREPLACE)]

    def fail_with(code: int) -> None:
        set_errno_calls.clear()
        monkeypatch.setattr(
            _project_rules,
            "_load_rename_noreplace",
            lambda: (lambda d1, s, d2, t, f: -1, _project_rules._RENAME_NOREPLACE),
        )
        monkeypatch.setattr(ctypes, "get_errno", lambda: code)

    fail_with(errno.EEXIST)
    with pytest.raises(FileExistsError) as excinfo:
        _project_rules._rename_noreplace_fd("src", "dst", 7)
    assert set_errno_calls == [0]
    assert excinfo.value.errno == errno.EEXIST
    assert excinfo.value.strerror == os.strerror(errno.EEXIST)
    assert excinfo.value.filename == "dst"

    fail_with(errno.ENOSYS)
    assert _project_rules._rename_noreplace_fd("src", "dst", 7) is False
    assert set_errno_calls == [0]

    fail_with(errno.EACCES)
    with pytest.raises(OSError) as os_excinfo:
        _project_rules._rename_noreplace_fd("src", "dst", 7)
    assert type(os_excinfo.value) is PermissionError
    assert set_errno_calls == [0]
    assert os_excinfo.value.errno == errno.EACCES
    assert os_excinfo.value.strerror == os.strerror(errno.EACCES)
    assert os_excinfo.value.filename == "src"


def test_write_project_rule_by_fd_does_not_unlink_when_publish_consumes_temp(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / rules.RULE_FILENAME
    unlinked: list[tuple[str | Path, int | None]] = []
    publish_calls: list[tuple[int, str, bytes]] = []
    monkeypatch.setattr(rules.os, "open", lambda path, flags: 10)
    monkeypatch.setattr(_project_rules, "_write_temp_rule_fd", lambda dir_fd, content: "tmp-name")
    monkeypatch.setattr(
        _project_rules,
        "_publish_rule_exclusive_fd",
        lambda dir_fd, tmp_name, content: publish_calls.append((dir_fd, tmp_name, content))
        or True,
    )
    monkeypatch.setattr(
        _fs, "_unlink_quietly", lambda path, *, dir_fd=None: unlinked.append((path, dir_fd))
    )
    monkeypatch.setattr(_fs, "_close_fd", lambda fd: None)

    assert _project_rules._write_project_rule_by_fd(target, b"data", overwrite=False) == target
    assert publish_calls == [(10, "tmp-name", b"data")]
    assert unlinked == []


def test_publish_rule_exclusive_fd_branches(monkeypatch: pytest.MonkeyPatch) -> None:
    link_calls: list[tuple[str, str, int | None, int | None]] = []
    rename_calls: list[tuple[str, str, int]] = []
    write_calls: list[tuple[int, bytes]] = []

    monkeypatch.setattr(
        rules.os,
        "link",
        lambda src, dst, *, src_dir_fd=None, dst_dir_fd=None: link_calls.append(
            (src, dst, src_dir_fd, dst_dir_fd)
        ),
    )
    monkeypatch.setattr(
        _project_rules,
        "_rename_noreplace_fd",
        lambda src, dst, dir_fd: rename_calls.append((src, dst, dir_fd)) or True,
    )
    monkeypatch.setattr(
        _project_rules,
        "_write_rule_exclusive_fd",
        lambda dir_fd, content: write_calls.append((dir_fd, content)),
    )

    assert _project_rules._publish_rule_exclusive_fd(7, "tmp-name", b"data") is False
    assert link_calls == [("tmp-name", rules.RULE_FILENAME, 7, 7)]
    assert rename_calls == []
    assert write_calls == []

    monkeypatch.setattr(
        rules.os,
        "link",
        lambda *a, **k: (_ for _ in ()).throw(FileExistsError("exists")),
    )
    with pytest.raises(FileExistsError):
        _project_rules._publish_rule_exclusive_fd(7, "tmp-name", b"data")
    assert rename_calls == []
    assert write_calls == []

    monkeypatch.setattr(
        rules.os,
        "link",
        lambda *a, **k: (_ for _ in ()).throw(OSError(errno.EACCES, os.strerror(errno.EACCES))),
    )
    with pytest.raises(OSError) as excinfo:
        _project_rules._publish_rule_exclusive_fd(7, "tmp-name", b"data")
    assert excinfo.value.errno == errno.EACCES
    assert rename_calls == []
    assert write_calls == []

    monkeypatch.setattr(
        rules.os,
        "link",
        lambda *a, **k: (_ for _ in ()).throw(OSError(errno.EPERM, os.strerror(errno.EPERM))),
    )
    assert _project_rules._publish_rule_exclusive_fd(7, "tmp-name", b"data") is True
    assert rename_calls == [("tmp-name", rules.RULE_FILENAME, 7)]
    assert write_calls == []

    rename_calls.clear()
    monkeypatch.setattr(
        _project_rules,
        "_rename_noreplace_fd",
        lambda src, dst, dir_fd: rename_calls.append((src, dst, dir_fd)) or False,
    )
    assert _project_rules._publish_rule_exclusive_fd(7, "tmp-name", b"data") is False
    assert rename_calls == [("tmp-name", rules.RULE_FILENAME, 7)]
    assert write_calls == [(7, b"data")]
