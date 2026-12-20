"""Tests for the low-level filesystem helpers in gdiff._projects.fs."""

from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest

from gdiff._projects import fs as _fs
from gdiff.errors import GdiffError

_REQUIRES_DIR_FD = pytest.mark.skipif(
    not _fs._SUPPORTS_DIR_FD,
    reason="directory FDs are not supported on this platform",
)


def test_is_dir_and_is_file_return_false_when_missing(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    not_a_dir = tmp_path / "file"
    not_a_dir.write_text("x")

    assert _fs._is_dir(missing) is False
    assert _fs._is_dir(not_a_dir / "child") is False
    assert _fs._is_real_dir(missing) is False
    assert _fs._is_real_dir(not_a_dir / "child") is False
    assert _fs._is_file(missing) is False
    assert _fs._is_file(not_a_dir / "child") is False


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

    assert _fs._is_real_dir(directory) is True
    assert _fs._is_file(file_path) is True
    assert calls == [(directory, False), (file_path, False)]
    assert all(follow is False for _, follow in calls)


def test_rmtree_or_error_uses_display_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    staged = tmp_path / "staged"
    public = tmp_path / "public"
    monkeypatch.setattr(_fs.shutil, "rmtree", lambda path: None)
    assert _fs._rmtree_or_error(staged, display_path=public) == public

    monkeypatch.setattr(
        _fs.shutil, "rmtree", lambda path: (_ for _ in ()).throw(OSError("denied"))
    )
    with pytest.raises(GdiffError) as excinfo:
        _fs._rmtree_or_error(staged, display_path=public)
    assert str(excinfo.value) == f"Cannot remove project directory {public}: denied"


def test_temp_remove_name_uses_8_random_bytes() -> None:
    name = _fs._temp_remove_name()
    assert name.startswith(".gdiff-remove-")
    suffix = name.removeprefix(".gdiff-remove-")
    assert len(suffix) == 16
    int(suffix, 16)


def test_create_staging_dir_fd_retries_mode_flags_and_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_fs, "_temp_remove_name", lambda: ".gdiff-remove-test")
    attempts = 0
    seen: list[tuple[object, ...]] = []

    def fake_mkdir(name: str, mode: int, *, dir_fd: int) -> None:
        nonlocal attempts
        attempts += 1
        seen.append(("mkdir", name, mode, dir_fd))
        raise FileExistsError("exists")

    monkeypatch.setattr(_fs.os, "mkdir", fake_mkdir)
    with pytest.raises(OSError) as excinfo:
        _fs._create_staging_dir_fd(10)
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

    monkeypatch.setattr(_fs.os, "mkdir", succeed_on_second)
    monkeypatch.setattr(
        _fs.os,
        "open",
        lambda name, flags, *, dir_fd: seen.append(("open", name, flags, dir_fd)) or 99,
    )
    assert _fs._create_staging_dir_fd(10) == (".gdiff-remove-test", 99)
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
    monkeypatch.setattr(_fs.os, "mkdir", lambda name, mode, *, dir_fd: None)
    monkeypatch.setattr(
        _fs.os, "open", lambda name, flags, *, dir_fd: (_ for _ in ()).throw(OSError("open fail"))
    )
    monkeypatch.setattr(
        _fs,
        "_rmdir_quietly",
        lambda name, *, dir_fd=None: seen.append(("rmdir_quietly", name, dir_fd)),
    )
    with pytest.raises(OSError, match="open fail"):
        _fs._create_staging_dir_fd(10)
    assert seen == [("rmdir_quietly", ".gdiff-remove-test", 10)]


def test_create_staging_dir_path_retries_mode_and_eexist(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(_fs, "_temp_remove_name", lambda: ".gdiff-remove-test")
    expected_dir = tmp_path / ".gdiff-remove-test"
    attempts = 0
    modes: list[int] = []

    def fake_mkdir(path: Path, mode: int) -> None:
        nonlocal attempts
        attempts += 1
        modes.append(mode)
        assert path == expected_dir
        raise FileExistsError("exists")

    monkeypatch.setattr(_fs.os, "mkdir", fake_mkdir)
    with pytest.raises(OSError) as excinfo:
        _fs._create_staging_dir_path(tmp_path)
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

    monkeypatch.setattr(_fs.os, "mkdir", succeed_on_second)
    assert _fs._create_staging_dir_path(tmp_path) == expected_dir
    assert attempts == 2


def test_restore_if_absent_fd_uses_dir_fd_and_nofollow(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[object, ...]] = []

    def fake_stat(name: str, *, dir_fd: int, follow_symlinks: bool) -> None:
        seen.append(("stat", name, dir_fd, follow_symlinks))
        raise FileNotFoundError("absent")

    monkeypatch.setattr(_fs.os, "stat", fake_stat)
    monkeypatch.setattr(
        _fs.os,
        "rename",
        lambda src, dst, *, src_dir_fd, dst_dir_fd: seen.append(
            ("rename", src, dst, src_dir_fd, dst_dir_fd)
        ),
    )

    _fs._restore_if_absent_fd(12, "target", 10, "app")
    assert seen == [
        ("stat", "app", 10, False),
        ("rename", "target", "app", 12, 10),
    ]


def test_close_fd_handles_none_valid_and_oserror(monkeypatch: pytest.MonkeyPatch) -> None:
    closed: list[int] = []

    def fake_close(fd: int) -> None:
        closed.append(fd)
        if fd == 99:
            raise OSError("already closed")

    monkeypatch.setattr(_fs.os, "close", fake_close)

    _fs._close_fd(None)
    _fs._close_fd(5)
    _fs._close_fd(99)

    assert closed == [5, 99]


@pytest.mark.parametrize("bad_fd", [None, -1, True, False, "10"])
def test_remove_dir_contents_rejects_invalid_fd(bad_fd: object) -> None:
    with pytest.raises(ValueError, match="Expected a valid directory fd"):
        _fs._remove_dir_contents(bad_fd)  # type: ignore[arg-type]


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

    monkeypatch.setattr(_fs.os, "scandir", fake_scandir)

    _fs._remove_dir_contents(0)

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
        _fs._remove_dir_contents(fd)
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
        _fs.os,
        "scandir",
        lambda fd: FakeScandir() if fd == 10 else (_ for _ in ()).throw(OSError("boom")),
    )
    monkeypatch.setattr(_fs.os, "open", fake_open)
    monkeypatch.setattr(_fs, "_close_fd", closed.append)

    with pytest.raises(OSError, match="boom"):
        _fs._remove_dir_contents(10)

    assert seen_flags == [os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW]
    assert closed == [20]


def test_write_all_loops_until_all_bytes_written(monkeypatch: pytest.MonkeyPatch) -> None:
    chunks: list[bytes] = []

    def fake_write(fd: int, data: memoryview) -> int:
        assert fd == 7
        assert len(chunks) < 3
        chunk = bytes(data[:3])
        chunks.append(chunk)
        return len(chunk)

    monkeypatch.setattr(_fs.os, "write", fake_write)

    _fs._write_all(7, b"abcdefgh")

    assert chunks == [b"abc", b"def", b"gh"]


def test_stat_real_dir_rejects_files_symlinks_and_missing(tmp_path: Path) -> None:
    directory = tmp_path / "dir"
    directory.mkdir()
    file_path = tmp_path / "file"
    file_path.write_text("x")
    link = tmp_path / "link"
    link.symlink_to(directory, target_is_directory=True)

    st = _fs._stat_real_dir(directory)
    assert st is not None
    assert st.st_ino == directory.stat().st_ino
    assert _fs._stat_real_dir(file_path) is None
    assert _fs._stat_real_dir(link) is None
    assert _fs._stat_real_dir(tmp_path / "missing") is None


def test_restore_if_absent_fd_returns_false_when_rename_or_stat_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_fs.os, "stat", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
    monkeypatch.setattr(
        _fs.os, "rename", lambda *a, **k: (_ for _ in ()).throw(OSError("denied"))
    )
    assert _fs._restore_if_absent_fd(12, "target", 10, "app") is False

    monkeypatch.setattr(_fs.os, "stat", lambda *a, **k: (_ for _ in ()).throw(OSError("denied")))
    assert _fs._restore_if_absent_fd(12, "target", 10, "app") is False

    monkeypatch.setattr(_fs.os, "stat", lambda *a, **k: object())
    assert _fs._restore_if_absent_fd(12, "target", 10, "app") is False


def test_restore_if_absent_path_returns_false_when_rename_or_lstat_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    src = tmp_path / "staged"
    dst = tmp_path / "app"
    monkeypatch.setattr(_fs.os, "lstat", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
    monkeypatch.setattr(
        _fs.os, "rename", lambda *a, **k: (_ for _ in ()).throw(OSError("denied"))
    )
    assert _fs._restore_if_absent_path(src, dst) is False

    monkeypatch.setattr(_fs.os, "lstat", lambda *a, **k: (_ for _ in ()).throw(OSError("denied")))
    assert _fs._restore_if_absent_path(src, dst) is False

    monkeypatch.setattr(_fs.os, "lstat", lambda *a, **k: object())
    assert _fs._restore_if_absent_path(src, dst) is False


def test_remove_dir_contents_defers_named_entry_until_last(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeEntry:
        def __init__(self, name: str) -> None:
            self.name = name

        def is_dir(self, *, follow_symlinks: bool) -> bool:
            assert follow_symlinks is False
            return False

    class FakeScandir:
        def __enter__(self) -> list[FakeEntry]:
            return [FakeEntry("keep.txt"), FakeEntry("first"), FakeEntry("last")]

        def __exit__(self, *args: object) -> None:
            pass

    unlinked: list[tuple[str, int]] = []
    monkeypatch.setattr(_fs.os, "scandir", lambda fd: FakeScandir())
    monkeypatch.setattr(
        _fs.os, "unlink", lambda name, *, dir_fd: unlinked.append((name, dir_fd))
    )

    _fs._remove_dir_contents(10, defer_name="keep.txt")

    assert unlinked == [("first", 10), ("last", 10), ("keep.txt", 10)]


def test_remove_non_matching_entries_path_handles_skip_files_and_dirs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "target"

    class FakeEntry:
        def __init__(self, name: str, is_dir_result: bool) -> None:
            self.name = name
            self._is_dir_result = is_dir_result
            self.seen_follow: list[bool | None] = []

        def is_dir(self, *, follow_symlinks: bool | None = True) -> bool:
            self.seen_follow.append(follow_symlinks)
            assert follow_symlinks is False
            return self._is_dir_result

    skip_entry = FakeEntry("keep.txt", False)
    file_entry = FakeEntry("file.txt", False)
    dir_entry = FakeEntry("sub", True)

    class FakeScandir:
        def __enter__(self) -> list[FakeEntry]:
            return [skip_entry, file_entry, dir_entry]

        def __exit__(self, *args: object) -> None:
            pass

    events: list[tuple[str, object]] = []
    monkeypatch.setattr(_fs.os, "scandir", lambda path: FakeScandir())
    monkeypatch.setattr(_fs.os, "unlink", lambda path: events.append(("unlink", path)))
    monkeypatch.setattr(_fs.shutil, "rmtree", lambda path: events.append(("rmtree", path)))

    _fs._remove_non_matching_entries_path(target, "keep.txt")

    assert events == [
        ("unlink", target / "file.txt"),
        ("rmtree", target / "sub"),
    ]
    assert skip_entry.seen_follow == []
    assert file_entry.seen_follow == [False]
    assert dir_entry.seen_follow == [False]
