"""Low-level POSIX and filesystem helpers for safe rule and project operations."""

import errno
import os
import secrets
import shutil
import stat
from pathlib import Path

from gdiff.errors import GdiffError

_REMOVE_STAGE_PREFIX = ".gdiff-remove-"

_HARD_LINK_UNSUPPORTED_ERRNOS = frozenset(
    code
    for name in ("EPERM", "EOPNOTSUPP", "ENOTSUP", "ENOSYS", "EINVAL")
    if (code := getattr(errno, name, None)) is not None
)

_SUPPORTS_DIR_FD = (
    hasattr(os, "O_DIRECTORY")
    and hasattr(os, "O_NOFOLLOW")
    and os.open in os.supports_dir_fd
    and os.stat in os.supports_dir_fd
    and os.mkdir in os.supports_dir_fd
    and os.listdir in os.supports_fd
    and os.scandir in os.supports_fd
    and os.rmdir in os.supports_dir_fd
    and os.unlink in os.supports_dir_fd
    and os.rename in os.supports_dir_fd
    and os.link in os.supports_dir_fd
)


def _close_fd(fd: int | None) -> None:
    if fd is not None:
        try:
            os.close(fd)
        except OSError:
            pass


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    written = 0
    while written < len(view):
        written += os.write(fd, view[written:])


def _unlink_quietly(path: str | Path, *, dir_fd: int | None = None) -> None:
    try:
        if dir_fd is None:
            os.unlink(path)
        else:
            os.unlink(path, dir_fd=dir_fd)
    except OSError:
        pass


def _rmdir_quietly(path: str | Path, *, dir_fd: int | None = None) -> None:
    try:
        if dir_fd is None:
            os.rmdir(path)
        else:
            os.rmdir(path, dir_fd=dir_fd)
    except OSError:
        pass


def _is_dir(path: Path) -> bool:
    """Return True if path is a directory, propagating OS errors other than absence."""
    try:
        return stat.S_ISDIR(path.stat().st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False


def _is_real_dir(path: Path) -> bool:
    """Return True if path is a directory (not a symlink), propagating other OS errors."""
    try:
        return stat.S_ISDIR(path.stat(follow_symlinks=False).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False


def _is_file(path: Path) -> bool:
    """Return True if path is a regular file (not a symlink), propagating other OS errors."""
    try:
        return stat.S_ISREG(path.stat(follow_symlinks=False).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False


def _stat_real_dir(path: Path) -> os.stat_result | None:
    try:
        st = os.lstat(path)
    except OSError:
        return None
    return st if stat.S_ISDIR(st.st_mode) else None


def _temp_remove_name() -> str:
    return f"{_REMOVE_STAGE_PREFIX}{secrets.token_hex(8)}"


def _create_staging_dir_fd(parent_fd: int) -> tuple[str, int]:
    for _ in range(16):
        stage_name = _temp_remove_name()
        try:
            os.mkdir(stage_name, 0o700, dir_fd=parent_fd)
        except FileExistsError:
            continue
        try:
            stage_fd = os.open(
                stage_name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd
            )
        except BaseException:
            _rmdir_quietly(stage_name, dir_fd=parent_fd)
            raise
        return stage_name, stage_fd
    raise OSError(errno.EEXIST, os.strerror(errno.EEXIST))


def _create_staging_dir_path(parent: Path) -> Path:
    for _ in range(16):
        stage_dir = parent / _temp_remove_name()
        try:
            os.mkdir(stage_dir, 0o700)
        except FileExistsError:
            continue
        return stage_dir
    raise OSError(errno.EEXIST, os.strerror(errno.EEXIST))


def _restore_if_absent_fd(src_dir_fd: int, src_name: str, dst_dir_fd: int, dst_name: str) -> bool:
    try:
        os.stat(dst_name, dir_fd=dst_dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        try:
            os.rename(src_name, dst_name, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
        except OSError:
            return False
        return True
    except OSError:
        return False
    return False


def _restore_if_absent_path(src: Path, dst: Path) -> bool:
    try:
        os.lstat(dst)
    except FileNotFoundError:
        try:
            os.rename(src, dst)
        except OSError:
            return False
        return True
    except OSError:
        return False
    return False


def _rmtree_or_error(target: Path, *, display_path: Path | None = None) -> Path:
    label = display_path if display_path is not None else target
    try:
        shutil.rmtree(target)
    except OSError as exc:
        raise GdiffError(f"Cannot remove project directory {label}: {exc}") from None
    return label


def _remove_dir_contents(dir_fd: int, *, defer_name: str | None = None) -> None:
    if isinstance(dir_fd, bool) or not isinstance(dir_fd, int) or dir_fd < 0:
        raise ValueError(f"Expected a valid directory fd, got {dir_fd!r}")
    with os.scandir(dir_fd) as it:
        entries = list(it)
    if defer_name is not None:
        entries.sort(key=lambda entry: entry.name == defer_name)
    for entry in entries:
        if entry.is_dir(follow_symlinks=False):
            child_fd = os.open(
                entry.name,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                dir_fd=dir_fd,
            )
            try:
                _remove_dir_contents(child_fd)
            finally:
                _close_fd(child_fd)
            os.rmdir(entry.name, dir_fd=dir_fd)
        else:
            os.unlink(entry.name, dir_fd=dir_fd)


def _remove_non_matching_entries_path(target: Path, skip_name: str) -> None:
    with os.scandir(target) as it:
        entries = list(it)
    for entry in entries:
        if entry.name == skip_name:
            continue
        entry_path = target / entry.name
        if entry.is_dir(follow_symlinks=False):
            shutil.rmtree(entry_path)
        else:
            os.unlink(entry_path)
