"""Identity-bound project rule opening, atomic writing, and resetting."""

import ctypes
import errno
import os
import secrets
import stat
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from gdiff._projects import fs as _fs
from gdiff.errors import GdiffError

RULE_FILENAME = "rule.txt"
_RENAME_NOREPLACE = 1  # Linux renameat2(2) flag
_RENAME_EXCL = 4  # macOS renameatx_np(2) flag
_RENAME_NOREPLACE_FN: (
    tuple[Callable[[int, bytes, int, bytes, int], int], int] | None | Literal[False]
) = False


def _load_rename_noreplace() -> tuple[Callable[[int, bytes, int, bytes, int], int], int] | None:
    global _RENAME_NOREPLACE_FN
    if _RENAME_NOREPLACE_FN is not False:
        return _RENAME_NOREPLACE_FN
    loaded: tuple[Callable[[int, bytes, int, bytes, int], int], int] | None = None
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        for symbol, flag in (("renameat2", _RENAME_NOREPLACE), ("renameatx_np", _RENAME_EXCL)):
            func = getattr(libc, symbol, None)
            if func is not None:
                func.argtypes = [
                    ctypes.c_int,
                    ctypes.c_char_p,
                    ctypes.c_int,
                    ctypes.c_char_p,
                    ctypes.c_uint,
                ]
                func.restype = ctypes.c_int
                loaded = (func, flag)
                break
    except (OSError, AttributeError):
        loaded = None
    _RENAME_NOREPLACE_FN = loaded
    return loaded


def _rename_noreplace_fd(src_name: str, dst_name: str, dir_fd: int) -> bool:
    loaded = _load_rename_noreplace()
    if loaded is None:
        return False
    func, flag = loaded
    ctypes.set_errno(0)
    if func(dir_fd, os.fsencode(src_name), dir_fd, os.fsencode(dst_name), flag) == 0:
        return True
    err = ctypes.get_errno()
    if err == errno.EEXIST:
        raise FileExistsError(err, os.strerror(err), dst_name)
    if err in _fs._HARD_LINK_UNSUPPORTED_ERRNOS:
        return False
    raise OSError(err, os.strerror(err), src_name)


def _is_valid_project_name(name: str) -> bool:
    return bool(name) and "/" not in name and "\\" not in name and name not in (".", "..")


@dataclass(frozen=True)
class ProjectTarget:
    """Identity binding a destructive project confirmation to one filesystem instance."""

    name: str
    path: Path
    dev: int
    ino: int
    dir_dev: int | None = None
    dir_ino: int | None = None
    _parent_fd: int | None = None
    _dir_fd: int | None = None
    _file_fd: int | None = None
    _stage_name: str | None = None

    def __repr__(self) -> str:
        return (
            f"ProjectTarget(name={self.name!r}, path={self.path!r}, "
            f"dev={self.dev!r}, ino={self.ino!r}, "
            f"dir_dev={self.dir_dev!r}, dir_ino={self.dir_ino!r})"
        )


def _matches_optional_identity(
    st: os.stat_result, expected_dev: int | None, expected_ino: int | None
) -> bool:
    if expected_dev is None or expected_ino is None:
        return True
    return (st.st_dev, st.st_ino) == (expected_dev, expected_ino)


def _matches_regular_file(file_stat: os.stat_result, expected: ProjectTarget) -> bool:
    return stat.S_ISREG(file_stat.st_mode) and (file_stat.st_dev, file_stat.st_ino) == (
        expected.dev,
        expected.ino,
    )


def _is_expected_dir(st: os.stat_result, expected: ProjectTarget) -> bool:
    return stat.S_ISDIR(st.st_mode) and (st.st_dev, st.st_ino) == (expected.dev, expected.ino)


def _open_exact_project_dir_fd(root: Path, name: str) -> tuple[int | None, int | None]:
    parent_fd: int | None = None
    try:
        parent_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        if name not in os.listdir(parent_fd):
            _fs._close_fd(parent_fd)
            return None, None
        dir_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
        return parent_fd, dir_fd
    except OSError:
        _fs._close_fd(parent_fd)
        return None, None


def _project_missing_error(name: str, *, removed_during_prompt: bool = False) -> GdiffError:
    if removed_during_prompt:
        return GdiffError(
            f"Project '{name}' no longer exists.",
            hint="Run 'gdiff project list' to see existing projects.",
        )
    return GdiffError(
        f"Project '{name}' not found.",
        hint="Run 'gdiff project list' to see existing projects.",
    )


def _project_changed_error(name: str) -> GdiffError:
    return GdiffError(
        f"Project '{name}' changed while waiting for confirmation.",
        hint=f"Nothing was removed. Run 'gdiff project remove {name}' again to review it.",
    )


def _project_rule_missing_error(name: str) -> GdiffError:
    return GdiffError(
        f"Project rule for '{name}' no longer exists.",
        hint="Run 'gdiff project create' to create one.",
    )


def _project_rule_changed_error(name: str) -> GdiffError:
    return GdiffError(
        f"Project rule for '{name}' changed while waiting for confirmation.",
        hint="Nothing was overwritten. Run 'gdiff project reset' again to review it.",
    )


def _verify_projects_root_matches(root: Path, name: str, parent_fd: int, *, rule: bool) -> None:
    try:
        root_stat = os.stat(root)
        parent_stat = os.fstat(parent_fd)
    except FileNotFoundError:
        if rule:
            raise _project_rule_missing_error(name) from None
        raise _project_missing_error(name, removed_during_prompt=True) from None
    except OSError:
        raise _project_rule_changed_error(name) if rule else _project_changed_error(name) from None
    if (root_stat.st_dev, root_stat.st_ino) != (parent_stat.st_dev, parent_stat.st_ino):
        raise _project_rule_changed_error(name) if rule else _project_changed_error(name)


def _verify_dir_entry_matches(
    name: str,
    parent_fd: int,
    expected_dev: int | None,
    expected_ino: int | None,
    *,
    rule: bool,
) -> None:
    try:
        current = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        if rule:
            raise _project_rule_missing_error(name) from None
        raise _project_missing_error(name, removed_during_prompt=True) from None
    except OSError:
        raise _project_rule_changed_error(name) if rule else _project_changed_error(name) from None
    if not stat.S_ISDIR(current.st_mode) or (current.st_dev, current.st_ino) != (
        expected_dev,
        expected_ino,
    ):
        raise _project_rule_changed_error(name) if rule else _project_changed_error(name)


def _temp_rule_name() -> str:
    return f".{RULE_FILENAME}.{secrets.token_hex(8)}.tmp"


def _write_temp_rule_fd(dir_fd: int, content: bytes, mode: int | None = None) -> str:
    open_mode = 0o666 if mode is None else mode
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    for _ in range(16):
        tmp_name = _temp_rule_name()
        try:
            fd = os.open(tmp_name, flags, open_mode, dir_fd=dir_fd)
        except FileExistsError:
            continue
        break
    else:
        raise OSError(errno.EEXIST, os.strerror(errno.EEXIST))

    closed = False  # pragma: no mutate
    try:
        _fs._write_all(fd, content)
        if mode is not None and hasattr(os, "fchmod"):
            os.fchmod(fd, mode)
        os.fsync(fd)
        closed = True
        os.close(fd)
    except BaseException:
        if not closed:
            _fs._close_fd(fd)
        _fs._unlink_quietly(tmp_name, dir_fd=dir_fd)
        raise
    return tmp_name


def _write_temp_rule_path(directory: Path, content: bytes, mode: int = 0o666) -> Path:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    for _ in range(16):
        tmp_path = directory / _temp_rule_name()
        try:
            fd = os.open(tmp_path, flags, mode)
        except FileExistsError:
            continue
        break
    else:
        raise OSError(errno.EEXIST, os.strerror(errno.EEXIST))

    closed = False  # pragma: no mutate
    try:
        _fs._write_all(fd, content)
        os.fsync(fd)
        closed = True
        os.close(fd)
    except BaseException:
        if not closed:
            _fs._close_fd(fd)
        _fs._unlink_quietly(tmp_path)
        raise
    return tmp_path


def _write_rule_exclusive_fd(dir_fd: int, content: bytes, mode: int = 0o666) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    fd = os.open(RULE_FILENAME, flags, mode, dir_fd=dir_fd)
    closed = False  # pragma: no mutate
    try:
        _fs._write_all(fd, content)
        os.fsync(fd)
        closed = True
        os.close(fd)
    except BaseException:
        if not closed:
            _fs._close_fd(fd)
        _fs._unlink_quietly(RULE_FILENAME, dir_fd=dir_fd)
        raise


def _write_rule_exclusive_path(target: Path, content: bytes, mode: int = 0o666) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    fd = os.open(target, flags, mode)
    closed = False  # pragma: no mutate
    try:
        _fs._write_all(fd, content)
        os.fsync(fd)
        closed = True
        os.close(fd)
    except BaseException:
        if not closed:
            _fs._close_fd(fd)
        _fs._unlink_quietly(target)
        raise


def _publish_rule_exclusive_fd(dir_fd: int, tmp_name: str, content: bytes) -> bool:
    """Publish a temp rule without overwriting; return True if tmp_name was consumed."""
    try:
        os.link(tmp_name, RULE_FILENAME, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except FileExistsError:
        raise
    except OSError as exc:
        if exc.errno not in _fs._HARD_LINK_UNSUPPORTED_ERRNOS:
            raise
        if _rename_noreplace_fd(tmp_name, RULE_FILENAME, dir_fd):
            return True
        _write_rule_exclusive_fd(dir_fd, content)
    return False


def _write_project_rule_by_fd(target: Path, content: bytes, *, overwrite: bool) -> Path:
    dir_fd: int | None = None
    tmp_name: str | None = None
    try:
        dir_fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        tmp_name = _write_temp_rule_fd(dir_fd, content)
        if overwrite:
            os.replace(tmp_name, RULE_FILENAME, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
            tmp_name = None
        elif _publish_rule_exclusive_fd(dir_fd, tmp_name, content):
            tmp_name = None
    except FileExistsError:
        if not overwrite:
            raise
        raise GdiffError(f"Cannot write {target}: file already exists") from None
    except OSError as exc:
        raise GdiffError(f"Cannot write {target}: {exc}") from None
    finally:
        if tmp_name is not None and dir_fd is not None:
            _fs._unlink_quietly(tmp_name, dir_fd=dir_fd)
        _fs._close_fd(dir_fd)
    return target


def _ensure_real_dir_path(directory: Path) -> None:
    dir_stat = os.lstat(directory)
    if stat.S_ISLNK(dir_stat.st_mode):
        raise OSError(errno.ELOOP, os.strerror(errno.ELOOP), str(directory))
    if not stat.S_ISDIR(dir_stat.st_mode):
        raise OSError(errno.ENOTDIR, os.strerror(errno.ENOTDIR), str(directory))


def _write_project_rule_by_path(target: Path, content: bytes, *, overwrite: bool) -> Path:
    tmp_path: Path | None = None
    try:
        _ensure_real_dir_path(target.parent)
        tmp_path = _write_temp_rule_path(target.parent, content)
        _ensure_real_dir_path(target.parent)
        if overwrite:
            os.replace(tmp_path, target)
            tmp_path = None
        else:
            try:
                os.link(tmp_path, target)
            except FileExistsError:
                raise
            except OSError as exc:
                if exc.errno not in _fs._HARD_LINK_UNSUPPORTED_ERRNOS:
                    raise
                _write_rule_exclusive_path(target, content)
    except FileExistsError:
        if not overwrite:
            raise
        raise GdiffError(f"Cannot write {target}: file already exists") from None
    except OSError as exc:
        raise GdiffError(f"Cannot write {target}: {exc}") from None
    finally:
        if tmp_path is not None:
            _fs._unlink_quietly(tmp_path)
    return target


def _stat_rule_entry(name: str, expected: ProjectTarget) -> os.stat_result:
    assert expected._dir_fd is not None
    try:
        current = os.stat(RULE_FILENAME, dir_fd=expected._dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        raise _project_rule_missing_error(name) from None
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.EISDIR, errno.ENOTDIR):
            raise _project_rule_changed_error(name) from None
        raise GdiffError(f"Cannot write {expected.path}: {exc}") from None
    if not _matches_regular_file(current, expected) or current.st_nlink == 0:
        raise _project_rule_changed_error(name)
    return current


def _verify_rule_path_matches(
    name: str,
    current_path: Path,
    expected: ProjectTarget,
) -> os.stat_result:
    try:
        dir_stat = os.lstat(current_path.parent)
        file_stat = os.lstat(current_path)
    except FileNotFoundError:
        raise _project_rule_missing_error(name) from None
    except OSError as exc:
        raise GdiffError(f"Cannot write {current_path}: {exc}") from None
    if (
        not stat.S_ISDIR(dir_stat.st_mode)
        or (dir_stat.st_dev, dir_stat.st_ino) != (expected.dir_dev, expected.dir_ino)
        or not _matches_regular_file(file_stat, expected)
    ):
        raise _project_rule_changed_error(name)
    return file_stat


def _reset_project_rule_by_fd(
    root: Path, name: str, expected: ProjectTarget, content: bytes
) -> Path:
    assert expected._parent_fd is not None and expected._dir_fd is not None
    _verify_projects_root_matches(root, name, expected._parent_fd, rule=True)
    _verify_dir_entry_matches(
        name,
        expected._parent_fd,
        expected.dir_dev,
        expected.dir_ino,
        rule=True,
    )
    current = _stat_rule_entry(name, expected)
    mode = stat.S_IMODE(current.st_mode)
    tmp_name: str | None = None
    try:
        tmp_name = _write_temp_rule_fd(expected._dir_fd, content, mode=mode)
        _verify_projects_root_matches(root, name, expected._parent_fd, rule=True)
        _verify_dir_entry_matches(
            name,
            expected._parent_fd,
            expected.dir_dev,
            expected.dir_ino,
            rule=True,
        )
        _stat_rule_entry(name, expected)
        os.replace(
            tmp_name, RULE_FILENAME, src_dir_fd=expected._dir_fd, dst_dir_fd=expected._dir_fd
        )
        tmp_name = None
    except OSError as exc:
        raise GdiffError(f"Cannot write {expected.path}: {exc}") from None
    finally:
        if tmp_name is not None:
            _fs._unlink_quietly(tmp_name, dir_fd=expected._dir_fd)
    return expected.path


def _reset_project_rule_by_path(
    current_path: Path, name: str, expected: ProjectTarget, content: bytes
) -> Path:
    file_stat = _verify_rule_path_matches(name, current_path, expected)
    mode = stat.S_IMODE(file_stat.st_mode)
    tmp_path: Path | None = None
    try:
        tmp_path = _write_temp_rule_path(current_path.parent, content, mode=mode)
        _verify_rule_path_matches(name, current_path, expected)
        os.replace(tmp_path, current_path)
        tmp_path = None
    except OSError as exc:
        raise GdiffError(f"Cannot write {current_path}: {exc}") from None
    finally:
        if tmp_path is not None:
            _fs._unlink_quietly(tmp_path)
    return current_path
