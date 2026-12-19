"""Finding, validating and installing the commit-message rule. Never prints or asks."""

import errno
import os
import re
import secrets
import shutil
import stat
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from gdiff.errors import GdiffError

ALLOWED_SUFFIXES = (".txt",)
RULE_FILENAME = "rule.txt"
PROJECTS_DIRNAME = "projects"

_PROJECT_SUFFIX_RE = re.compile(r"^(.+)-([0-9a-f]{8})$")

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

    def __repr__(self) -> str:
        return (
            f"ProjectTarget(name={self.name!r}, path={self.path!r}, "
            f"dev={self.dev!r}, ino={self.ino!r}, "
            f"dir_dev={self.dir_dev!r}, dir_ino={self.dir_ino!r})"
        )


def config_dir() -> Path:
    override = os.environ.get("GDIFF_CONFIG_HOME")

    if override:
        return Path(override)

    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")

    return Path(base) / "gdiff"


def user_rule_path() -> Path:
    return config_dir() / RULE_FILENAME


def existing_user_rule() -> Path | None:
    """The user's own rule, if there is one."""
    candidate = config_dir() / RULE_FILENAME
    return candidate if candidate.is_file() else None


def projects_dir() -> Path:
    return config_dir() / PROJECTS_DIRNAME


def project_rule_path(name: str) -> Path:
    return projects_dir() / name / RULE_FILENAME


def existing_project_dir(name: str) -> Path | None:
    return _exact_project_entry(name)


def existing_project_rule(name: str) -> Path | None:
    """Return the project's rule.txt if its directory matches name exactly."""
    entry = _exact_project_entry(name)
    if entry is None:
        return None
    candidate = entry / RULE_FILENAME
    try:
        return candidate if _is_file(candidate) else None
    except OSError as exc:
        raise GdiffError(f"Cannot read rule file {candidate}: {exc}") from None


@contextmanager
def open_project_dir(name: str) -> Iterator[ProjectTarget | None]:
    """Open and pin a project directory so confirmations bind to that exact instance."""
    if not _is_valid_project_name(name):
        yield None
        return
    if not _SUPPORTS_DIR_FD:
        entry = _exact_project_entry(name)
        if entry is None:
            yield None
            return
        try:
            st = os.lstat(entry)
        except OSError:
            yield None
            return
        if not stat.S_ISDIR(st.st_mode):
            yield None
            return
        yield ProjectTarget(name=name, path=entry, dev=st.st_dev, ino=st.st_ino)
        return

    parent_fd: int | None = None
    dir_fd: int | None = None
    try:
        root = projects_dir()
        parent_fd, dir_fd = _open_exact_project_dir_fd(root, name)
        if parent_fd is None or dir_fd is None:
            yield None
            return
        st = os.fstat(dir_fd)
        yield ProjectTarget(
            name=name,
            path=root / name,
            dev=st.st_dev,
            ino=st.st_ino,
            _parent_fd=parent_fd,
            _dir_fd=dir_fd,
        )
    finally:
        _close_fd(dir_fd)
        _close_fd(parent_fd)


@contextmanager
def open_project_rule(name: str) -> Iterator[ProjectTarget | None]:
    """Open and pin a project rule file so confirmations bind to that exact instance."""
    if not _is_valid_project_name(name):
        yield None
        return
    if not _SUPPORTS_DIR_FD:
        rule = existing_project_rule(name)
        if rule is None:
            yield None
            return
        try:
            file_stat = os.lstat(rule)
            dir_stat = os.lstat(rule.parent)
        except OSError:
            yield None
            return
        if not stat.S_ISREG(file_stat.st_mode) or not stat.S_ISDIR(dir_stat.st_mode):
            yield None
            return
        yield ProjectTarget(
            name=name,
            path=rule,
            dev=file_stat.st_dev,
            ino=file_stat.st_ino,
            dir_dev=dir_stat.st_dev,
            dir_ino=dir_stat.st_ino,
        )
        return

    parent_fd: int | None = None
    dir_fd: int | None = None
    file_fd: int | None = None
    try:
        root = projects_dir()
        parent_fd, dir_fd = _open_exact_project_dir_fd(root, name)
        if parent_fd is None or dir_fd is None:
            yield None
            return
        flags = os.O_RDONLY | os.O_NOFOLLOW
        if hasattr(os, "O_NONBLOCK"):
            flags |= os.O_NONBLOCK
        try:
            file_fd = os.open(RULE_FILENAME, flags, dir_fd=dir_fd)
            file_stat = os.fstat(file_fd)
            dir_stat = os.fstat(dir_fd)
        except OSError:
            yield None
            return
        if not stat.S_ISREG(file_stat.st_mode):
            yield None
            return
        yield ProjectTarget(
            name=name,
            path=root / name / RULE_FILENAME,
            dev=file_stat.st_dev,
            ino=file_stat.st_ino,
            dir_dev=dir_stat.st_dev,
            dir_ino=dir_stat.st_ino,
            _parent_fd=parent_fd,
            _dir_fd=dir_fd,
            _file_fd=file_fd,
        )
    finally:
        _close_fd(file_fd)
        _close_fd(dir_fd)
        _close_fd(parent_fd)


def project_display_name(project_id: str) -> str:
    """Return the readable repository name from a project ID, stripping its 8-hex hash suffix."""
    match = _PROJECT_SUFFIX_RE.match(project_id)
    return match.group(1) if match else project_id


def project_label(project_id: str) -> str:
    """Return the display name unless it is ambiguous or matches another project ID."""
    display = project_display_name(project_id)
    projects = list_projects()
    matches = sum(1 for other in projects if project_display_name(other) == display)
    collides_with_id = display != project_id and (
        display in projects or existing_project_dir(display) is not None
    )
    return project_id if matches > 1 or collides_with_id else display


def find_projects(name_or_id: str) -> list[str]:
    """Find matching project IDs: exact ID match first, otherwise match by display name."""
    if not _is_valid_project_name(name_or_id):
        return []
    if existing_project_dir(name_or_id) is not None:
        return [name_or_id]
    return [
        project_id
        for project_id in list_projects()
        if project_display_name(project_id) == name_or_id
    ]


def list_projects() -> list[str]:
    """Return sorted names of projects that contain a rule.txt."""
    root = projects_dir()
    try:
        if not _is_dir(root):
            return []
        entries = list(root.iterdir())
        return sorted(
            entry.name
            for entry in entries
            if _is_real_dir(entry) and _is_file(entry / RULE_FILENAME)
        )
    except OSError as exc:
        raise GdiffError(f"Cannot read projects directory {root}: {exc}") from None


def default_rule_path() -> Path:
    # A real file on disk: gdiff is installed as loose files, not as a zipapp
    return Path(str(resources.files("gdiff") / "data" / RULE_FILENAME))  # pragma: no mutate


def resolve_rule(custom: Path | None = None, *, project: str | None = None) -> Path:
    """--rule file > project rule > user rule in the config dir > rule shipped with gdiff."""
    if custom is not None:
        if custom.suffix.lower() not in ALLOWED_SUFFIXES:
            raise GdiffError(f"Rule file must have a .txt extension: {custom}")

        if not custom.is_file():
            raise GdiffError(f"Rule file not found: {custom}")

        return custom

    if project is not None:
        project_rule = existing_project_rule(project)
        if project_rule:
            return project_rule

    user_rule = existing_user_rule()
    if user_rule:
        return user_rule

    packaged = default_rule_path()
    if packaged.is_file():
        return packaged
    raise GdiffError(
        f"Built-in rule file is missing: {packaged}",
        hint="The installation looks broken. Try reinstalling gdiff.",
    )


def check_rule(path: Path, *, is_project: bool = False) -> None:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise GdiffError(f"Cannot read rule file {path}: {exc}") from None
    if size == 0:
        reset_cmd = "gdiff project reset" if is_project else "gdiff rule reset"
        raise GdiffError(
            f"Rule file is empty: {path}",
            hint=f"Please edit the file or run '{reset_cmd}' to restore the default rule.",
        )


def read_rule(path: Path) -> str:
    # Read bytes and decode by hand so CRLF in the rule is kept as written
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise GdiffError(f"Cannot read rule file {path}: {exc}") from None


def write_user_rule(*, overwrite: bool = True) -> Path:
    """Copy the built-in rule to the config dir."""
    return _copy_default_rule(user_rule_path(), overwrite=overwrite)


def write_project_rule(name: str, *, overwrite: bool = True) -> Path:
    """Copy the built-in rule to the project's config directory atomically."""
    if not _is_valid_project_name(name):
        raise GdiffError(f"Invalid project name: '{name}'.")
    _check_project_dir_case(name)
    target = project_rule_path(name)
    content = _read_default_rule_bytes(target)
    # Directory problems are always a GdiffError, never FileExistsError
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise GdiffError(f"Cannot write {target}: {exc}") from None

    if _SUPPORTS_DIR_FD:
        return _write_project_rule_by_fd(target, content, overwrite=overwrite)
    return _write_project_rule_by_path(target, content, overwrite=overwrite)


def _write_project_rule_by_fd(target: Path, content: bytes, *, overwrite: bool) -> Path:
    dir_fd: int | None = None
    tmp_name: str | None = None
    try:
        dir_fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
        tmp_name = _write_temp_rule_fd(dir_fd, content)
        if overwrite:
            os.replace(tmp_name, RULE_FILENAME, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
            tmp_name = None
        else:
            try:
                os.link(tmp_name, RULE_FILENAME, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
            except FileExistsError:
                raise
            except OSError as exc:
                if exc.errno not in _HARD_LINK_UNSUPPORTED_ERRNOS:
                    raise
                _write_rule_exclusive_fd(dir_fd, content)
    except FileExistsError:
        if not overwrite:
            raise
        raise GdiffError(f"Cannot write {target}: file already exists") from None
    except OSError as exc:
        raise GdiffError(f"Cannot write {target}: {exc}") from None
    finally:
        if tmp_name is not None and dir_fd is not None:
            _unlink_quietly(tmp_name, dir_fd=dir_fd)
        _close_fd(dir_fd)
    return target


def _write_project_rule_by_path(target: Path, content: bytes, *, overwrite: bool) -> Path:
    tmp_path: Path | None = None
    try:
        tmp_path = _write_temp_rule_path(target.parent, content)
        if overwrite:
            os.replace(tmp_path, target)
            tmp_path = None
        else:
            try:
                os.link(tmp_path, target)
            except FileExistsError:
                raise
            except OSError as exc:
                if exc.errno not in _HARD_LINK_UNSUPPORTED_ERRNOS:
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
            _unlink_quietly(tmp_path)
    return target


def reset_project_rule(name: str, *, expected: ProjectTarget) -> Path:
    """Overwrite a project rule with the built-in default only if it is still the same instance."""
    if expected.name != name:
        raise _project_rule_changed_error(name)
    content = _read_default_rule_bytes(expected.path)
    if (
        _SUPPORTS_DIR_FD
        and expected._parent_fd is not None
        and expected._dir_fd is not None
        and expected._file_fd is not None
    ):
        return _reset_project_rule_by_fd(name, expected, content)
    return _reset_project_rule_by_path(name, expected, content)


def _reset_project_rule_by_fd(name: str, expected: ProjectTarget, content: bytes) -> Path:
    assert expected._parent_fd is not None and expected._dir_fd is not None
    _verify_projects_root_matches(name, expected._parent_fd, rule=True)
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
        _verify_projects_root_matches(name, expected._parent_fd, rule=True)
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
            _unlink_quietly(tmp_name, dir_fd=expected._dir_fd)
    return expected.path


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


def _reset_project_rule_by_path(name: str, expected: ProjectTarget, content: bytes) -> Path:
    current_path = existing_project_rule(name)
    if current_path is None:
        raise _project_rule_missing_error(name)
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
            _unlink_quietly(tmp_path)
    return current_path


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


def _matches_regular_file(file_stat: os.stat_result, expected: ProjectTarget) -> bool:
    return stat.S_ISREG(file_stat.st_mode) and (file_stat.st_dev, file_stat.st_ino) == (
        expected.dev,
        expected.ino,
    )


def remove_project(name: str, *, expected: ProjectTarget | None = None) -> Path:
    """Remove a project's config directory (exact case match).

    When ``expected`` is provided, remove only if the same directory instance
    still occupies the project slot.
    """
    if expected is None:
        target = existing_project_dir(name)
        if target is None:
            raise _project_missing_error(name)
        return _rmtree_or_error(target)

    if expected.name != name:
        raise _project_changed_error(name)
    if _SUPPORTS_DIR_FD and expected._parent_fd is not None and expected._dir_fd is not None:
        return _remove_project_by_fd(name, expected)
    return _remove_project_by_path(name, expected)


def _remove_project_by_fd(name: str, expected: ProjectTarget) -> Path:
    assert expected._parent_fd is not None and expected._dir_fd is not None
    _verify_projects_root_matches(name, expected._parent_fd, rule=False)
    _verify_dir_entry_matches(
        name,
        expected._parent_fd,
        expected.dev,
        expected.ino,
        rule=False,
    )
    stage_name: str | None = None
    stage_fd: int | None = None
    entry_name = "target"
    try:
        stage_name, stage_fd = _create_staging_dir_fd(expected._parent_fd)
        os.rename(name, entry_name, src_dir_fd=expected._parent_fd, dst_dir_fd=stage_fd)
        moved = os.stat(entry_name, dir_fd=stage_fd, follow_symlinks=False)
        if not stat.S_ISDIR(moved.st_mode) or (moved.st_dev, moved.st_ino) != (
            expected.dev,
            expected.ino,
        ):
            _restore_if_absent_fd(stage_fd, entry_name, expected._parent_fd, name)
            raise _project_changed_error(name)
        _remove_dir_contents(expected._dir_fd)
        os.rmdir(entry_name, dir_fd=stage_fd)
    except FileNotFoundError:
        raise _project_missing_error(name, removed_during_prompt=True) from None
    except OSError as exc:
        raise GdiffError(f"Cannot remove project directory {expected.path}: {exc}") from None
    finally:
        _close_fd(stage_fd)
        if stage_name is not None:
            _rmdir_quietly(stage_name, dir_fd=expected._parent_fd)
    return expected.path


def _remove_project_by_path(name: str, expected: ProjectTarget) -> Path:
    target = existing_project_dir(name)
    if target is None:
        raise _project_missing_error(name, removed_during_prompt=True)
    try:
        st = os.lstat(target)
    except FileNotFoundError:
        raise _project_missing_error(name, removed_during_prompt=True) from None
    except OSError as exc:
        raise GdiffError(f"Cannot remove project directory {target}: {exc}") from None
    if not stat.S_ISDIR(st.st_mode) or (st.st_dev, st.st_ino) != (expected.dev, expected.ino):
        raise _project_changed_error(name)
    stage_dir: Path | None = None
    try:
        stage_dir = _create_staging_dir_path(target.parent)
        staged_target = stage_dir / "target"
        os.rename(target, staged_target)
        moved = os.lstat(staged_target)
        if not stat.S_ISDIR(moved.st_mode) or (moved.st_dev, moved.st_ino) != (
            expected.dev,
            expected.ino,
        ):
            _restore_if_absent_path(staged_target, target)
            raise _project_changed_error(name)
        _rmtree_or_error(staged_target, display_path=target)
    except FileNotFoundError:
        raise _project_missing_error(name, removed_during_prompt=True) from None
    except OSError as exc:
        raise GdiffError(f"Cannot remove project directory {target}: {exc}") from None
    finally:
        if stage_dir is not None:
            _rmdir_quietly(stage_dir)
    return target


def _rmtree_or_error(target: Path, *, display_path: Path | None = None) -> Path:
    label = display_path if display_path is not None else target
    try:
        shutil.rmtree(target)
    except OSError as exc:
        raise GdiffError(f"Cannot remove project directory {label}: {exc}") from None
    return label


def _is_valid_project_name(name: str) -> bool:
    return bool(name) and "/" not in name and "\\" not in name and name not in (".", "..")


def _close_fd(fd: int | None) -> None:
    if fd is not None:
        try:
            os.close(fd)
        except OSError:
            pass


def _open_exact_project_dir_fd(root: Path, name: str) -> tuple[int | None, int | None]:
    parent_fd: int | None = None
    try:
        parent_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        if name not in os.listdir(parent_fd):
            _close_fd(parent_fd)
            return None, None
        dir_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
        return parent_fd, dir_fd
    except OSError:
        _close_fd(parent_fd)
        return None, None


def _verify_projects_root_matches(name: str, parent_fd: int, *, rule: bool) -> None:
    try:
        root_stat = os.stat(projects_dir())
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


def _remove_dir_contents(dir_fd: int) -> None:
    if isinstance(dir_fd, bool) or not isinstance(dir_fd, int) or dir_fd < 0:
        raise ValueError(f"Expected a valid directory fd, got {dir_fd!r}")
    with os.scandir(dir_fd) as it:
        entries = list(it)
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


def _read_default_rule_bytes(target: Path) -> bytes:
    source = default_rule_path()
    try:
        if not source.is_file():
            raise GdiffError(f"Built-in rule file is missing: {source}")
        return source.read_bytes()
    except FileNotFoundError:
        raise GdiffError(f"Built-in rule file is missing: {source}") from None
    except OSError as exc:
        raise GdiffError(f"Cannot write {target}: {exc}") from None


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    written = 0
    while written < len(view):
        written += os.write(fd, view[written:])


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
        _write_all(fd, content)
        if mode is not None and hasattr(os, "fchmod"):
            os.fchmod(fd, mode)
        os.fsync(fd)
        closed = True
        os.close(fd)
    except BaseException:
        if not closed:
            _close_fd(fd)
        _unlink_quietly(tmp_name, dir_fd=dir_fd)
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
        _write_all(fd, content)
        os.fsync(fd)
        closed = True
        os.close(fd)
    except BaseException:
        if not closed:
            _close_fd(fd)
        _unlink_quietly(tmp_path)
        raise
    return tmp_path


def _write_rule_exclusive_fd(dir_fd: int, content: bytes, mode: int = 0o666) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    fd = os.open(RULE_FILENAME, flags, mode, dir_fd=dir_fd)
    closed = False  # pragma: no mutate
    try:
        _write_all(fd, content)
        os.fsync(fd)
        closed = True
        os.close(fd)
    except BaseException:
        if not closed:
            _close_fd(fd)
        _unlink_quietly(RULE_FILENAME, dir_fd=dir_fd)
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
        _write_all(fd, content)
        os.fsync(fd)
        closed = True
        os.close(fd)
    except BaseException:
        if not closed:
            _close_fd(fd)
        _unlink_quietly(target)
        raise


def _unlink_quietly(path: str | Path, *, dir_fd: int | None = None) -> None:
    try:
        if dir_fd is None:
            os.unlink(path)
        else:
            os.unlink(path, dir_fd=dir_fd)
    except OSError:
        pass


def _temp_remove_name() -> str:
    return f".gdiff-remove-{secrets.token_hex(8)}"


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


def _rmdir_quietly(path: str | Path, *, dir_fd: int | None = None) -> None:
    try:
        if dir_fd is None:
            os.rmdir(path)
        else:
            os.rmdir(path, dir_fd=dir_fd)
    except OSError:
        pass


def _restore_if_absent_fd(src_dir_fd: int, src_name: str, dst_dir_fd: int, dst_name: str) -> None:
    try:
        os.stat(dst_name, dir_fd=dst_dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        try:
            os.rename(src_name, dst_name, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
        except OSError:
            pass
    except OSError:
        pass


def _restore_if_absent_path(src: Path, dst: Path) -> None:
    try:
        os.lstat(dst)
    except FileNotFoundError:
        try:
            os.rename(src, dst)
        except OSError:
            pass
    except OSError:
        pass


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


def _check_project_dir_case(name: str) -> None:
    """Raise GdiffError if a project directory exists differing from name only by case."""
    root = projects_dir()
    try:
        if not _is_dir(root):
            return
        entries = list(root.iterdir())
        if any(entry.name == name for entry in entries):
            return
        folded = name.casefold()
        for entry in entries:
            if entry.name.casefold() == folded and _is_real_dir(entry):
                raise GdiffError(
                    f"Project directory '{entry.name}' already exists "
                    f"with different case than '{name}'."
                )
    except OSError as exc:
        raise GdiffError(f"Cannot read projects directory {root}: {exc}") from None


def _exact_project_entry(name: str) -> Path | None:
    """Find a project directory matching name with exact case on every OS."""
    if not _is_valid_project_name(name):
        return None
    root = projects_dir()
    try:
        if not _is_dir(root):
            return None
        entries = list(root.iterdir())
        for entry in entries:
            if entry.name == name and _is_real_dir(entry):
                return entry
    except OSError as exc:
        raise GdiffError(f"Cannot read projects directory {root}: {exc}") from None
    return None


def _copy_default_rule(target: Path, *, overwrite: bool = True) -> Path:
    """Copy the built-in rule to target.

    With overwrite=False the target is created exclusively and
    FileExistsError is raised if it already exists.
    """
    source = default_rule_path()
    if not source.is_file():
        raise GdiffError(f"Built-in rule file is missing: {source}")

    # Directory problems are always a GdiffError, never FileExistsError
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise GdiffError(f"Cannot write {target}: {exc}") from None

    if overwrite:
        try:
            shutil.copyfile(source, target)
        except OSError as exc:
            raise GdiffError(f"Cannot write {target}: {exc}") from None
        return target

    created = False  # pragma: no mutate
    try:
        with source.open("rb") as src, target.open("xb") as dst:
            created = True
            shutil.copyfileobj(src, dst)
    except OSError as exc:
        if created:
            try:
                target.unlink(missing_ok=True)
            except OSError as cleanup_exc:
                raise GdiffError(
                    f"Cannot write {target}: {exc}. "
                    f"Also failed to remove the partial file: {cleanup_exc}"
                ) from None
        elif isinstance(exc, FileExistsError):
            raise  # "xb" rejected an existing target: the caller decides
        raise GdiffError(f"Cannot write {target}: {exc}") from None
    return target
